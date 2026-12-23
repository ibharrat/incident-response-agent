"""load-gen: pretends to be customers, placing orders at a steady pace.

It only talks to orders-api, like a real customer would. Every 10 seconds it prints
one JSON line saying how its orders went.
"""

import asyncio
import json
import os
import random
from collections import Counter
from datetime import datetime, timezone

import httpx

# ---------------------------------------------------------------- configuration (compose.yml)
TARGET_URL = os.environ.get("TARGET_URL", "http://orders-api:8000")
ORDERS_PER_SECOND = float(os.environ.get("ORDERS_PER_SECOND", "2"))
BAD_ORDER_SHARE = float(os.environ.get("BAD_ORDER_SHARE", "0.05"))   # 0.05 = 5%
MAX_WAITING = 100      # stop adding orders if this many are still waiting for an answer
REPORT_EVERY_S = 10

SKUS = [f"SKU-{n:03d}" for n in range(1, 9)]   # SKU-001 to SKU-008, as in db/init.sql

results: Counter = Counter()   # e.g. {"201": 19, "404": 1}, reset after each report


def make_order() -> dict:
    """Usually a valid order; sometimes a customer mistake."""
    if random.random() < BAD_ORDER_SHARE:
        return random.choice([
            {"sku": "SKU-999", "qty": 1},                  # no such product  -> 404
            {"sku": random.choice(SKUS), "qty": 50},       # over the limit   -> 422
        ])
    return {"sku": random.choice(SKUS), "qty": 1}


async def place_order(client: httpx.AsyncClient) -> None:
    try:
        resp = await client.post("/orders", json=make_order())
        results[str(resp.status_code)] += 1
    except httpx.HTTPError as e:            # orders-api is down or too slow: note it, carry on
        results[type(e).__name__] += 1


async def report() -> None:
    while True:
        await asyncio.sleep(REPORT_EVERY_S)
        print(json.dumps({
            "time": datetime.now(timezone.utc).isoformat(),
            "level": "INFO",
            "service": "load-gen",
            "msg": f"orders in the last {REPORT_EVERY_S}s",
            "results": dict(results),
        }), flush=True)
        results.clear()


async def main() -> None:
    waiting: set[asyncio.Task] = set()
    async with httpx.AsyncClient(base_url=TARGET_URL, timeout=10) as client:
        reporter = asyncio.create_task(report())   # runs alongside the loop below
        while not reporter.done():
            # Start the order but don't wait for the answer: real customers keep
            # arriving even when the store is slow.
            if len(waiting) < MAX_WAITING:
                task = asyncio.create_task(place_order(client))
                waiting.add(task)
                task.add_done_callback(waiting.discard)
            else:
                results["skipped"] += 1
            # Random gaps that average out to ORDERS_PER_SECOND, like real arrivals.
            await asyncio.sleep(random.expovariate(ORDERS_PER_SECOND))
        reporter.result()   # only reached if the reporter crashed: show why


if __name__ == "__main__":
    asyncio.run(main())
