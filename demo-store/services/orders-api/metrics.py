"""Prometheus metrics for orders-api. inventory-svc uses the same names and labels.

This file only keeps running totals in memory. Prometheus visits GET /metrics every
few seconds, reads the totals, and stores them with a timestamp.
"""

from prometheus_client import Counter, Histogram

# Counter: a number that only goes up. Each combination of labels is counted separately.
REQUESTS = Counter(
    "http_requests_total", "Finished HTTP requests",
    ["method", "path", "status"],
)

# Histogram: counts how many requests finished within each time limit ("bucket", in seconds).
# 1.5 and 2 are our timeouts, so requests that hit them land in recognisable buckets.
DURATION = Histogram(
    "http_request_duration_seconds", "Time taken to handle a request",
    ["method", "path"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 1.5, 2, 2.5, 5],
)


def record_request(method: str, path: str, status: int, seconds: float) -> None:
    REQUESTS.labels(method, path, str(status)).inc()
    DURATION.labels(method, path).observe(seconds)
