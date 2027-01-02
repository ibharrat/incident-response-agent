# Prometheus queries

Paste these into http://localhost:9090. The agent's `get_metrics` tool uses the
same three calculations for one service at a time, with `[1m]` instead of `[30s]`.
`[30s]` means "look at the last 30 seconds". `sum by (job)` gives one line per service.

**Is each service answering?** (1 = yes, 0 = no)
```promql
up
```

**Requests per second**
```promql
sum by (job) (rate(http_requests_total[30s]))
```

**Error rate** (share of requests that got a 5xx; 0.05 = 5%)
```promql
sum by (job) (rate(http_requests_total{status=~"5.."}[30s]))
/
sum by (job) (rate(http_requests_total[30s]))
```
No result for a service means it had no traffic, or hasn't had a 5xx since it started.

**p95 latency in seconds** (95% of requests were faster than this; estimated from the buckets)
```promql
histogram_quantile(0.95, sum by (job, le) (rate(http_request_duration_seconds_bucket[30s])))
```
