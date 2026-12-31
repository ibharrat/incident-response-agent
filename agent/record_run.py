"""Run the agent once, unchanged, and save everything that happened to a JSON file.

    python agent/record_run.py docs/runs/NAME.json "Customers say their orders are failing."

The file holds what the tools returned, what Claude replied and the tokens used, so any claim
about a run can be checked later. It never overwrites an earlier run, and a run that fails is saved too.
"""

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import agent

HERE = Path(__file__).resolve().parent


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit('usage: python agent/record_run.py OUTPUT.json "what is going wrong"')
    output, incident = Path(sys.argv[1]), sys.argv[2]
    if output.exists():
        sys.exit(f"{output} already exists: pick another name, so no run is overwritten")

    record = {
        "started": now(), "model_requested": agent.MODEL, "incident": incident,
        # Fingerprints of the code, to tell exactly which version of the agent ran.
        "sha256": {f: hashlib.sha256((HERE / f).read_bytes()).hexdigest()
                   for f in ("agent.py", "tools.py", "report.py")},
        "events": [], "report": None, "error": None,
    }

    # Put a recording layer around the two things the loop calls. Both still do their normal work.
    real_run_tool, real_make_client = agent.run_tool, agent.make_client

    def recording_run_tool(name: str, arguments: dict) -> str:
        result = real_run_tool(name, arguments)
        record["events"].append({"time": now(), "type": "tool", "name": name,
                                 "arguments": arguments, "result": result})
        return result

    def recording_make_client():
        client = real_make_client()
        real_parse = client.messages.parse

        def parse(**kwargs):
            response = real_parse(**kwargs)
            record["events"].append({"time": now(), "type": "reply", "model": response.model,
                                     "stop_reason": response.stop_reason,
                                     "usage": response.usage.model_dump(mode="json"),
                                     "content": [b.model_dump(mode="json") for b in response.content]})
            return response

        client.messages.parse = parse
        return client

    agent.run_tool, agent.make_client = recording_run_tool, recording_make_client
    try:
        report = agent.investigate(incident)
        record["report"] = report.model_dump() if report else None
    except Exception as e:
        record["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        record["finished"] = now()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

    usage = [e["usage"] for e in record["events"] if e["type"] == "reply"]
    print(json.dumps(record["report"], indent=2, ensure_ascii=False))
    print(f"{len(usage)} steps, {sum(u['input_tokens'] for u in usage)} input + "
          f"{sum(u['output_tokens'] for u in usage)} output tokens. Saved to {output}")


if __name__ == "__main__":
    main()
