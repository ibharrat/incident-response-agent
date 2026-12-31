"""The agent: investigates an incident with read-only tools, then returns a Report.

    python agent/agent.py "Customers say their orders are failing."

The loop:
    1. send Claude the whole conversation so far
    2. remember what Claude said
    3. if Claude did not ask for a tool, it is finished: return the report
    4. otherwise run every tool it asked for, remember the results, and go back to 1
"""

import sys

from config import MODEL, make_client
from report import Report
from tools import TOOLS, run_tool

MAX_STEPS = 15   # a limit, so a confused agent cannot loop (and spend money) forever

SYSTEM_PROMPT = """\
You are an on-call engineer for a small online store. Investigate the incident with your tools, \
then report the root cause.

The store: customers send orders to orders-api, which reserves stock through inventory-svc. \
Both store their data in postgres.

Base every conclusion on evidence from the tools. Your tools only read: you cannot change \
anything, so propose a fix for a human to make."""


def investigate(incident: str) -> Report | None:
    """Run the loop. Returns the report, or None if there isn't one."""
    client = make_client()

    # TODO 1: start the conversation. `messages` is a list holding one message:
    #         role "user", content = the incident text.
    messages = [{"role": "user", "content": incident}]

    for step in range(1, MAX_STEPS + 1):
        response = client.messages.parse(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            output_format=Report,
            messages=messages,
        )
        print(f"step {step}: {response.stop_reason}")

        # TODO 2: remember what Claude said. Append a message with role "assistant"
        #         and content = response.content (all the blocks, unchanged).
        messages.append({"role": "assistant", "content": response.content})

        # TODO 3: if stop_reason is not "tool_use", Claude is not asking for a tool.
        #         Return response.parsed_output.

        if response.stop_reason != "tool_use":
            return response.parsed_output

        results = []
        for block in response.content:
            if block.type == "tool_use":
                print(f"   {block.name} {block.input}")
                # TODO 4: run the tool with run_tool(name, arguments), then append a
                #         dictionary to `results` with three keys:
                #             "type":        "tool_result"
                #             "tool_use_id": the block's id, so Claude knows which request this answers
                #             "content":     the text the tool returned
                tool_return: str = run_tool(block.name, block.input)
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": tool_return})

        # TODO 5: remember the results. Append ONE message with role "user"
        #         and content = results.
        messages.append({"role": "user", "content": results})

    print(f"stopped: no report after {MAX_STEPS} steps")
    return None


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('usage: python agent/agent.py "what is going wrong"')
    report = investigate(sys.argv[1])
    print(report.model_dump_json(indent=2) if report else "no report")
