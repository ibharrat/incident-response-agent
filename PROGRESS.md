# Progress

## Phase 0 — Setup and design
- [x] 0.0 Project folder, git init, CLAUDE.md, .gitignore
- [x] 0.1 Install tools: WSL 3.0.5, Docker 29.10 (Compose v5.8), Terraform 1.17, AWS CLI 2.44, Go 1.27
  - Verified 2026-12-18, hello-world container runs
  - Checkpoint questions Ian still owes an answer to:
    1. Why run everything locally with Docker Compose before AWS? (dropped with AWS, 2026-12-30)
    2. Why record failure snapshots for evals instead of breaking the live system 40 times?
- [x] 0.2 Design doc: README.md with architecture, incident flow, tools, scenarios, design decisions
  - Ian to review README and ask about anything he can't explain yet
- [x] 0.3 GitHub repo: https://github.com/ibharrat/incident-response-agent (public)

## Phase 1 — Demo system (done 2026-12-22)
- [x] 1.1 Docker Compose skeleton + Postgres (demo-store/compose.yml, included from root docker-compose.yml)
  - Verified: healthy, init.sql ran, CHECK constraint blocks negative stock, data survives container recreate
- [x] 1.2 orders-api (Python/FastAPI): POST /orders, GET /orders/{id}, GET /health
  - Decisions (Ian): out of stock -> save 'rejected' + 409; inventory down -> 503, save nothing;
    save fails after reserve -> release stock (compensating action); plain SQL with psycopg
  - Contract inventory-svc must meet: POST /reserve {sku, qty} -> 200 / 409 out of stock /
    404 unknown sku; POST /release {sku, qty}
  - Verified: healthy; qty -5 -> 422; valid order -> 503 (no inventory yet), 0 rows saved
  - Found: unknown-host DNS lookup takes ~4s and isn't covered by the httpx timeout
- [x] 1.3 inventory-svc (Go): GET /stock/{sku}, POST /reserve, POST /release, GET /health
  - Claude wrote the skeleton, go.mod/go.sum (pgx v5), multi-stage distroless Dockerfile (22 MB,
    binary has a `healthcheck` subcommand), compose block (127.0.0.1:8080).
  - Ian wrote `reserve`: atomic `UPDATE ... WHERE sku = $2 AND stock >= $1`; if 0 rows, a second
    lookup (his choice: Exec + RowsAffected on a SELECT, instead of QueryRow + pgx.ErrNoRows)
    separates 404 unknown from 409 sold out; both DB errors logged separately -> 500.
  - Verified 2026-12-21: direct 200/409/404/400 (bad qty, broken JSON), stock drops and release
    restores it; order via orders-api -> 201 + 'confirmed' row; stock forced to 5, order 6 ->
    409 + 'rejected' row (stock restored to 40000 after).
  - Found: with Postgres stopped, /health answers 503 within 2s, but /reserve has no DB timeout of
    its own: it hung until the client gave up (curl, 10s), then logged `context canceled`.
    orders-api's 2s INVENTORY_TIMEOUT_S hides this from customers (they get 503). Candidate fix:
    context.WithTimeout per DB call. Also a realistic clue for the agent in Phase 2/3.
