"""orders-api: takes customer orders for the demo store.

Flow for POST /orders:
  1. Pydantic validates the request             (bad input  -> 422)
  2. Ask inventory-svc to reserve the stock     (unknown    -> 404, out of stock -> 409 + saved
                                                 as 'rejected', down/slow -> 503, nothing saved)
  3. Save the order in Postgres                 (save fails -> release the stock again, 503)
  4. Return the saved order                     (201)
"""

import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

import httpx
import psycopg
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from jsonlog import RequestLogMiddleware, log, request_id, setup_logging

setup_logging()

# ---------------------------------------------------------------- configuration
# Read from environment variables (set in compose.yml), never hard-coded.
DATABASE_URL = os.environ["DATABASE_URL"]
INVENTORY_URL = os.environ.get("INVENTORY_URL", "http://inventory-svc:8080")
INVENTORY_TIMEOUT_S = float(os.environ.get("INVENTORY_TIMEOUT_S", "2"))
DB_TIMEOUT_S = float(os.environ.get("DB_TIMEOUT_S", "2"))

# A pool keeps a few database connections open and reuses them,
# instead of opening a new connection (slow) for every request.
pool = ConnectionPool(
    DATABASE_URL, min_size=1, max_size=10, open=False,
    timeout=DB_TIMEOUT_S,             # max wait for a connection (the default is 30s)
    kwargs={
        "row_factory": dict_row,      # rows come back as dicts
        # Postgres itself cancels any query that runs longer than this (milliseconds).
        "options": f"-c statement_timeout={int(DB_TIMEOUT_S * 1000)}",
    },
)

# One shared HTTP client for inventory-svc. The timeout is what turns
# "inventory-svc is hanging" into a fast 503 instead of a frozen orders-api.
inventory = httpx.Client(base_url=INVENTORY_URL, timeout=INVENTORY_TIMEOUT_S)


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open()          # runs once at startup
    yield                # the app serves requests while paused here
    pool.close()         # runs once at shutdown
    inventory.close()


app = FastAPI(title="orders-api", lifespan=lifespan)
app.add_middleware(RequestLogMiddleware)   # request IDs + one log line per request


def call_inventory(path: str, req: "OrderRequest") -> httpx.Response:
    """POST to inventory-svc, passing our request ID so its log lines match ours."""
    return inventory.post(path, json=req.model_dump(),
                          headers={"X-Request-ID": request_id.get() or ""})


def log_failure(msg: str, req: "OrderRequest", error: object) -> None:
    """Record WHY a request failed; the customer only sees a short message."""
    detail = f"{type(error).__name__}: {error}" if isinstance(error, Exception) else str(error)
    log.error(msg, extra={"fields": {"sku": req.sku, "qty": req.qty, "error": detail}})


# ---------------------------------------------------------------- data shapes (Pydantic)
class OrderRequest(BaseModel):
    """What a customer sends. Anything that doesn't fit is rejected with 422."""
    sku: str = Field(pattern=r"^SKU-\d{3}$", examples=["SKU-001"])
    qty: int = Field(gt=0, le=10, examples=[2])   # 1 to 10 items per order


class Order(BaseModel):
    """What we store and send back. Matches the `orders` table in init.sql."""
    id: int
    sku: str
    qty: int
    status: Literal["confirmed", "rejected"]
    created_at: datetime


# ---------------------------------------------------------------- database helpers (plain SQL)
def save_order(req: OrderRequest, status: str) -> Order:
    with pool.connection() as conn:   # borrow a connection; commits and returns it after
        row = conn.execute(
            "INSERT INTO orders (sku, qty, status) VALUES (%s, %s, %s) "
            "RETURNING id, sku, qty, status, created_at",
            (req.sku, req.qty, status),   # %s placeholders: psycopg escapes values (no SQL injection)
        ).fetchone()
    return Order(**row)


def release_stock(req: OrderRequest) -> None:
    """Compensating action: undo a reserve whose order could not be saved."""
    try:
        call_inventory("/release", req).raise_for_status()
    except httpx.HTTPError as e:
        # Nothing more we can do here; the stock stays reserved. A real system would
        # retry from a queue. We log it so the problem is at least visible.
        log_failure("failed to release stock", req, e)


# ---------------------------------------------------------------- endpoints
@app.post("/orders", status_code=201, response_model=Order)
def create_order(req: OrderRequest):
    # Step 2: reserve the stock in inventory-svc
    try:
        resp = call_inventory("/reserve", req)
    except httpx.HTTPError as e:   # connection refused, DNS failure, timeout...
        log_failure("inventory-svc call failed", req, e)
        raise HTTPException(503, f"inventory-svc unavailable ({type(e).__name__})")

    if resp.status_code == 404:
        raise HTTPException(404, f"unknown product {req.sku}")

    if resp.status_code == 409:
        try:
            order = save_order(req, "rejected")   # keep a record of the lost sale
        except psycopg.Error as e:
            log_failure("failed to save rejected order", req, e)
            raise HTTPException(503, "database unavailable")
        return JSONResponse(status_code=409, content=order.model_dump(mode="json"))

    if resp.status_code != 200:
        log_failure("inventory-svc returned an error", req, f"HTTP {resp.status_code}: {resp.text}")
        raise HTTPException(503, f"inventory-svc error (HTTP {resp.status_code})")

    # Step 3: stock is reserved, so save the order
    try:
        return save_order(req, "confirmed")
    except psycopg.Error as e:
        log_failure("failed to save order", req, e)
        release_stock(req)   # don't leave stock reserved for an order that doesn't exist
        raise HTTPException(503, "database unavailable; stock released")


@app.get("/orders/{order_id}", response_model=Order)
def get_order(order_id: int):
    try:
        with pool.connection() as conn:
            row = conn.execute(
                "SELECT id, sku, qty, status, created_at FROM orders WHERE id = %s",
                (order_id,),
            ).fetchone()
    except psycopg.Error as e:
        log.error("failed to read order", extra={"fields": {
            "order_id": order_id, "error": f"{type(e).__name__}: {e}"}})
        raise HTTPException(503, "database unavailable")
    if row is None:
        raise HTTPException(404, f"order {order_id} not found")
    return Order(**row)


@app.get("/metrics", include_in_schema=False)
def metrics():
    """Current totals in Prometheus's plain-text format (see metrics.py)."""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/health")
def health():
    """Is THIS service working? Checks our own database, not inventory-svc.

    If health depended on inventory-svc, an inventory outage would make Docker
    think orders-api is broken too, and restart it for no reason.
    """
    try:
        with pool.connection(timeout=2) as conn:
            conn.execute("SELECT 1")
    except Exception:
        raise HTTPException(503, "database unreachable")
    return {"status": "ok"}
