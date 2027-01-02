# Agent experiments

Can an AI agent find the root cause of a failure in a small online store? Each version of the agent
investigates the same recorded incidents, with one change at a time, so a difference in score can be
traced to that change.

## Results

Each cell is correct runs out of all runs: 9 practice and 6 held-out incidents, 3 runs of each.

| Version | What changed | Practice (of 27) | Held out (of 18) | Average cost | Conclusion |
|---|---|---|---|---|---|
| agent-v1 | Baseline | 24 (89%) | 15 (83%) | $0.0032 | Every miss is a crash it found but labelled `unknown` |

## How it is tested

- **Failures:** a crashed service, a locked database table, and a wrong setting in a deploy.
- **Grading:** we cause each failure ourselves, so the correct answer is known and saved in each recording. The agent never sees it.
  Rules fixed on 2026-12-30, after looking at a few trial runs but before scoring any (`evals/grade.py`):
  - Two pass/fail checks per incident: is the faulty service right, and is the category right?
  - A run is "correct" only if both are right. No partial credit.
  - Every graded run gets one outcome: correct, wrong (it named a wrong service or category), unsure (it said
    `unknown`, and nothing it did name was wrong) or no report. Only correct counts towards the score.
  - Hitting the step limit, or an answer that does not fit the report format, counts as no report.
  - A run stopped by something outside the agent (such as a lost connection) is not graded: it is kept, listed
    and repeated. A score is only published once every run is graded.
  - Runs of different agent versions or models are never added together.
  - A person also reads each written root cause (`evals/read_reports.py`), and notes right labels given for a
    wrong reason. The practice ones are read after every version, the held-out ones only once, at the very end.
- **Runs:** 3 per incident, so 45 per version, because Claude can answer the same incident differently each time.
  Three runs of one incident are not three different incidents: the test still covers only 15.

  | Failure | Correct service | Correct category |
  |---|---|---|
  | Crash | the service that was killed | `crash` |
  | Slow database | postgres | `slow_database` |
  | Bad config | orders-api | `bad_config` |

- **Replay:** the agent runs unchanged and calls Claude for real, but its tools return the saved answers
  (`evals/replay.py`). Every version therefore sees the same evidence. Claude can still answer differently each time.
- **Cost:** tokens used times Anthropic's list price, averaged over the graded runs (`PRICES` in `evals/grade.py`).
- **Model:** Claude Haiku 5.5 for every version. Only our code changes.
- **Incidents:** 15, listed in `evals/incidents.py`. They vary in what broke, how long ago, and whether a
  harmless deploy happened around the same time. `evals/record_incident.py` causes each one for real.
- **Fairness:** 6 incidents are held out: not looked at while improving the agent, and scored on their own row.
  What to change next is decided from the practice incidents only.
- **Honesty:** only measured numbers, including the results that got worse.

---

## agent-v1: baseline

**Status:** run on 2027-01-01 (evening, local time), code at commit `b040579`. All 45 runs finished and were graded.

| | Correct | Wrong | Unsure | No report |
|---|---|---|---|---|
| Crash (of 15) | 9 | 0 | 6 | 0 |
| Slow database (of 15) | 15 | 0 | 0 | 0 |
| Bad config (of 15) | 15 | 0 | 0 | 0 |
| Practice (of 27) | 24 | 0 | 3 | 0 |
| Held out (of 18) | 15 | 0 | 3 | 0 |
| **Total (of 45)** | **39 (87%)** | 0 | 6 | 0 |

**Average cost:** $0.0032 per run, $0.1434 for all 45 (saved token counts times list price, not read from a bill)

**What went wrong:** it named the right service in all 45 runs. All 6 misses are crashes where it answered `unknown` for
the kind of failure: crash-1 once, crash-2 twice, crash-4 (held out) all three times. In the three practice misses it wrote
that the service was killed (exit code 137), and that it could not tell what sent the kill. Likely reason: `report.py`
never says what counts as a crash, and tells it to use `unknown` if the evidence does not settle it.

**Right label, wrong reason (practice only, read by Claude; Ian still to read them):** none. But in 4 of the 9 slow-database
runs it got the lock itself wrong: it said the blocking session held a row lock. We locked the whole table, and the row
lock is what the waiting queries asked for.

**Checked:** separate code, not using `grade.py`, gave the same totals and cost. All 130 replies came from
claude-haiku-5-5, every tool answer matched its recording, and all runs used the same agent code.

**Conclusion:** the baseline is already strong, and its misses share one pattern, which is the thing to fix in agent-v2.
Slow database and bad config are at 15 of 15, so these incidents cannot show an improvement there.

**Limits:** one small store, 3 kinds of failure, 15 incidents, one model. The first run (crash-1-run1) was also the test
run; it was kept because nothing changed after it.

**Reproduce:**

```
.venv/Scripts/python evals/replay.py agent-v1 all --runs 3
.venv/Scripts/python evals/grade.py evals/runs/agent-v1/*.json
.venv/Scripts/python evals/read_reports.py agent-v1
```

<!-- Copy this for each version. Newest last.

## agent-v2: short name of the change

**Why:** the mistake in the previous version that this should fix
**Change:** the one thing that is different (link to the commit)

| | agent-v1 | agent-v2 |
|---|---|---|
| Crash | | |
| Slow database | | |
| Bad config | | |
| Practice | | |
| Held out | | |
| **Total correct** | | |
| Average cost | | |

**Conclusion:** did it work, and what I learned
**Limits:** model, number of incidents and runs, and what this doesn't prove
**Reproduce:** the script and command that produced these numbers
-->
