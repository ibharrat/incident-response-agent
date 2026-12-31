"""Grade saved agent runs against the known cause of each failure.

    python evals/grade.py crash=docs/runs/A.json bad-config=docs/runs/B.json

We caused each failure with chaos.py, so the correct answer is known. The rules are in
docs/experiments.md. The agent never sees this file.
"""

import json
import sys
from pathlib import Path

# scenario in chaos.py -> the two fields of the report that must match
ANSWERS = {
    "crash":      {"faulty_service": "inventory-svc", "category": "crash"},
    "slow-db":    {"faulty_service": "postgres",      "category": "slow_database"},
    "bad-config": {"faulty_service": "orders-api",    "category": "bad_config"},
}
OUTCOMES = ["correct", "wrong", "unsure", "no_report"]   # every run gets exactly one


def grade(report: dict | None, scenario: str) -> dict:
    """Compare one report with the known answer. `report` is None if the agent gave none."""
    if report is None:
        return {"service": False, "category": False, "outcome": "no_report"}

    answer = ANSWERS[scenario]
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


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("usage: python evals/grade.py SCENARIO=RUN.json ...")

    runs = []
    for argument in sys.argv[1:]:
        scenario, _, path = argument.partition("=")
        if scenario not in ANSWERS or not path:
            sys.exit(f"expected SCENARIO=RUN.json with a scenario from {list(ANSWERS)}, got {argument}")
        runs.append((scenario, path, json.loads(Path(path).read_text(encoding="utf-8"))))

    # Refuse input that would give a misleading total.
    if len({Path(path).resolve() for _, path, _ in runs}) < len(runs):
        sys.exit("the same file was given twice, so it would be counted twice")
    if len({json.dumps([run["model_requested"], run["sha256"]], sort_keys=True) for *_, run in runs}) > 1:
        sys.exit("these runs used different agent code or models: grade each version separately")

    grades = []
    for scenario, path, run in runs:
        if problem := problem_with(run):
            print(f"{scenario:11} NOT GRADED, repeat this run: {problem}  ({path})")
            continue
        result = grade(run["report"], scenario)
        grades.append((scenario, result))
        print(f"{scenario:11} {result['outcome']:10} service={'yes' if result['service'] else 'no':4}"
              f"category={'yes' if result['category'] else 'no':4}({path})")

    print(f"\n{'':11} runs  service  category  " + "  ".join(OUTCOMES))
    for name in [*ANSWERS, "total"]:
        group = [g for s, g in grades if name in (s, "total")]
        counts = [sum(g["outcome"] == o for g in group) for o in OUTCOMES]
        print(f"{name:11} {len(group):4}  {sum(g['service'] for g in group):7}  "
              f"{sum(g['category'] for g in group):8}  "
              + "  ".join(f"{c:{len(o)}}" for c, o in zip(counts, OUTCOMES)))
    if len(grades) < len(runs):
        sys.exit(f"\nINCOMPLETE: {len(runs) - len(grades)} of {len(runs)} runs were not graded")


if __name__ == "__main__":
    main()
