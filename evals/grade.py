"""Grade saved agent runs against the known cause of each failure.

    python evals/grade.py RUN.json RUN.json ...

Each run names the recorded incident it was given ("recording": "crash-3"). The correct answer
was saved in that recording when we caused the failure. The rules are in docs/experiments.md.
The agent never sees this file or the answer.
"""

import json
import sys
from pathlib import Path

RECORDINGS = Path(__file__).resolve().parent / "incidents"
SCENARIOS = ["crash", "slow-db", "bad-config"]
OUTCOMES = ["correct", "wrong", "unsure", "no_report"]   # every run gets exactly one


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

    runs = []
    for path in sys.argv[1:]:
        run = json.loads(Path(path).read_text(encoding="utf-8"))
        runs.append((load_recording(run, path), path, run))

    # Refuse input that would give a misleading total.
    if len({Path(path).resolve() for _, path, _ in runs}) < len(runs):
        sys.exit("the same file was given twice, so it would be counted twice")
    if len({json.dumps([run["model_requested"], run["sha256"]], sort_keys=True) for *_, run in runs}) > 1:
        sys.exit("these runs used different agent code or models: grade each version separately")

    grades = []
    for recording, path, run in runs:
        if problem := problem_with(run):
            print(f"{recording['id']:12} NOT GRADED, repeat this run: {problem}  ({path})")
            continue
        result = grade(run["report"], recording["answer"])
        grades.append((recording["truth"]["scenario"], result))
        print(f"{recording['id']:12} {result['outcome']:10} service={'yes' if result['service'] else 'no':4}"
              f"category={'yes' if result['category'] else 'no':4}({path})")

    print(f"\n{'':12} runs  service  category  " + "  ".join(OUTCOMES))
    for name in [*SCENARIOS, "total"]:
        group = [g for s, g in grades if name in (s, "total")]
        counts = [sum(g["outcome"] == o for g in group) for o in OUTCOMES]
        print(f"{name:12} {len(group):4}  {sum(g['service'] for g in group):7}  "
              f"{sum(g['category'] for g in group):8}  "
              + "  ".join(f"{c:{len(o)}}" for c, o in zip(counts, OUTCOMES)))
    if len(grades) < len(runs):
        sys.exit(f"\nINCOMPLETE: {len(runs) - len(grades)} of {len(runs)} runs were not graded")


if __name__ == "__main__":
    main()
