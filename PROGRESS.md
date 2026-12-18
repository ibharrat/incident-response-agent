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
- [ ] 1.1 Docker Compose skeleton + Postgres
- [ ] 1.2 orders-api (Python/FastAPI)
- [ ] 1.3 inventory-svc (Go)
- [ ] 1.4 Structured JSON logs + Prometheus metrics
- [ ] 1.5 load-gen (fake traffic)

## Later phases
1 demo services · 2 chaos script · 3 agent v1 · 4 evals · 5 dashboard · 6 AWS · 7 ship/resume
