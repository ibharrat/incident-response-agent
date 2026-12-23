# Experiments

What was tested, what was measured, and what changed because of it. Newest last.

**Rules:** only measured numbers, never estimates. Every entry says how it was run and what
its limits are. Results that surprised us or went badly are kept too.

| # | Date | Question | Answer |
|---|---|---|---|
| 1 | 2026-12-22 | Do database timeouts make an outage easier to diagnose? | Yes: fails in 1.5s and the log names the cause |
| 2 | 2026-12-22 | How quickly does Prometheus notice a stopped service? | About 4s |
| 3 | 2026-12-22 | What does a database outage look like in the metrics? | Error rate and latency jump; `up` doesn't move |

Agent accuracy scores (Phase 4) will be in the [README](../README.md#evals), with details here.

---

## 1. Database timeouts

**Question:** with Postgres stopped, does a time limit on database calls give a faster and
clearer failure?

**Method:** stop Postgres, then send one order to orders-api and one direct `POST /reserve` to
inventory-svc. Run before and after adding the limits (1.5s in inventory-svc, 2s in orders-api).

| | Before | After |
|---|---|---|
| Direct `/reserve` | no answer; test client gave up at 6.0s | 500 in 1.5s |
| Order through orders-api | 503 in 2.0s | 503 in 1.5s |
| Cause in the inventory-svc log | `context canceled` | `context deadline exceeded` |

**Conclusion:** "context canceled" only says the caller hung up. "Deadline exceeded" says the
database didn't answer in time, which is a far better clue for the agent. The inner limit (1.5s)
must be shorter than the caller's (2s), or the caller leaves before the real cause is known.

**Also checked:** with the `orders` table locked, saving failed after 2.1s and the reserved stock
was put back (99998 before and after).

**Limits:** one run each.

## 2. Detecting a stopped service

**Question:** how long until Prometheus reports that a service is down?

**Method:** stop inventory-svc and poll the `up` metric until it changes, then start it again.
Prometheus scrapes every 5s.

| Event | Time to show in `up` |
|---|---|
| Service stopped | 4s |
| Service started again | 5s |

**Conclusion:** detection takes about one scrape interval.

**Limits:** one run; timed to the nearest second, starting after the stop/start command finished.

## 3. Postgres outage under steady traffic

**Question:** which metrics reveal a database outage?

**Method:** about 4 orders/s for just over a minute, with Postgres stopped for roughly 20s in the
middle. Queries from [queries.md](../observability/queries.md), each covering the last 30s.
Result of the orders: 191 confirmed (201), 107 failed (503).

| Time | State | orders-api error rate | orders-api p95 | inventory-svc error rate | inventory-svc p95 | `up` (both) |
|---|---|---|---|---|---|---|
| 16s | normal | 0% | 0.05s | no errors | 0.02s | 1 |
| 29s | Postgres stopped | 30% | 1.92s | 30% | 1.95s | 1 |
| 41s | Postgres stopped | 75% | 1.97s | 88% | 1.97s | 1 |
| 54s | Postgres restarted | 73% | 2.34s | 70% | 1.95s | 1 |
| 67s | recovering | 35% | 2.34s | 13% | 1.80s | 1 |

**Conclusions:**
- `up` stayed at 1 throughout: the services were running but not working. The alert must use the
  error rate.
- Both services show the same symptoms, so metrics alone don't say which one is at fault. The
  agent needs the logs as well.
- Metrics lag behind recovery, because each reading still includes the last 30s.

**Surprise:** in a separate single request, the same outage failed in under 0.25s instead of
hitting the 1.5s limit. An outage can look fast or slow, so latency alone isn't a reliable signal.

**Limits:** one run on a laptop. p95 is estimated from histogram buckets. The script wasn't saved;
repeat this with the load generator (1.5) and chaos script (Phase 2).

---

## Template

```
## N. Title
**Question:**    what we want to find out
**Method:**      what was run, with which settings, on which commit
**Result:**      table of measured numbers
**Conclusion:**  what it means, and what changed because of it
**Limits:**      number of runs, and what this doesn't prove
```
