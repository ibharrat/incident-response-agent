"""Grade saved agent runs against the known cause of each failure.

    python evals/grade.py RUN.json RUN.json ...
    python evals/grade.py evals/runs/agent-v1/*.json

Each run names the recorded incident it was given ("recording": "crash-3"). The correct answer
was saved in that recording when we caused the failure. The rules are in docs/experiments.md.
The agent never sees this file or the answer.
"""

import glob
import json
import sys
from collections import Counter
from pathlib import Path

from incidents import INCIDENTS

RECORDINGS = Path(__file__).resolve().parent / "incidents"
SCENARIOS = ["crash", "slow-db", "bad-config"]
OUTCOMES = ["correct", "wrong", "unsure", "no_report"]   # every run gets exactly one

# US dollars per million tokens: (input, output). Anthropic's list prices, checked 2026-12-31.
# A request with a prompt over 100,000 tokens costs more.
PRICES = {"claude-haiku-5-5": {"normal": (0.10, 0.50), "long": (0.50, 2.50)}}
LONG_PROMPT = 100_000


def grade(report: dict | None, answer: dict) -> dict:
    """Compare one report with the correct answer. `report` is None if the agent gave none."""
    if report is None:
        return {"service": False, "category": False, "outcome": "no_report"}

    service = report["faulty_service"] == answer["faulty_service"]
    category = report["category"] == answer["category"]

    if service and category:
        outcome = "correct"   # the headline score
    elif (not service and report["faulty_service"] != "unknown") or (
          not category and report["category"] != "unknown"):
        outcome = "wrong"     # it named something, and that was not it
    else:
        outcome = "unsure"    # it said unknown, and nothing it did name was wrong
    return {"service": service, "category": category, "outcome": outcome}


def problem_with(run: dict) -> str | None:
    """Why this run says nothing about the agent, or None if it can be graded."""
    # A ValidationError means Claude's answer did not fit the report format: the agent's own
    # failure, so it is graded (as no_report). Anything else, such as a lost connection, is not.
    if run["error"] and not run["error"].startswith("ValidationError"):
        return run["error"]
    return None


def cost(run: dict) -> float | None:
    """What this run cost in dollars, or None if the saved file cannot tell us."""
    prices = PRICES.get(run["model_requested"])
    replies = [e["usage"] for e in run["events"] if e["type"] == "reply"]
    # An answer that did not fit the report format was paid for, but its token count was not saved.
    if not prices or not replies or run["error"]:
        return None
    total = 0
    for usage in replies:
        if usage.get("cache_read_input_tokens") or usage.get("cache_creation_input_tokens"):
            return None   # cached tokens have other prices, which we have not needed yet
        input_price, output_price = prices["long" if usage["input_tokens"] > LONG_PROMPT else "normal"]
        total += usage["input_tokens"] * input_price + usage["output_tokens"] * output_price
    return total / 1_000_000


def load_recording(run: dict, path: str) -> dict:
    """The recorded incident this run was given: it holds the correct answer."""
    name = run.get("recording")
    if not name:
        sys.exit(f"{path} does not name a recording (a live trial?), so it has no saved answer to grade against")
    file = RECORDINGS / f"{name}.json"
    if not file.exists():
        sys.exit(f"{path} names the recording {name}, but {file} does not exist")
    return json.loads(file.read_text(encoding="utf-8"))


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("usage: python evals/grade.py RUN.json ...")

    # PowerShell hands *.json over as it is, so expand it here.
    paths = [p for a in sys.argv[1:] for p in (sorted(glob.glob(a)) if "*" in a else [a])]
    if not paths:
        sys.exit("no run files found")

    runs = []
    for path in paths:
        run = json.loads(Path(path).read_text(encoding="utf-8"))
        runs.append((load_recording(run, path), path, run))

    # Refuse input that would give a misleading total.
    if len({Path(path).resolve() for _, path, _ in runs}) < len(runs):
        sys.exit("the same file was given twice, so it would be counted twice")
    if len({json.dumps([run["model_requested"], run["sha256"]], sort_keys=True) for *_, run in runs}) > 1:
        sys.exit("these runs used different agent code or models: grade each version separately")

    grades, costs = [], []
    for recording, path, run in runs:
        if problem := problem_with(run):
            print(f"{recording['id']:12} NOT GRADED, repeat this run: {problem}  ({path})")
            continue
        result = grade(run["report"], recording["answer"])
        groups = (recording["truth"]["scenario"], "held out" if recording["held_out"] else "practice", "total")
        grades.append((groups, result))
        costs.append(cost(run))
        print(f"{recording['id']:12} {result['outcome']:10} service={'yes' if result['service'] else 'no':4}"
              f"category={'yes' if result['category'] else 'no':4}({path})")

    print(f"\n{'':12} runs  service  category  " + "  ".join(OUTCOMES))
    for name in [*SCENARIOS, "practice", "held out", "total"]:
        group = [g for groups, g in grades if name in groups]
        counts = [sum(g["outcome"] == o for g in group) for o in OUTCOMES]
        print(f"{name:12} {len(group):4}  {sum(g['service'] for g in group):7}  "
              f"{sum(g['category'] for g in group):8}  "
              + "  ".join(f"{c:{len(o)}}" for c, o in zip(counts, OUTCOMES)))

    known = [c for c in costs if c is not None]
    if known:
        print(f"\naverage cost ${sum(known) / len(known):.4f} per run, ${sum(known):.4f} in total")
    if len(known) < len(costs):
        print(f"cost unknown for {len(costs) - len(known)} of {len(costs)} graded runs, left out of the average")

    # A score over some of the incidents, or with one counted more often, is not comparable.
    counts = Counter(recording["id"] for recording, _, run in runs if not problem_with(run))
    most = max(counts.values(), default=0)
    if short := [f"{i.id} ({counts[i.id]})" for i in INCIDENTS if counts[i.id] < max(most, 1)]:
        print(f"\nNOT A FULL SET, do not publish this score. Graded runs wanted: {max(most, 1)} each. "
              f"Too few: {', '.join(short)}")
    if len(grades) < len(runs):
        sys.exit(f"\nINCOMPLETE: {len(runs) - len(grades)} of {len(runs)} runs were not graded")


if __name__ == "__main__":
    main()
