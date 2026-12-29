"""Settings for the agent, read from the repo's .env file.

The key is read straight from the file and handed to the client. It is never put in an
environment variable, so no other program (Claude Code included) can pick it up by accident.
"""

import sys
from pathlib import Path

import anthropic
from dotenv import dotenv_values

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
DEFAULT_MODEL = "claude-haiku-5-5"

_settings = dotenv_values(ENV_FILE)   # a plain dict; unlike load_dotenv(), it leaves os.environ alone

MODEL = _settings.get("ANTHROPIC_MODEL") or DEFAULT_MODEL


def make_client() -> anthropic.Anthropic:
    key = _settings.get("ANTHROPIC_API_KEY")
    if not key:
        sys.exit(f"ANTHROPIC_API_KEY is missing or empty in {ENV_FILE}")
    return anthropic.Anthropic(api_key=key)
