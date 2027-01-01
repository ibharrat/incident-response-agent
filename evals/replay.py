"""Give recorded incidents to the agent, and save each run for grade.py.

    python evals/replay.py agent-v1 crash-1              one or more ids from incidents.py
    python evals/replay.py agent-v1 all --runs 3         every incident, 3 times each

The agent runs unchanged and calls Claude for real (this costs money). Only its tools differ:
they return what was saved when the incident was recorded, so the store does not need to be running.

Runs are saved in evals/runs/VERSION/. Runs that are already there are skipped, so the same
command continues after an interruption.
"""

import argparse
import contextlib
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "agent"))

import tools
from grade import RECORDINGS, problem_with
from incidents import INCIDENTS
from record_run import record_run

RUNS = ROOT / "evals" / "runs"
# The same words every time, so they cannot hint at which failure it is.
INCIDENT_TEXT = "Customers say their orders are failing."


def find_answer(recording: dict, name: str, arguments: dict) -> str:
    """What this tool returned, when called with these arguments, while the incident was recorded.

    recording["tools"] is a list of dictionaries, one per saved call:
        {"name": "get_metrics", "arguments": {"service": "orders-api"}, "result": "orders-api: ..."}
    """
    for call in recording["tools"]:
        if call["name"] == name and call["arguments"] == arguments:
            return call["result"]
    # Stop the run: a gap in our recording must not look like evidence to the agent.
    raise LookupError(f"{recording['id']} has no saved answer for {name} {arguments}")


def use_recording(recording: dict) -> None:
    """Make every tool answer from the recording instead of the live store.

    Only the function behind each tool is swapped. run_tool still checks Claude's arguments and
    fills in defaults, so a bad call gets the same error message as in a live run.
    """
    def replayed(name: str):
        return lambda **arguments: find_answer(recording, name, arguments)

    for name, (_, input_class) in list(tools.FUNCTIONS.items()):
        tools.FUNCTIONS[name] = (replayed(name), input_class)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("version", help="the agent version being tested, such as agent-v1")
    parser.add_argument("ids", nargs="+", help="incident ids, or: all")
    parser.add_argument("--runs", type=int, default=1, help="how many runs to have of each incident")
    args = parser.parse_args()

    known = [i.id for i in INCIDENTS]
    ids = known if args.ids == ["all"] else args.ids
    if set(ids) - set(known):
        sys.exit(f"unknown incident. ids: {', '.join(known)}")

    folder = RUNS / args.version
    for id in ids:
        recording = json.loads((RECORDINGS / f"{id}.json").read_text(encoding="utf-8"))
        use_recording(recording)
        for n in range(1, args.runs + 1):
            output = folder / f"{id}-run{n}.json"
            if output.exists():
                print(f"{output.name}: already done")
                continue
            try:
                # The agent's own printing is hidden, so held-out incidents stay unseen.
                with contextlib.redirect_stdout(io.StringIO()):
                    record_run(output, INCIDENT_TEXT, recording=id)
            except BaseException:   # also Ctrl+C: that run must be repeated, not graded
                run = json.loads(output.read_text(encoding="utf-8"))
                if problem := problem_with(run):
                    # Not the agent's fault: keep the file, but out of the way, so this run is repeated.
                    failed = folder / "failed" / f"{output.stem}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.json"
                    failed.parent.mkdir(exist_ok=True)
                    output.rename(failed)
                    sys.exit(f"{output.name}: stopped, {problem}\nKept as {failed}. "
                             "Fix the cause, then run the same command again.")
            print(f"{output.name}: saved")


if __name__ == "__main__":
    main()
