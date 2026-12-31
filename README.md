# Incident Response Agent

An AI on-call agent that investigates failures in a microservice system the way an
on-call engineer would: it reads logs, checks metrics and looks at recent deploys,
finds the root cause, and proposes a fix. **No fix runs until a human approves it.**

> Status: in development. See [PROGRESS.md](PROGRESS.md).

## Tech stack

| Area | Technologies |
|---|---|
| **AI agent** | Python, Claude API (tool calling, structured outputs), Pydantic |
| **Backend services** | Python (FastAPI), Go (net/http, pgx) |
| **Frontend** | Next.js, React, TypeScript |
| **Data** | PostgreSQL (plain SQL with psycopg and pgx) |
| **Observability** | Structured JSON logging, Prometheus, cAdvisor |
| **Infrastructure** | Docker, Docker Compose |
| **CI/CD and testing** | GitHub Actions, pytest, automated eval suite with graders |

## Architecture

This is the full design. The first version is smaller: see the [roadmap](#roadmap).

```
 load-gen ──orders──►┌─────────── DEMO STORE (the system that breaks) ───────────┐
                     │                                                           │
 chaos.py ──breaks──►│   orders-api (Python) ──────► inventory-svc (Go)          │
                     │            │                        │                     │
                     │            └──────► Postgres ◄──────┘                     │
                     │                                                           │
                     └─────────────────────────────┬─────────────────────────────┘
                                                   │ emits JSON logs, metrics,
                                                   │ container status; deploy.py
                                                   ▼ records every change
                     ┌───────────────── TELEMETRY (the evidence) ────────────────┐
                     │  container logs · Prometheus metrics · container status · │
                     │  deploy history                                           │
                     └──────────────┬─────────────────────────────▲──────────────┘
                   alert rule fires │                             │ tools READ the
                    POST /incidents │                             │ evidence (read-only)
                                    ▼                             │
                     ┌─────────────────────── AGENT API (FastAPI) ───────────────┐
                     │  Claude tool-calling loop → root-cause report + proposed  │
                     │  fix. Never touches the store directly.                   │
                     └─────────────────────────────┬─────────────────────────────┘
                                                   ▼ saves report as "pending"
                     ┌─────────────────────┐   ┌───────────────────────────────┐
                     │ DASHBOARD (Next.js) │◄─►│ Postgres (agent DB)           │
                     │ human approves fix  │   │ incidents · steps · approvals │
                     └──────────┬──────────┘   └───────────────────────────────┘
                                │
                                └─ approved fix only ─► executor ─► Docker restarts or
                                                                    rolls back the store
```

## How an incident flows

1. **Failure:** `chaos.py` breaks the system, for example by filling the disk on `inventory-svc`.
2. **Trigger:** an alert rule (error rate > 5% for 1 minute) sends `POST /incidents` to the agent API.
3. **Investigation:** the agent runs a tool-calling loop. The model asks for a tool,
   our Python code runs it, and the result goes back to the model, until it has enough evidence.
4. **Report:** the agent returns a structured report (Pydantic model): root cause,
   evidence, confidence, and a proposed fix.
5. **Approval:** the proposal is stored as `pending`. A human approves or rejects it
   in the dashboard. Only an approved fix is executed.

## Components

| Component | Tech | Role |
|---|---|---|
| `demo-store/` | Docker Compose, PostgreSQL | The system that breaks: services, database, load generator, deploy tool |
| `demo-store/services/orders-api` | Python, FastAPI | Demo service: takes orders, calls inventory |
| `demo-store/services/inventory-svc` | Go | Demo service: tracks stock in Postgres |
| `observability/` | Prometheus, cAdvisor | Collects the metrics the agent reads |
| `chaos/` | Python, Docker SDK | Injects realistic failures |
| `agent/` | Python, FastAPI, Pydantic, Claude API | Investigates incidents, proposes fixes |
| `evals/` | Python | Replays recorded incidents and grades the agent |
| `dashboard/` | Next.js, PostgreSQL | Incident timeline, agent steps, approve/reject |

### What's in the repo today

```
docker-compose.yml            starts everything (includes the two compose files below)
demo-store/                   THE SYSTEM THAT BREAKS
  compose.yml                 postgres, orders-api, inventory-svc, load-gen
  db/init.sql                 tables and starting stock
  services/orders-api/        Python
    main.py                   endpoints and database code
    jsonlog.py                middleware: request ID, JSON logs, calls metrics.py
    metrics.py                request counter and duration histogram
  services/inventory-svc/     Go, same split
    main.go                   endpoints and database code
    logging.go                middleware: request ID, JSON logs, calls metrics.go
    metrics.go                request counter and duration histogram
  load-gen/main.py            fake customers: about 2 orders per second
  deploy.py                   changes a setting and records the change
observability/                COLLECTS THE EVIDENCE
  compose.yml                 the Prometheus container
  prometheus.yml              which services to collect from, and how often
  queries.md                  error rate, latency and traffic queries
chaos/chaos.py                breaks the store on purpose, and resets it
agent/                        INVESTIGATES
  agent.py                    the agent loop and its instructions
  tools.py                    the four read-only tools
  report.py                   the format of the final report
  config.py, check_api.py     settings from .env, and a test call to the Claude API
  record_run.py               runs the agent once and saves every step
evals/                        MEASURES THE AGENT
  incidents.py                the 15 planned incidents and their correct answers
  record_incident.py          causes an incident for real and saves the evidence
  incidents/                  the recorded incidents
  grade.py, test_grade.py     the grader, and the checks on the grader itself
docs/runs/                    full recordings of single agent runs
docs/experiments.md           what was tested, measured and learned
```

Local pages: orders-api <http://localhost:8000/docs> · Prometheus <http://localhost:9090>

### Running it and resetting the data

```
docker compose up -d --build        # start everything (needs .env, see .env.example)
docker compose stop load-gen        # pause the fake customers when not testing
docker compose start load-gen
```

Orders, stock and metrics are stored in Docker volumes (`pgdata`, `promdata`), not inside the
containers, so they survive restarts:

| Command | Orders and stock | Metrics history |
|---|---|---|
| `docker compose restart`, or `stop` / `start` | kept | kept |
| `docker compose down`, then `up -d` | kept | kept |
| `docker compose down -v`, then `up -d` | **erased**, `init.sql` runs again | **erased** |

To break the store, or to reset it and keep the metrics, use the chaos script:

```
python -m venv .venv                                        # first time only
.venv/Scripts/pip install -r chaos/requirements.txt         # first time only (Mac/Linux: .venv/bin/pip)
.venv/Scripts/python chaos/chaos.py status                  # what state is each container in?
.venv/Scripts/python chaos/chaos.py crash                   # kill inventory-svc
.venv/Scripts/python chaos/chaos.py slow-db                 # lock the products table
.venv/Scripts/python chaos/chaos.py bad-config              # deploy a wrong setting to orders-api
.venv/Scripts/python chaos/chaos.py reset                   # undo any of them, clear orders, refill stock
```

Left running nonstop, load-gen sells out the lowest-stock product in about two days, and orders
for it then return 409.

## Agent tools

| Tool | Kind | What it does |
|---|---|---|
| `get_logs(service, errors_only)` | read | Last 50 log lines of a service, optionally only warnings and errors |
| `get_metrics(service)` | read | Requests per second, error rate and p95 latency, minute by minute for 10 minutes |
| `get_recent_changes()` | read | Last 10 config changes: time, service, setting, old and new value |
| `get_service_status()` | read | Every service: state, start time, health check, exit code, Prometheus `up` |

Fixes (`restart_service`, `rollback_deploy`, `scale_service`) are **not** tools the
model can call. The model can only *propose* one in its report, and the proposal waits
for human approval.

## Failure scenarios

| Scenario | Injected by | Expected root cause |
|---|---|---|
| Crash | killing the container | process exited / crash loop |
| Out of memory | memory limit set too low | OOM kill |
| Disk full | filling the container's disk | no space left on device |
| Bad config | deploy with the wrong port for `inventory-svc` | config change in a recent deploy |
| Slow database | a forgotten transaction locking the `products` table | blocked queries, database lock |

The first version covers crash, slow database and bad config. Out of memory and disk full come later.

## Design decisions

- **Runs on one machine.** Everything runs in Docker Compose: changes take seconds, cost
  nothing, and reset easily, and anyone can start the whole system with one command.
- **The agent doesn't know where its data comes from.** Tools read from a
  `TelemetrySource` interface with two implementations: **live** (the running system)
  and **snapshot** (a recorded incident saved as JSON). Each failure is recorded once
  and replayed in evals, so eval runs are fast, cheap and repeatable: the agent sees
  exactly the same evidence each time, so a score change means the agent changed.
- **Tools read, humans act.** The model can only gather information. Anything that
  changes the system is a proposal that a human approves.
- **Structured output.** The report is a Pydantic model, not free text, so evals can
  grade it automatically and the dashboard can display it reliably.

## Evals

A suite of recorded incidents, each with a known root cause and automated graders that
check whether the agent identified it. The score is tracked across agent versions. The model stays
the same, so a change in score comes from the code.

| Agent version | Model | Root-cause accuracy | Cost per incident | Notes |
|---|---|---|---|---|
| agent-v1 | Claude Haiku 5.5 | not measured yet | not measured yet | baseline |

Experiments run along the way, with methods and measurements: [docs/experiments.md](docs/experiments.md).

## Roadmap

0. Setup and design (done)
1. Demo services (FastAPI, Go, Postgres) in Docker Compose (done)
2. Chaos script: crash, slow database, bad config (done)
3. agent-v1: a terminal script that investigates and proposes a fix (done)
4. Eval suite: 15 recorded incidents, baseline score, then iterate (in progress)
5. Write-up and demo video
6. Replay page: step through saved investigations in the browser

Later: out of memory and disk full scenarios, approving fixes in the dashboard.
