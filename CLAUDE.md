# incident-response-agent

An AI on-call agent that investigates failures in a small microservice system,
finds the root cause, and proposes a fix for a human to decide on.

## Stack
- Agent: a Python terminal script, Pydantic, Claude API (tool calling + structured outputs)
- Demo services: Python (FastAPI) and one Go service, Postgres
- Dashboard (not built yet): in the terminal, Python (Ian dropped the Next.js web page on 2027-01-01)
- Runs locally with Docker Compose. No cloud deployment (Ian dropped AWS on 2026-12-30)

## How we work
- Ian is learning: he writes the core agent and eval logic; Claude writes boilerplate
  and explains it. Explain the "why" for each step and stop at a checkpoint before moving on.
- Never fix anything automatically: the agent only proposes fixes; a human approves.
- Eval scores in this repo must be real measured numbers, never invented.
- Record every experiment in `docs/experiments.md` (method, numbers, conclusion, limits), and save
  the script that produced it.

## Where we are
Read `PROGRESS.md` at the start of a session; update it when a step is finished.

## Conventions
- Secrets live in `.env` (gitignored). Never commit API keys.
- The agent script loads `ANTHROPIC_API_KEY` from `.env` itself. Never set it as a shell or system
  variable, and never use `ant auth login` here: Claude Code could pick it up and bill the wrong account.
