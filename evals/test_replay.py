"""Checks that replayed tools give back exactly what was recorded. Never calls Claude.

    python evals/test_replay.py
"""

import json

from incidents import INCIDENTS
from replay import RECORDINGS, find_answer, tools, use_recording   # replay.py makes agent/ importable

# All of them, held-out ones too: a failure never prints a recording's evidence.
for id in (i.id for i in INCIDENTS):
    recording = json.loads((RECORDINGS / f"{id}.json").read_text(encoding="utf-8"))
    use_recording(recording)

    for call in recording["tools"]:
        same = tools.run_tool(call["name"], call["arguments"]) == call["result"]
        assert same, f"{id}: wrong answer for {call['name']} {call['arguments']}"

    # Leaving out an optional argument means its default, as in a live run.
    assert (tools.run_tool("get_logs", {"service": "orders-api"})
            == tools.run_tool("get_logs", {"service": "orders-api", "errors_only": False})), id

    # Claude's own mistakes still come back to it as text.
    assert tools.run_tool("get_logs", {"service": "redis"}).startswith("error: invalid arguments")
    assert tools.run_tool("restart", {}).startswith("error: unknown tool")

    # A call missing from the recording must stop the run, not pass for evidence.
    try:
        find_answer(recording, "get_logs", {"service": "redis", "errors_only": False})
    except LookupError:
        pass
    else:
        raise AssertionError("a missing call must raise LookupError")

print("replay checks passed")
 