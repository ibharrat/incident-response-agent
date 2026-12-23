"""Structured logging for orders-api: every log line is one JSON object.

Same field names as inventory-svc (see its logging.go), so one parser reads both:
  time, level, service, msg, request_id   + request lines: method, path, status, duration_ms
                                          + failures:      error
"""

import json
import logging
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

from metrics import record_request

SERVICE = "orders-api"
QUIET_PATHS = {"/health", "/metrics"}   # polled every few seconds; logged only when they fail

# The current request's ID. A ContextVar is like a global variable, except every
# request sees its own value, even when many requests run at the same time.
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

log = logging.getLogger(SERVICE)


class JsonFormatter(logging.Formatter):
    """Turns Python's LogRecord into one line of JSON."""

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": "WARN" if record.levelname == "WARNING" else record.levelname,  # Go's spelling
            "service": SERVICE,
            "msg": record.getMessage(),
        }
        if rid := request_id.get():
            line["request_id"] = rid
        # Extra fields: log.error("...", extra={"fields": {"error": "..."}})
        line.update(getattr(record, "fields", {}))
        if record.exc_info:
            line["traceback"] = self.formatException(record.exc_info)
        return json.dumps(line, default=str)


def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)   # stdout: Docker collects it from there
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # uvicorn installs its own plain-text handlers; remove them so its lines are JSON too.
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    logging.getLogger("httpx").setLevel(logging.WARNING)   # it logs every call at INFO


class RequestLogMiddleware:
    """Wraps every request: gives it an ID, times it, then logs and counts it at the end."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        # orders-api is where orders enter the system, so the ID is created here.
        rid = uuid.uuid4().hex
        request_id.set(rid)
        start = time.perf_counter()
        status = 500   # stays 500 if the app crashes before sending a response

        async def send_and_note_status(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", rid.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_and_note_status)
        finally:
            seconds = time.perf_counter() - start
            if scope["path"] not in QUIET_PATHS:
                # Use the route pattern "/orders/{order_id}", not the real path "/orders/57":
                # otherwise every order would create its own new metric.
                route = scope.get("route")
                record_request(scope["method"], route.path if route else "unmatched",
                               status, seconds)
            if status >= 400 or scope["path"] not in QUIET_PATHS:
                level = (logging.ERROR if status >= 500
                         else logging.WARNING if status >= 400 else logging.INFO)
                log.log(level, "request", extra={"fields": {
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status,
                    "duration_ms": round(seconds * 1000, 1),
                }})