- [x] 1.4 Structured JSON logs + Prometheus metrics
  - Decisions (Ian): shared X-Request-ID across services; log every request except successful
    /health and /metrics; fix the inventory-svc DB timeout now
  - [x] 1.4a logging (Claude): orders-api/jsonlog.py, inventory-svc/logging.go, same field names.
    Verified 2026-12-22: all lines valid JSON; IDs match across services for 201, 404 and DB-down
  - [x] 1.4a DB timeouts (Claude, at Ian's request): inventory-svc 1.5s total per request
    (context.WithTimeout); orders-api DB_TIMEOUT_S=2 for the connection wait and per query
    (statement_timeout). Verified with locked tables and Postgres stopped: fails in ~1.5-2s, logs
    `context deadline exceeded` / `statement timeout`, and stock is released when the save fails
  - [x] 1.4a checkpoint: Ian explained why the inner timeout must be shorter than the caller's.
    Still open: how to find one failed order's log lines across both services (request_id)
  - Known gaps: if inventory's reply is lost after a reserve, the stock stays reserved (fix: idempotency key)
  - [x] 1.4b metrics (Claude wrote and explained each step)
    - [x] orders-api /metrics (metrics.py), called from the middleware in jsonlog.py
    - [x] inventory-svc /metrics (metrics.go): same names, labels and buckets
    - [x] Prometheus v3.17.0 container (observability/), scrapes both every 5s, keeps 7 days
    - [x] PromQL queries (observability/queries.md). Verified with ~4 orders/s and Postgres stopped
      for ~20s: error rate 0 -> ~75-88%, p95 ~0.05s -> ~2s, both recovering afterwards
    - Finding: `up` stayed 1 for both services in that outage; only error rate and latency showed it
    - Verified before commit: 26/26 checks (every endpoint, logs, metrics, DB outage, recovery)
    - Later: cAdvisor for container CPU/memory (the agent needs it for the out-of-memory scenario)
- [x] 1.5 load-gen (Claude wrote): Python/asyncio in its own container (demo-store/load-gen/)
  - ~2 orders/s with random gaps, ~5% customer mistakes (404/422); a JSON summary every 10s
  - Verified: error rate 0% in normal traffic despite the bad orders; ~31% ~15s into a Postgres outage;
    load-gen kept running through it; stops in 1s
  - Pause it when not testing (docker compose stop load-gen): SKU-006 sells out after ~2 days
  - Data lives in Docker volumes: survives restarts and `down`, erased by `down -v` (see README)

## Phase 2 — Chaos script (built 2026-12-27)
- Decisions (Ian): first scenarios are crash, slow database, bad config; crash = kill and stay down;
  slow database = a forgotten transaction locking `products`; reset = undo the failure + reset data,
  keep Prometheus history. Out of memory and disk full come later, during evals.
- [x] 2.1 chaos/chaos.py (Claude wrote): `crash`, `reset`, `status`. Runs on the laptop from `.venv`
  - Verified 2026-12-25 (one run): inventory-svc exited 137 and stayed down, `up` 0 within 10s,
    orders-api error rate ~97% after 25s; reset took 14s and left all services healthy
  - Found: inventory-svc logs nothing when killed; the clues are its exit code, `up`, and orders-api's
    `Name or service not known`. Each failed order takes ~4s (DNS), so the error rate was still
    empty 10s after the crash
  - Checkpoint question for Ian: how can the agent tell a crash from a Postgres outage?
- [x] 2.1 review: went through chaos.py with Ian (2026-12-27); he ran `crash` and `reset` himself
  - Covered: dispatch table (`SCENARIOS`, `commands`), `**` unpacking, argparse `choices`, what reset does,
    volumes vs containers, crash vs Postgres outage (`up`, exit code, error type)
  - Finding: just after reset, a 1-minute average still showed 503s although the store was fixed.
    The agent must not treat a recent average as proof that something is broken now
- [x] 2.2 `slow-db` (Claude wrote): a background psql session locks `products` and never commits;
  `log_lock_waits=on` in compose.yml so Postgres logs who is waiting
  - Verified 2026-12-27 (one run): every container healthy, valid orders 503 after ~1.5s, Postgres log
    names the waiting query and the process holding the lock
- [x] 2.3 `bad-config` + demo-store/deploy.py (Claude wrote): orders-api gets port 8081 instead of 8080 for
  inventory-svc. deploy.py records each change in demo-store/deploys.jsonl (gitignored; reset deletes it)
  - Chosen over a wrong DB URL: customers see the same 503 as in the crash, and no password is recorded
  - Verified 2026-12-27 (one run): every container healthy, `up` 1, orders-api logs `Connection refused`
  - Known gaps: a deploy replaces the container, so its older logs are lost. The history only ever holds
    the bad change, so "blame any deploy" would score well: add harmless deploys to the evals
- [ ] 2.2/2.3 review: explained to Ian, not yet explained back. Open question: why does `status` show
  everything healthy during `slow-db`? (/health only pings the database, it never touches `products`)
- 2.4 (measure each scenario, record in docs/experiments.md) moved into Phase 4, where every failure is recorded anyway
- If disk full is ever added: use Postgres, because inventory-svc never writes to disk

## Phase 3 — agent-v1 (trials done 2026-12-30; next: Phase 4)
- Decisions (Ian, 2026-12-28): Claude API instead of OpenAI (no agent code existed yet, so nothing to port);
  Messages API with our own loop and history, not a prebuilt runner; Haiku 5.5 for every version
  (`ANTHROPIC_MODEL` in .env). Ian dropped the larger-model comparison on 2026-12-30: focus on code improvements
- The API key belongs to a separate Console account with its own billing. It lives only in .env
  (why: see Conventions in CLAUDE.md)
- [x] 3.1 agent/ folder, dependencies, one test call (Claude); Console account and ANTHROPIC_API_KEY in .env (Ian)
  - Written 2026-12-29: agent/config.py (reads .env without touching environment variables), agent/check_api.py
  - Verified: a missing key and a rejected key both give a clear message
  - Verified with the real key: Haiku 5.5 replied, stop_reason end_turn, 25 tokens in, 53 out
  - Ian explained back: the history list holds both what the model said and what each tool returned
  - Agreed layout: agent/tools.py is separate from chaos.py (which knows the answer) and from the loop
- [x] 3.2 four read-only tools: status, logs, metrics, recent changes (Claude writes and explains)
  - Decision (Ian): tools report only facts; the reasoning is left to the agent. So status does not include
    the error rate, and its description says a passing health check does not prove orders succeed
  - [x] `get_service_status` in agent/tools.py: all services in one call, no arguments (README planned one per call)
    Verified 2026-12-29: healthy; Prometheus unreachable; slow-db (all healthy while an order got 503);
    crash (exited, exit_code 137, prometheus_up 0). Not run during bad-config
  - [x] `get_logs(service, errors_only=False)`: last 50 lines; the optional filter is Claude's choice (Ian picked this)
    Inputs are a Pydantic class: it generates the schema Claude reads, and checks what Claude sends back.
    `run_tool(name, arguments)` does the lookup and check, and returns problems as text; the loop (3.4) calls it
  - Found: Postgres reports lock waits at its normal LOG level, so an errors-only filter would hide the key
    slow-db clue. The filter is therefore ignored for postgres
  - Found: logs of earlier runs stay after a reset, and for slow-db Postgres then logs the exact LOCK statement.
    Phase 4 recordings must cut the logs to the incident itself, or old runs leak into new ones
  - Verified 2026-12-29: bad inputs give clear errors; clues visible in crash, slow-db and bad-config
  - [x] `get_metrics(service)`: requests/s, error rate and p95, one row per minute for the last 10 minutes
    Ian chose fixed queries over letting Claude write PromQL: with few metrics, tested queries are more
    reliable (a misspelled metric name returns an empty "success", not an error)
    Verified 2026-12-29 (one slow-db run): orders-api 0% -> 98% errors, p95 0.05s -> 1.97s within ~65s;
    bad service and unreachable Prometheus give clear errors
  - [x] `get_recent_changes()`: last 10 changes from deploys.jsonl, exactly as recorded (Ian: no hints)
    Verified 2026-12-29: empty history; bad-config shows port 8080 -> 8081; the API accepts all 4 tool
    definitions (1,088 input tokens in total with a one-word message)
- [x] 3.3 report format: agent/report.py (Claude wrote it at Ian's request; review before he has to explain it)
  - Fields: evidence, root_cause, category, faulty_service, proposed_fix. Ian chose the three text fields; Claude added
    category and faulty_service (fixed choices, including unknown) so the evals can grade automatically
  - Sent with `messages.parse(..., output_format=Report)` next to `tools`; `parsed_output` is None while Claude asks for tools
  - Checked 2026-12-29 with two pasted-evidence calls (not an eval): full bad-config evidence -> bad_config / orders-api;
    healthy status only -> unknown / unknown
- [x] 3.4 agent loop (Ian wrote TODO 1-5, with hints and review)
  - Verified 2026-12-30 (one run, healthy store, "Customers say their orders are failing."): 4 steps, ended with a report,
    unknown / unknown. It said "a few percent" of orders fail; the logs show 5.6% rejected (4xx) in the 10 minutes before
  - Found in that run: it claimed the failures began at 20:51. They began at 20:16, when load-gen started; 20:51:14 is
    just the oldest of the 50 lines get_logs returned. Idea for Phase 4: get_logs says when older matches were cut off
  - Still owed: Ian explains one trip round the loop in his own words
  - Skeleton in agent/agent.py (Claude) with 5 TODOs for Ian. A solved copy, kept outside the repo, ran the full loop
    on 2026-12-30 UTC: healthy store, 3 steps, ~32,000 input + 2,700 output tokens, about half a cent
  - Found in that run: errors_only makes normal customer mistakes (404/422) look like a big share of traffic, and the
    agent claimed "a third" of orders failed (load-gen makes ~5% mistakes). It also read the lock logs of an earlier
    slow-db test, though it noticed they were old. Keep agent-v1 as it is; both are candidates to improve in Phase 4
    Ideas to test then, one at a time: get_logs says how many lines matched out of how many searched; a 4xx rate in
    get_metrics; a prompt rule to take percentages from metrics, not filtered logs
- [x] 3.5 run it during crash, slow-db and bad-config (`chaos.py reset` between runs): break the store and see whether the agent finds the cause
  - [x] crash, 2026-12-30 (one look, not an eval): right service and cause (SIGKILL, exit 137), but category `unknown`
    instead of `crash`. Likely reason: report.py never says what counts as a crash. Candidate for agent-v2, after agent-v1 is scored
  - It again took the oldest log line it was shown as the start (21:15:11; the first 503 was 21:14:22), and suggested
    adding a restart policy, though one exists (`on-failure`; no tool shows it, and Docker ignores it after a manual kill)
  - [x] bad-config, 2026-12-30 (one look, not an eval): correct, `bad_config` / orders-api, in 3 steps with 24,890 input +
    1,504 output tokens. Recording deleted 2027-01-01 (still in git history)
  - Third time it took the oldest log line it was shown as the start (said 00:10:02; the first 503 was 00:08:22)
  - agent/record_run.py (Claude): runs the agent unchanged and saves every tool result, reply and token count
  - Run bad-config before slow-db, and wait until get_metrics shows 10 clean minutes: a reset does not clear Prometheus,
    and slow-db leaves lock messages in the Postgres log
  - [x] slow-db, 2026-12-30 (one look, not an eval): correct, `slow_database` / postgres, in 3 steps with 22,639 input +
    1,585 output tokens. Recording deleted 2027-01-01 (still in git history)
  - It named the process holding the lock, and said it could not tell what that process was doing (true: no tool shows it).
    It took the start time from the metrics this time, and got it right to the minute
- [ ] **RESUME HERE:** Phase 4, the agent-v1 baseline. Everything is built and rehearsed; no paid or scored run yet
  1. Claude and Ian go through all of evals/ until Ian can explain it: incidents.py, crash-1.json,
     record_incident.py, replay.py + agent/record_run.py, grade.py, read_reports.py, the two tests
  2. One paid test run: `.venv\Scripts\python.exe evals/replay.py agent-v1 crash-1`, then read the saved file
  3. The full set: `.venv\Scripts\python.exe evals/replay.py agent-v1 all --runs 3` (finished runs are skipped)
  4. Score it: `.venv\Scripts\python.exe evals/grade.py evals/runs/agent-v1/*.json`
  5. Read the practice reports: `.venv\Scripts\python.exe evals/read_reports.py agent-v1`, then fill in docs/experiments.md
  - Do not edit agent.py, tools.py or report.py until the baseline is finished: the grader refuses to mix code versions
  - Rehearsed 2027-01-01 with a fake Claude (no API calls): 45 runs, a lost connection, continuing, grading and reading
  - Estimated cost of the full set: about $0.15 (45 x ~$0.0032, from the tokens of the two live trials)
- [ ] Phase 4 recorder (Claude, 2026-12-30): evals/incidents.py (the 15 incidents, 6 held out; Ian approved the plan) and
  evals/record_incident.py (causes one for real, saves the tools' answers to every possible call, resets)
  - chaos.py can now crash any service, lock either table and deploy any wrong setting. Tried briefly on 2026-12-30: a 0.001s
    timeout, https, a locked `orders` table, and killing postgres or orders-api all stopped valid orders; reset undid each one
  - Fixed: deploy.py put earlier changes back to their defaults, so its history could disagree with what was running
  - [x] Test recording of crash-1 (2026-12-30): checked by hand, evidence complete and nothing gives the answer away
  - [x] Recorded the other 14 (2026-12-30, 7:58 to 11:18 PM), none needed repeating. All 15 pass automatic checks (all 10
    calls saved, right answer, timing as planned, nothing gives the answer away). The practice ones were also read;
    the 6 held-out ones were not, so their evidence stays unseen
  - [x] grade.py reads the correct answer from the recording each run names (2026-12-30). The live trials name no
    recording, so it refuses to grade them
  - [x] Replay: evals/replay.py + test_replay.py (Claude, 2026-12-31). Only the functions behind the tools are swapped, so
    the agent and its argument checks run unchanged. Runs go to evals/runs/VERSION/; interrupted batches can be continued
    - [x] `find_answer` (Claude wrote it at Ian's request, 2026-12-31); `python evals/test_replay.py` passes.
      Ian still to explain replay back
    - Checked without calling Claude, using a solved copy outside the repo and a fake Claude: saving, skipping finished
      runs, setting aside a lost connection, and grading
- [ ] Phase 4 grader: evals/grade.py + test_grade.py (Claude wrote them at Ian's request, 2026-12-30). Ian chose several
  pass/fail checks; rules are in docs/experiments.md. Ian still to review and explain it back
  - Checked again 2026-12-31 (Claude). Fixed: a run stopped with Ctrl+C was saved as if the agent gave no report, and
    `*.json` did not work in PowerShell. Added: average cost, practice and held-out rows, a warning for an incomplete set
  - Decided 2027-01-01, before any score (Claude's suggestions; Ian asked it to finish what was left, and can still change
    them before the baseline): 3 runs per incident; read the practice reports after every version, the held-out ones once at the end

## Concepts covered (Ian can explain these)
- Docker runs the services; chaos.py breaks them; the agent diagnoses. Everything runs locally.
- Windows vs Linux portability: containers, cross-compiling, paths/case/line endings, CI on Linux.
- Plain API call vs agent: the agent is a loop where the model picks the next step.
- The loop: send system prompt + tool definitions + full history -> model returns a tool call
  or a final report -> our code runs the tool -> append result -> repeat (with a step limit).
- The model is stateless; the history list is its memory. It never runs code, only names a tool.
- Tool choice is driven by the latest evidence + tool descriptions + system prompt.
- Tool definitions are JSON Schema sent every request; generated from Pydantic classes.
- Pydantic: validation at untrusted boundaries (2017, made famous by FastAPI); model output is untrusted input.
- Who runs what: Claude only returns a tool name and arguments; run_tool runs our function. Required vs optional
  arguments (no default vs default); a missing required one comes back to Claude as an error it can correct.
- Fixed queries vs letting the model write its own (get_metrics vs raw PromQL): more freedom, more ways to go wrong.
- Why Claude's reply must be saved: Claude keeps nothing between requests, so without it the context is lost (Ian
  explained this back). Also covered: each tool_result must match a tool_use id in the history, or the API rejects it.
- Covered, not yet explained back: tool calling vs MCP (MCP is a standard way for an app to use tools in a separate
  program; we import ours directly, as only one app needs them); the outer loop (steps) vs the inner loop (blocks of
  one reply); what `response` holds; `messages` as a list of role/content dictionaries.
- Docs: https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls (closest to TODOs 2-5)
- Covered, not yet explained back: the Report class is used at both ends (schema out, object in); the schema
  guarantees the shape of the answer, not that it is true.

- Go basics: `:=`, multiple return values, `if err != nil { ...; return }`, handlers (w, r),
  methods `(s *server)`, structs + JSON tags, Capitalized = public (why fields are SKU/Qty),
  pointers `&x`/`*T`, defer, maps, unused variables are compile errors.
- go.mod (module name + deps, direct vs indirect), go.sum (hashes checked at BUILD time against
  tampered libraries — not on requests). Import paths = where the code lives; module proxy.
- Service-to-service trust here = network isolation; TLS/mTLS/signing are separate tools.
- Services talk to each other over HTTP; to Postgres over SQL (drivers psycopg / pgx).
- FastAPI (HTTPException, JSONResponse) = server side; httpx = client side. Go's net/http does both.
- Why Go for inventory-svc: resume gap (Upwind, Runpod), fits small fast services, cloud tools are
  Go; Python where the AI ecosystem is. Mixed languages make the agent's evidence more varied.
- Reserve = take stock immediately (real stores: hold then deduct; we have no payments).
  Release = add the qty back (compensating action); stock is just a per-row counter.
- HTTP: request (method, path, headers, body stream, context) vs response (status YOU choose,
  headers, body); ResponseWriter order headers -> WriteHeader -> Write; one response per request.
- http.Status* constants are named ints; 2xx writeJSON vs 4xx/5xx writeError; 409 vs 404 vs 500.
- SQL: $1/$2 are positional placeholders (prevent injection); WHERE picks rows before SET;
  command tag ("UPDATE 1") -> RowsAffected; Exec vs QueryRow+Scan; viewing data with psql.
- Go: `if x := f(); cond` scope, shadowing with := in inner blocks, err is only a convention,
  Printf verbs %s %d %v, pointers (&/*) and why Scan/Decode need them, name-then-type fields.
- Logging: the app emits (JSON to stdout), the platform collects (Docker here, CloudWatch on AWS).
- Timeouts: inner limit shorter than the caller's; covers slow queries as well as failed connections;
  without them stuck requests use up the connection pool (cascading failure).
- 404/409 are not errors: the store is working correctly when it returns them.
- Docker volumes hold the data, not the containers; `down -v` erases them.
- Metrics: totals (counters) in the app's memory, Prometheus pulls them every 5s and stores them;
  `up` comes from Prometheus because a dead service can't report itself. Middleware is a separate
  file but the same process.

## Decisions for later phases
Written before the plan below was scoped down; where they differ, the plan wins (phase numbers too).
- Showcase plan: README with a demo GIF/video of the terminal dashboard + results table. No web page (Ian, 2027-01-01).
- Before shipping: pin Python dependencies with hashes (uv or pip-tools lock file) for orders-api and
  the agent; requirements.txt currently uses >= ranges with no hash checking (Go has go.sum).
- No storefront UI for the demo store (loadgen is the customer; FastAPI /docs for manual tests).

## Plan (scoped down 2026-12-27)
Goal: the agent diagnoses 3 failures (crash, slow database, bad config), with a real measured score.
1. Finish Phase 2: slow database, bad config (done)
2. Phase 3, agent-v1: a terminal script with 4 read-only tools (status, logs, metrics, recent changes)
   and a simple first prompt. Keep the tools separate from the loop, so the evals can swap in recorded incidents.
3. Phase 4, evals: measure each scenario (was 2.4), record about 15 incidents (5 per failure), baseline agent-v1 unchanged, then change one
   thing at a time and re-score on the same recordings. Keep some cases aside, unseen while improving.
4. Phase 5, terminal dashboard (Ian, 2027-01-01, instead of a web page): built once the agent is done. Shows the steps,
   evidence and final report in the terminal, for a live run or a saved one (no Claude calls)
5. Phase 6, ship: README with a 60-90s video of the dashboard and the results table. Resume-ready from here.
6. ~~Phase 7, AWS~~ dropped 2026-12-30 (Ian): no time for it, and the agent and its evals show more skill.
   GitHub Actions was part of that phase; running the tests on each push is still possible without AWS

Later, if there is time: out of memory (needs cAdvisor), disk full, agent web API and alerts
that start it, approve/reject in the dashboard, GitHub Actions, memory of past incidents.
