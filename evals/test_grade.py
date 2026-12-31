"""Checks the grader itself, with made-up reports. These are not agent results.

    python evals/test_grade.py
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import get_args

ROOT = Path(__file__).resolve().parent.parent
sys.path += [str(ROOT / "agent"), str(ROOT / "chaos")]

from chaos import SCENARIOS
from grade import ANSWERS, grade, problem_with
from report import Report


def check(service: str, category: str, scenario: str) -> tuple:
    return tuple(grade({"faulty_service": service, "category": category}, scenario).values())


# A typo in ANSWERS would mark every run wrong, so compare it with the real names.
assert set(ANSWERS) == set(SCENARIOS)
for answer in ANSWERS.values():
    for field, value in answer.items():
        assert value in get_args(Report.model_fields[field].annotation), value

# Every possible answer to every scenario: only the right pair is correct.
for scenario, answer in ANSWERS.items():
    for s in get_args(Report.model_fields["faulty_service"].annotation):
        for c in get_args(Report.model_fields["category"].annotation):
            right = (s, c) == (answer["faulty_service"], answer["category"])
            assert (check(s, c, scenario)[2] == "correct") == right

# (service right, category right, outcome)
assert check("inventory-svc", "unknown", "crash") == (True, False, "unsure")   # what the crash trial answered
assert check("unknown", "crash", "crash") == (False, True, "unsure")
assert check("unknown", "unknown", "crash") == (False, False, "unsure")
assert check("postgres", "unknown", "crash") == (False, False, "wrong")        # blamed the wrong service
assert check("unknown", "bad_config", "crash") == (False, False, "wrong")
assert check("inventory-svc", "out_of_memory", "crash") == (True, False, "wrong")
assert check("orders-api", "slow_database", "slow-db") == (False, True, "wrong")
assert tuple(grade(None, "crash").values()) == (False, False, "no_report")

# Whose fault is a failed run?
assert problem_with({"error": None}) is None
assert problem_with({"error": "ValidationError: 1 validation error for Report"}) is None
assert problem_with({"error": "APIConnectionError: Connection error."})


# The command itself: totals, and the inputs it must refuse.
def run_grader(folder: str, *runs: tuple) -> subprocess.CompletedProcess:
    arguments = []
    for name, scenario, changes in runs:
        path = Path(folder) / f"{name}.json"
        path.write_text(json.dumps({"model_requested": "m", "sha256": {"agent.py": "1"}, "error": None,
                                    "report": ANSWERS["crash"], **changes}), encoding="utf-8")
        arguments.append(f"{scenario}={path}")
    return subprocess.run([sys.executable, str(ROOT / "evals" / "grade.py"), *arguments],
                          capture_output=True, text=True)


with tempfile.TemporaryDirectory() as folder:
    good, bad = ("a", "crash", {}), ("b", "slow-db", {})
    result = run_grader(folder, good, bad)
    assert result.returncode == 0
    assert result.stdout.splitlines()[-1].split() == ["total", "2", "1", "1", "1", "1", "0", "0"]
    assert "twice" in run_grader(folder, good, good).stderr
    assert "separately" in run_grader(folder, good, ("b", "crash", {"sha256": {"agent.py": "2"}})).stderr
    assert "separately" in run_grader(folder, good, ("b", "crash", {"model_requested": "other"})).stderr
    lost = run_grader(folder, good, ("b", "crash", {"report": None, "error": "APIConnectionError: x"}))
    assert lost.returncode == 1 and "INCOMPLETE" in lost.stderr
    assert lost.stdout.splitlines()[-1].split()[:2] == ["total", "1"]   # not hidden inside the score

print("grader checks passed")
