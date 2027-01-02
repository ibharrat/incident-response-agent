"""Print what the agent wrote in each run, next to what really happened, for a person to read.

    python evals/read_reports.py agent-v1                the practice incidents
    python evals/read_reports.py agent-v1 --held-out     the held-out ones: only once, at the very end

grade.py only compares two labels. Reading the written cause shows whether the agent was right
for the right reason. This changes no score.
"""

import argparse
import json
import sys
from pathlib import Path

from grade import grade, load_recording, problem_with

RUNS = Path(__file__).resolve().parent / "runs"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("version", help="such as agent-v1")
    parser.add_argument("--held-out", action="store_true", help="show the held-out incidents instead")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")   # Claude may write characters that Windows cannot print by default

    paths = sorted((RUNS / args.version).glob("*.json"))
    if not paths:
        sys.exit(f"no runs found in {RUNS / args.version}")

    for path in paths:
        run = json.loads(path.read_text(encoding="utf-8"))
        recording = load_recording(run, str(path))
        if recording["held_out"] != args.held_out or problem_with(run):
            continue
        report, answer, truth = run["report"], recording["answer"], recording["truth"]
        print(f"=== {path.stem}: {grade(report, answer)['outcome']}")
        print(f"what we did:  {truth['scenario']} {truth['target']}, harmless deploy: {truth['harmless_deploy']}")
        print(f"answer:       {answer['faulty_service']} / {answer['category']}")
        if report:
            print(f"agent said:   {report['faulty_service']} / {report['category']}")
            print(f"root cause:   {report['root_cause']}")
            print(f"proposed fix: {report['proposed_fix']}")
        print()


if __name__ == "__main__":
    main()
