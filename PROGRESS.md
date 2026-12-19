# Progress

## Phase 0 — Setup and design
- [x] 0.0 Project folder, git init, CLAUDE.md, .gitignore
- [x] 0.1 Install tools: WSL 3.0.5, Docker 29.10 (Compose v5.8), Terraform 1.17, AWS CLI 2.44, Go 1.27
  - Verified 2026-12-18, hello-world container runs
  - Checkpoint questions Ian still owes an answer to:
    1. Why run everything locally with Docker Compose before AWS?
    2. Why record failure snapshots for evals instead of breaking the live system 40 times?
- [x] 0.2 Design doc: README.md with architecture, incident flow, tools, scenarios, design decisions
  - Ian to review README and ask about anything he can't explain yet
- [x] 0.3 GitHub repo: https://github.com/ibharrat/incident-response-agent (public)

## Phase 1 — Demo system (next)
- [x] 1.1 Docker Compose skeleton + Postgres (demo-store/compose.yml, included from root docker-compose.yml)
  - Verified: healthy, init.sql ran, CHECK constraint blocks negative stock, data survives container recreate
- [x] 1.2 orders-api (Python/FastAPI): POST /orders, GET /orders/{id}, GET /health
  - Decisions (Ian): out of stock -> save 'rejected' + 409; inventory down -> 503, save nothing;
    save fails after reserve -> release stock (compensating action); plain SQL with psycopg
  - Contract inventory-svc must meet: POST /reserve {sku, qty} -> 200 / 409 out of stock /
    404 unknown sku; POST /release {sku, qty}
  - Verified: healthy; qty -5 -> 422; valid order -> 503 (no inventory yet), 0 rows saved
  - Found: unknown-host DNS lookup takes ~4s and isn't covered by the httpx timeout
- [ ] 1.3 inventory-svc (Go)
- [ ] 1.4 Structured JSON logs + Prometheus metrics
- [ ] 1.5 load-gen (fake traffic)

## Concepts covered (Ian can explain these)
- Docker runs the services; chaos.py breaks them; the agent diagnoses. Local first, same images to AWS.
- Windows vs Linux portability: containers, cross-compiling, paths/case/line endings, CI on Linux.
- Plain API call vs agent: the agent is a loop where the model picks the next step.
- The loop: send system prompt + tool definitions + full history -> model returns a tool call
  or a final report -> our code runs the tool -> append result -> repeat (with a step limit).
- The model is stateless; the history list is its memory. It never runs code, only names a tool.
- Tool choice is driven by the latest evidence + tool descriptions + system prompt.
- Tool definitions are JSON Schema sent every request; generated from Pydantic classes.
- Pydantic: validation at untrusted boundaries (2017, made famous by FastAPI); model output is untrusted input.

## Decisions for later phases
- Showcase plan: README with demo GIF/video + results table (primary); free read-only live
  dashboard on Vercel replaying real recorded investigations (no live OpenAI calls); full AWS
  stack brought up on demand with terraform apply for live interview demos, then destroyed.
- Phase 5 therefore needs a read-only "replay" mode in the dashboard.
- No storefront UI for the demo store (loadgen is the customer; FastAPI /docs for manual tests).
  Instead the dashboard gets a "System" panel: per-service status, orders/sec and error-rate
  chart from Prometheus, and a "Run chaos scenario" button for live demos.

## Later phases
1 demo services · 2 chaos script · 3 agent v1 · 4 evals · 5 dashboard · 6 AWS · 7 ship/resume
