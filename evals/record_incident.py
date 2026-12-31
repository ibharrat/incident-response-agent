"""Cause an incident for real, and save what every tool returns, so it can be replayed later.

    python evals/record_incident.py crash-1          one or more ids from incidents.py
    python evals/record_incident.py all              every incident not recorded yet

For each incident: start from a clean store, wait until the last 10 minutes look normal, break the
store, wait, save the tools' answers, reset. That takes 12 to 20 minutes, so plug the laptop in and leave the lid open.
It uses the agent's real tools, but never calls Claude.
"""

import ctypes
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import docker

ROOT = Path(__file__).resolve().parent.parent
sys.path += [str(ROOT / "agent"), str(ROOT / "chaos")]

import chaos
from incidents import CATEGORY, HARMLESS_CHANGE, INCIDENTS, Incident
from tools import METRICS_MINUTES, run_tool

FOLDER = ROOT / "evals" / "incidents"
STORE = [*chaos.STORE, "load-gen"]
NORMAL_RESULTS = {"201", "404", "409", "422"}   # orders that worked, and customer mistakes
CLEAN_TIMEOUT_S = 5 * 60    # on top of the 10 minutes every incident waits
HARMLESS_LEAD_S = 180    # a "before" deploy happens this long before the failure
HARMLESS_DELAY_S = 30    # an "after" deploy happens this long after it

# Every call the agent can make, so that a replay always has an answer.
CALLS = [
    ("get_service_status", {}),
    ("get_recent_changes", {}),
    *[("get_metrics", {"service": s}) for s in ("orders-api", "inventory-svc")],
    *[("get_logs", {"service": s, "errors_only": e})
      for s in ("orders-api", "inventory-svc", "postgres") for e in (False, True)],
]


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def keep_awake(on: bool) -> None:
    """Ask Windows not to sleep while this program runs. Changes no settings; the screen may turn off.

    Windows drops the request when the program ends, even if it crashes. Closing the lid still
    sleeps, and on battery Windows may ignore it, so plug the laptop in.
    """
    if sys.platform != "win32":
        return
    continuous, system_required = 0x80000000, 0x00000001
    if not ctypes.windll.kernel32.SetThreadExecutionState(continuous | (system_required if on else 0)):
        chaos.say("warning: could not ask Windows to stay awake")


def start_clean(client: docker.DockerClient) -> None:
    """Healthy store, new containers (so no old logs), and only normal traffic in the metrics."""
    chaos.reset(client)
    # Removed together, so none of them logs errors about another one being gone. Data is in volumes.
    chaos.run_command("docker", "compose", "rm", "--stop", "--force", *STORE)
    chaos.run_command("docker", "compose", "up", "-d", *STORE)
    chaos.wait_healthy(client, chaos.STORE)

    # Always wait the full time: a restart just before the failure would look like a clue.
    chaos.say(f"waiting for {METRICS_MINUTES} normal minutes in the metrics")
    time.sleep(METRICS_MINUTES * 60)
    deadline = time.time() + CLEAN_TIMEOUT_S
    while not all(run_tool("get_metrics", {"service": s}).count(" 0% ") == METRICS_MINUTES
                  for s in ("orders-api", "inventory-svc")):
        if time.time() > deadline:
            raise RuntimeError("the metrics never showed 10 normal minutes")
        time.sleep(5)


def order_results(client: docker.DockerClient) -> dict[str, int]:
    """How the fake customers' orders went in their latest 10-second report."""
    lines = chaos.find(client, "load-gen").logs(tail=1).decode().splitlines()
    return json.loads(lines[-1])["results"]


def harmless_deploy() -> str:
    chaos.run_command(sys.executable, "demo-store/deploy.py", "orders-api", HARMLESS_CHANGE)
    chaos.say(f"harmless deploy: {HARMLESS_CHANGE}")
    return stamp(now())


def record(client: docker.DockerClient, incident: Incident) -> dict:
    start_clean(client)
    harmless_at = None
    if incident.harmless_deploy == "before":
        harmless_at = harmless_deploy()
        time.sleep(HARMLESS_LEAD_S)

    before = order_results(client)
    if set(before) - NORMAL_RESULTS:
        raise RuntimeError(f"orders were already failing before the incident: {before}")

    broke_at = now()
    chaos.SCENARIOS[incident.scenario](client, incident.target)
    if incident.harmless_deploy == "after":
        time.sleep(HARMLESS_DELAY_S)
        harmless_at = harmless_deploy()
    time.sleep(max(0, incident.wait_s - (now() - broke_at).total_seconds()))

    recorded_at = now()
    answers = [{"name": name, "arguments": arguments, "result": run_tool(name, arguments)}
               for name, arguments in CALLS]
    during = order_results(client)

    # Refuse to save a recording that is not what it claims to be.
    if failed := [a for a in answers if a["result"].startswith("error:")]:
        raise RuntimeError(f"a tool failed: {failed[0]}")
    if not set(during) - NORMAL_RESULTS:
        raise RuntimeError(f"orders were not failing during the incident: {during}")
    if (recorded_at - broke_at).total_seconds() > incident.wait_s + 30:
        raise RuntimeError("it took much longer than planned (did the laptop sleep?)")

    return {
        "id": incident.id,
        "held_out": incident.held_out,
        "answer": {"faulty_service": incident.answer_service, "category": CATEGORY[incident.scenario]},
        # What we did and what customers saw. For checking the recording, never shown to the agent.
        "truth": {"scenario": incident.scenario, "target": incident.target, "broke_at": stamp(broke_at),
                  "recorded_at": stamp(recorded_at), "harmless_deploy": incident.harmless_deploy,
                  "harmless_deploy_at": harmless_at, "orders_before": before, "orders_during": during},
        "tools": answers,
    }


def main() -> None:
    by_id = {i.id: i for i in INCIDENTS}
    ids = sys.argv[1:]
    if ids == ["all"]:
        ids = [i for i in by_id if not (FOLDER / f"{i}.json").exists()]
    if not ids or set(ids) - set(by_id):
        sys.exit(f"usage: python evals/record_incident.py ID ... (or: all)\nids: {', '.join(by_id)}")
    if existing := [i for i in ids if (FOLDER / f"{i}.json").exists()]:
        sys.exit(f"already recorded: {', '.join(existing)}. Recordings are never overwritten.")

    client = docker.from_env()
    FOLDER.mkdir(exist_ok=True)
    failed = []
    keep_awake(True)
    for id in ids:
        chaos.say(f"=== {id}")
        try:
            result = record(client, by_id[id])
            (FOLDER / f"{id}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                               encoding="utf-8", newline="\n")
            chaos.say(f"saved {id}: customers saw {result['truth']['orders_during']}")
        except (Exception, SystemExit) as e:   # chaos.py stops with SystemExit when a step fails
            failed.append(id)
            chaos.say(f"NOT SAVED {id}: {e}")
        finally:
            chaos.reset(client)                # never leave the store broken
    keep_awake(False)
    if failed:
        sys.exit(f"not recorded: {', '.join(failed)}")


if __name__ == "__main__":
    main()
