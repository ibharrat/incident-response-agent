"""chaos.py: breaks the demo store on purpose, in known ways.

Because we choose the failure, we know the correct root cause. The evals (Phase 4)
grade the agent's answer against it. The agent itself never sees this script.

    python chaos/chaos.py status     what state is each container in?
    python chaos/chaos.py crash      break something
    python chaos/chaos.py reset      undo any failure and restore the starting data

It runs on the laptop, outside the store, and controls the containers through the
Docker API (the same one the `docker` command uses).
"""

import argparse
import sys
import time
from datetime import datetime, timezone

import docker
from docker.errors import DockerException, NotFound
from docker.models.containers import Container

PROJECT = "incident-response-agent"   # Compose labels every container with its project name
STORE = ["postgres", "inventory-svc", "orders-api"]
HEALTHY_TIMEOUT_S = 60

# Same starting point every time, so two runs of a scenario can be compared.
RESET_SQL = "TRUNCATE orders RESTART IDENTITY; UPDATE products SET stock = 100000"


def say(msg: str) -> None:
    """Print with a UTC time, to line up with the logs and Prometheus."""
    print(f"{datetime.now(timezone.utc):%H:%M:%S}Z  {msg}", flush=True)


def find(client: docker.DockerClient, service: str) -> Container:
    """Find a service's container by its Compose labels (all=True includes stopped ones)."""
    found = client.containers.list(all=True, filters={"label": [
        f"com.docker.compose.project={PROJECT}",
        f"com.docker.compose.service={service}",
    ]})
    if not found:
        sys.exit(f"No container for {service}. Run first: docker compose up -d --build")
    return found[0]


# ---------------------------------------------------------------- scenarios
# Each one breaks the store and returns. It must be undone by reset().

def crash(client: docker.DockerClient) -> None:
    """Kill inventory-svc. Docker treats a kill as deliberate, so it stays down."""
    find(client, "inventory-svc").kill()   # SIGKILL: no chance to log or clean up
    say("inventory-svc killed")


SCENARIOS = {
    "crash": crash,
}


# ---------------------------------------------------------------- reset and status

def wait_healthy(client: docker.DockerClient, services: list[str]) -> None:
    """Wait until Docker's health checks pass, so a run never starts on a half-started store."""
    deadline = time.monotonic() + HEALTHY_TIMEOUT_S
    waiting = list(services)
    while waiting:
        waiting = [s for s in waiting
                   if find(client, s).attrs["State"].get("Health", {}).get("Status") != "healthy"]
        if waiting and time.monotonic() > deadline:
            sys.exit(f"Not healthy after {HEALTHY_TIMEOUT_S}s: {', '.join(waiting)}")
        if waiting:
            time.sleep(1)


def reset(client: docker.DockerClient) -> None:
    find(client, "load-gen").stop()          # no new orders while we restore the data
    for service in STORE:
        find(client, service).start()        # does nothing if it is already running
    say("waiting for the store to be healthy")
    wait_healthy(client, STORE)

    # The variables are set inside the postgres container, so no password is needed here.
    code, output = find(client, "postgres").exec_run(["sh", "-c",
        f'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "{RESET_SQL}"'])
    if code != 0:
        sys.exit(f"Could not reset the data: {output.decode().strip()}")

    find(client, "load-gen").start()
    say("reset done: store healthy, orders cleared, stock refilled, load-gen running")


def status(client: docker.DockerClient) -> None:
    for service in [*STORE, "load-gen"]:
        state = find(client, service).attrs["State"]
        health = state.get("Health", {}).get("Status", "-")
        print(f"{service:14} {state['Status']:10} health={health:10} "
              f"exit_code={state['ExitCode']}  oom_killed={state['OOMKilled']}")


def main() -> None:
    commands = {**SCENARIOS, "reset": reset, "status": status}
    parser = argparse.ArgumentParser(description="Break the demo store on purpose.")
    parser.add_argument("command", choices=commands)
    args = parser.parse_args()
    try:
        commands[args.command](docker.from_env())
    except NotFound as e:
        sys.exit(f"Container disappeared: {e}")
    except DockerException as e:
        sys.exit(f"Docker error (is Docker Desktop running?): {e}")


if __name__ == "__main__":
    main()
