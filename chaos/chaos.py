"""chaos.py: breaks the demo store on purpose, in known ways.

Because we choose the failure, we know the correct root cause. The evals (Phase 4)
grade the agent's answer against it. The agent itself never sees this script.

    python chaos/chaos.py status     what state is each container in?
    python chaos/chaos.py crash      kill inventory-svc
    python chaos/chaos.py slow-db    lock the products table, so queries on it wait
    python chaos/chaos.py bad-config deploy a wrong setting to orders-api
    python chaos/chaos.py reset      undo any failure and restore the starting data

It runs on the laptop, outside the store, and controls the containers through the
Docker API (the same one the `docker` command uses).
"""

import argparse
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import docker
from docker.errors import DockerException, NotFound
from docker.models.containers import Container

ROOT = Path(__file__).resolve().parent.parent   # the repo root
PROJECT = "incident-response-agent"   # Compose labels every container with its project name
STORE = ["postgres", "inventory-svc", "orders-api"]
HEALTHY_TIMEOUT_S = 60

# Same starting point every time, so two runs of a scenario can be compared.
RESET_SQL = "TRUNCATE orders RESTART IDENTITY; UPDATE products SET stock = 100000"

# The "forgotten transaction": take the lock, then sit there without ever committing.
LOCK_SQL = "BEGIN; LOCK TABLE {table}; SELECT pg_sleep(3600)"
LOCK_CHECK_SQL = ("SELECT count(*) FROM pg_locks WHERE relation = '{table}'::regclass "
                  "AND mode = 'AccessExclusiveLock' AND granted")
UNLOCK_SQL = ("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
              "WHERE query LIKE '%pg_sleep%' AND pid <> pg_backend_pid()")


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


def run_sql(client: docker.DockerClient, sql: str, background: bool = False) -> str:
    """Run SQL with psql inside the postgres container, and return what it printed."""
    # The variables are set inside that container, so no password is needed here.
    command = f'psql -v ON_ERROR_STOP=1 -tA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "{sql}"'
    code, output = find(client, "postgres").exec_run(["sh", "-c", command], detach=background)
    if background:
        return ""               # still running, so there is no result yet
    if code != 0:
        sys.exit(f"SQL failed: {output.decode().strip()}")
    return output.decode().strip()


def run_command(*command: str) -> None:
    """Run another program from the repo root, and stop if it fails."""
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"{' '.join(command)} failed: {result.stderr.strip()}")


# ---------------------------------------------------------------- scenarios
# Each one breaks the store and returns. It must be undone by reset().
# The second argument lets the evals vary the failure; the commands above use the default.

def crash(client: docker.DockerClient, service: str = "inventory-svc") -> None:
    """Kill a service. Docker treats a kill as deliberate, so it stays down."""
    find(client, service).kill()           # SIGKILL: no chance to log or clean up
    say(f"{service} killed")


def slow_db(client: docker.DockerClient, table: str = "products") -> None:
    """Lock a table from a session that never finishes. Postgres itself stays healthy."""
    run_sql(client, LOCK_SQL.format(table=table), background=True)
    time.sleep(1)                          # give the background session time to take the lock
    if run_sql(client, LOCK_CHECK_SQL.format(table=table)) != "1":
        sys.exit(f"The {table} table was not locked")
    say(f"{table} table locked")


def bad_config(client: docker.DockerClient, change: str = "INVENTORY_URL=http://inventory-svc:8081") -> None:
    """Deploy a wrong setting. The default is a typo: inventory-svc listens on port 8080, not 8081."""
    run_command(sys.executable, "demo-store/deploy.py", "orders-api", change)
    say(f"orders-api deployed with a wrong setting: {change}")


SCENARIOS = {
    "crash": crash,
    "slow-db": slow_db,
    "bad-config": bad_config,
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

    # Undo bad-config: back to the settings in compose.yml. Does nothing if they didn't change.
    run_command("docker", "compose", "up", "-d", "--no-deps", "orders-api")
    (ROOT / "demo-store" / "deploys.jsonl").unlink(missing_ok=True)

    # Undo crash.
    for service in STORE:
        find(client, service).start()        # does nothing if it is already running
    say("waiting for the store to be healthy")
    wait_healthy(client, STORE)

    run_sql(client, UNLOCK_SQL)              # undo slow-db; must come before touching products
    run_sql(client, RESET_SQL)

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
