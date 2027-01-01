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

import chaos
from grade import RECORDINGS, SCENARIOS, cost, grade, problem_with
from incidents import CATEGORY, INCIDENTS
from report import Report

# The correct answer for each of the 15 planned incidents.
ANSWERS = {i.id: {"faulty_service": i.answer_service, "category": CATEGORY[i.scenario]} for i in INCIDENTS}


def check(service: str, category: str, incident: str) -> tuple:
    return tuple(grade({"faulty_service": service, "category": category}, ANSWERS[incident]).values())


# Every recording must hold the planned answer. This never prints a recording's evidence.
assert set(SCENARIOS) == set(chaos.SCENARIOS)
for incident in INCIDENTS:
    file = RECORDINGS / f"{incident.id}.json"
    if file.exists():
        saved = json.loads(file.read_text(encoding="utf-8"))
        assert (saved["id"], saved["answer"]) == (incident.id, ANSWERS[incident.id]), incident.id
        assert saved["truth"]["scenario"] == incident.scenario, incident.id

# A typo in an answer would mark every run wrong, so compare it with the real names.
for answer in ANSWERS.values():
    for field, value in answer.items():
        assert value in get_args(Report.model_fields[field].annotation), value

# Every possible answer to every incident: only the right pair is correct.
for incident, answer in ANSWERS.items():
    for s in get_args(Report.model_fields["faulty_service"].annotation):
        for c in get_args(Report.model_fields["category"].annotation):
            right = (s, c) == (answer["faulty_service"], answer["category"])
            assert (check(s, c, incident)[2] == "correct") == right

# (service right, category right, outcome)
assert check("inventory-svc", "unknown", "crash-1") == (True, False, "unsure")   # what the crash trial answered
assert check("unknown", "crash", "crash-1") == (False, True, "unsure")
assert check("unknown", "unknown", "crash-1") == (False, False, "unsure")
assert check("postgres", "unknown", "crash-1") == (False, False, "wrong")      # blamed the wrong service
assert check("unknown", "bad_config", "crash-1") == (False, False, "wrong")
assert check("inventory-svc", "out_of_memory", "crash-1") == (True, False, "wrong")
assert check("orders-api", "slow_database", "slow-db-1") == (False, True, "wrong")
# A crash is not always inventory-svc: the same report is right for one crash and wrong for another.
assert check("postgres", "crash", "crash-3") == (True, True, "correct")
assert check("inventory-svc", "crash", "crash-3") == (False, True, "wrong")
assert tuple(grade(None, ANSWERS["crash-1"]).values()) == (False, False, "no_report")

# Whose fault is a failed run?
assert problem_with({"error": None}) is None
assert problem_with({"error": "ValidationError: 1 validation error for Report"}) is None
assert problem_with({"error": "APIConnectionError: Connection error."})
assert problem_with({"error": "KeyboardInterrupt: "})   # Ctrl+C


def run_costing(*usage: tuple, model: str = "claude-haiku-5-5", error: str | None = None, **extra) -> float | None:
    return cost({"model_requested": model, "error": error, "events": [{"type": "tool"}] + [
        {"type": "reply", "usage": {"input_tokens": i, "output_tokens": o, **extra}} for i, o in usage]})


assert abs(run_costing((20_000, 1_000), (30_000, 1_000)) - 0.006) < 1e-9   # 0.005 input + 0.001 output
assert abs(run_costing((100_001, 0)) - 0.0500005) < 1e-9                   # long prompts cost more
assert run_costing((1, 1), model="other") is None
assert run_costing((1, 1), error="ValidationError: x") is None
assert run_costing((1, 1), cache_read_input_tokens=5) is None


# The command itself: totals, and the inputs it must refuse.
def row(result: subprocess.CompletedProcess, name: str) -> list[str]:
    """The numbers in one row of the totals table."""
    table = result.stdout.split("no_report\n")[-1]   # below its header
    return next(line for line in table.splitlines() if line.startswith(f"{name:12} "))[12:].split()


def run_grader(folder: str, *runs: tuple, pattern: str | None = None) -> subprocess.CompletedProcess:
    arguments = [str(Path(folder) / pattern)] if pattern else []
    for name, recording, changes in runs:
        path = Path(folder) / f"{name}.json"
        path.write_text(json.dumps({"model_requested": "m", "sha256": {"agent.py": "1"}, "error": None, "events": [],
                                    "report": ANSWERS["crash-1"], "recording": recording, **changes}),
                        encoding="utf-8")
        arguments.append(str(path))
    return subprocess.run([sys.executable, str(ROOT / "evals" / "grade.py"), *arguments],
                          capture_output=True, text=True)


with tempfile.TemporaryDirectory() as folder:
    good, bad = ("a", "crash-1", {}), ("b", "crash-3", {})   # both say inventory-svc crashed
    result = run_grader(folder, good, bad)
    assert result.returncode == 0
    assert row(result, "total") == ["2", "1", "2", "1", "1", "0", "0"]
    assert row(result, "practice") == row(result, "total") and row(result, "held out")[0] == "0"
    assert "NOT A FULL SET" in result.stdout   # 2 of the 15 incidents
    assert "no run files" in run_grader(folder, pattern="nothing-*.json").stderr
    everything = [(f"full-{i.id}", i.id, {}) for i in INCIDENTS]
    run_grader(folder, *everything)
    full = run_grader(folder, pattern="full-*.json")   # the program expands the * itself
    assert row(full, "total")[0] == "15" and row(full, "held out")[0] == "6" and row(full, "practice")[0] == "9"
    assert "NOT A FULL SET" not in full.stdout
    assert "twice" in run_grader(folder, good, good).stderr
    assert "separately" in run_grader(folder, good, ("b", "crash-1", {"sha256": {"agent.py": "2"}})).stderr
    assert "separately" in run_grader(folder, good, ("b", "crash-1", {"model_requested": "other"})).stderr
    assert "does not name" in run_grader(folder, ("b", None, {})).stderr
    assert "does not exist" in run_grader(folder, ("b", "crash-99", {})).stderr
    lost = run_grader(folder, good, ("b", "crash-1", {"report": None, "error": "APIConnectionError: x"}))
    assert lost.returncode == 1 and "INCOMPLETE" in lost.stderr
    assert row(lost, "total")[0] == "1"   # not hidden inside the score

print("grader checks passed")
