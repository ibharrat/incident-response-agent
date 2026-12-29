"""Makes one small Claude call, to prove the key, the billing and the model name all work.

    python agent/check_api.py
"""

import sys

import anthropic

from config import MODEL, make_client


def main() -> None:
    client = make_client()
    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=1024,   # a hard cap on the reply; the model's thinking counts towards it
            messages=[{"role": "user", "content": "In one sentence: what does an on-call engineer do?"}],
        )
    except anthropic.AuthenticationError:
        sys.exit("The API rejected the key. Check ANTHROPIC_API_KEY in .env.")
    except anthropic.NotFoundError:
        sys.exit(f"Unknown model: {MODEL}. Check ANTHROPIC_MODEL in .env.")
    except anthropic.APIStatusError as e:   # includes "credit balance is too low"
        sys.exit(f"API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        sys.exit("Could not reach the API. Check the internet connection.")

    # The reply is a list of blocks, not a string: thinking, text and (from 3.4) tool calls.
    for block in response.content:
        print(f"[{block.type}]", block.text if block.type == "text" else "")

    print("model:      ", response.model)
    print("stop_reason:", response.stop_reason)   # why it stopped; the agent loop will depend on this
    print("tokens:     ", response.usage.input_tokens, "in,", response.usage.output_tokens, "out")


if __name__ == "__main__":
    main()
