# Incident Response Agent

An AI on-call agent that investigates failures in a microservice system the way an
on-call engineer would: it reads logs, checks metrics and looks at recent deploys,
finds the root cause, and proposes a fix. **It only proposes: a human decides.**

> Status: in development. See [PROGRESS.md](PROGRESS.md).

## Tech stack

| Area | Technologies |
|---|---|
| **AI agent** | Python, Claude API (tool calling, structured outputs), Pydantic |
| **Backend services** | Python (FastAPI), Go (net/http, pgx) |
| **Data** | PostgreSQL (plain SQL with psycopg and pgx) |
| **Observability** | Structured JSON logging, Prometheus |
| **Infrastructure** | Docker, Docker Compose |
| **Evaluation** | Automated evals: 15 recorded incidents, replay, pass/fail grader |

## Architecture

```
 THE STORE, LIVE                                    EVALS, REPLAYED

 load-gen ──orders──► orders-api ──► inventory-svc   record_incident.py breaks the store for
                          │               │          real, and saves what every tool returns
 chaos.py ──breaks──►     └──► Postgres ◄─┘                          │
                          │                                          ▼
                          ▼                          15 recorded incidents, each with
 container logs and status · Prometheus              its known correct answer
 metrics · deploy history                                            │
                          │                                          │
                          └───────────────┬──────────────────────────┘
                                          ▼  the same four read-only tools
                        ┌─────────────── AGENT ───────────────┐
                        │ Claude picks a tool, our code runs  │
                        │ it, repeat until the cause is found │
                        └─────────────────┬───────────────────┘
                                          ▼
                     report: evidence, root cause, proposed fix
                                          │
                          ┌───────────────┴───────────────┐
                          ▼                               ▼
              a human decides on the fix      grade.py scores it (evals only)
```

## How an incident flows

1. **Failure:** `chaos.py` breaks the store, for example by locking a database table.
2. **Start:** a person runs the agent in the terminal and describes the problem:
   "Customers say their orders are failing."
3. **Investigation:** the agent runs a tool-calling loop. The model asks for a tool,
   our Python code runs it, and the result goes back to the model, until it has enough evidence.
4. **Report:** the agent returns a structured report (Pydantic model): evidence, root cause,
   kind of failure, faulty service and a proposed fix.
5. **Decision:** a human reads the proposal and decides. The agent has no way to run a fix.

## Components

| Component | Tech | Role |
|---|---|---|
| `demo-store/` | Docker Compose, PostgreSQL | The system that breaks: services, database, load generator, deploy tool |
| `demo-store/services/orders-api` | Python, FastAPI | Demo service: takes orders, calls inventory |
| `demo-store/services/inventory-svc` | Go | Demo service: tracks stock in Postgres |
| `observability/` | Prometheus | Collects the metrics the agent reads |
| `chaos/` | Python, Docker SDK | Injects realistic failures |
| `agent/` | Python, Claude API, Pydantic | Investigates incidents, proposes fixes |
| `evals/` | Python | Records incidents, replays them to the agent and grades it |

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
  replay.py, test_replay.py   gives recorded incidents to the agent, and the checks on that
  grade.py, test_grade.py     the grader, and the checks on the grader itself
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

To run the agent on the live store (needs `ANTHROPIC_API_KEY` in `.env`, and costs money):

```
.venv/Scripts/pip install -r agent/requirements.txt         # first time only
.venv/Scripts/python agent/agent.py "Customers say their orders are failing."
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

There is no tool that changes anything. The model can only *propose* a fix in its report,
and a human decides what to do with it.

## Failure scenarios

| Scenario | Injected by | Expected root cause |
|---|---|---|
| Crash | killing a container | the service was killed and is not running |
| Bad config | deploying a wrong setting to `orders-api` | config change in a recent deploy |
| Slow database | a forgotten transaction locking a table | blocked queries, database lock |

The 15 recorded incidents are variations of these three. Out of memory and disk full may come later.

## Design decisions

- **Runs on one machine.** Everything runs in Docker Compose: changes take seconds, cost
  nothing, and reset easily, and anyone can start the whole system with one command.
- **The agent doesn't know where its data comes from.** The same four tools
  work on the **live** store or on a **recording** (an incident saved as JSON): `replay.py` swaps
  only the functions behind them, so the agent's code does not change. Each failure is recorded once
  and replayed in evals, so every version of the
  agent sees exactly the same evidence.
- **Tools read, humans act.** The model can only gather information. Anything that
  changes the system is only a proposal for a human.
- **Structured output.** The report is a Pydantic model, not free text, so evals can
  grade it automatically.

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
5. Terminal dashboard: watch an investigation, live or saved, in the terminal
6. Write-up and demo video

Possible later: out of memory and disk full scenarios, approving and running fixes from the dashboard.
