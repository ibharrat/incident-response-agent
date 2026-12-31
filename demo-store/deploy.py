"""deploy.py: changes one setting of a running service, and writes down what changed.

    python demo-store/deploy.py orders-api INVENTORY_URL=http://inventory-svc:8080

It does not judge the new value: like a real deploy tool, it will happily ship a mistake.
The agent reads the history file to answer "what changed recently?".
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # the repo root, where docker-compose.yml is
HISTORY = ROOT / "demo-store" / "deploys.jsonl"        # one JSON object per line, newest last

# What may be changed. Each needs a ${NAME:-default} in compose.yml. No secrets here:
# values are written to the history file as plain text.
ALLOWED = {"orders-api": ["INVENTORY_URL", "INVENTORY_TIMEOUT_S"]}


def compose(*args: str, **settings: str) -> str:
    """Run `docker compose <args>`, with extra environment variables, and return its output."""
    result = subprocess.run(["docker", "compose", *args], cwd=ROOT, env={**os.environ, **settings},
                            capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"docker compose {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Change one setting of a service.")
    parser.add_argument("service", choices=ALLOWED)
    parser.add_argument("change", metavar="NAME=value")
    args = parser.parse_args()

    name, _, new = args.change.partition("=")          # "A=b" -> "A", "=", "b"
    if name not in ALLOWED[args.service] or not new:
        parser.error(f"expected NAME=value, where NAME is one of {ALLOWED[args.service]}")

    # Pass every setting again, not only the new one: Compose would put the others back to their defaults.
    settings = {s: compose("exec", "-T", args.service, "printenv", s) for s in ALLOWED[args.service]}
    old, settings[name] = settings[name], new

    # A container's settings are fixed when it is created, so Compose replaces the container.
    compose("up", "-d", "--no-deps", args.service, **settings)

    record = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "service": args.service, "setting": name, "old": old, "new": new}
    with HISTORY.open("a", encoding="utf-8") as f:      # "a" = append, never overwrite
        f.write(json.dumps(record) + "\n")
    print(f"deployed {args.service}: {name} {old} -> {new}")


if __name__ == "__main__":
    main()
