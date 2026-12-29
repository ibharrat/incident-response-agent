"""The agent's tools. They only read: nothing in this file can change the store.

Each tool is a function that returns short text, a Pydantic class that describes its inputs,
and a description that tells Claude what it does. Tools report facts and leave the
conclusions to the agent.

Run one by hand to see exactly what Claude would see:
    python agent/tools.py get_service_status
    python agent/tools.py get_logs service=orders-api errors_only=true
    python agent/tools.py get_metrics service=orders-api
    python agent/tools.py get_recent_changes
"""

import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import docker
import requests
from docker.errors import DockerException
from docker.models.containers import Container
from pydantic import BaseModel, ConfigDict, Field, ValidationError

PROJECT = "incident-response-agent"   # Compose labels every container with its project name
SERVICES = ["postgres", "inventory-svc", "orders-api"]
PROMETHEUS_URL = "http://127.0.0.1:9090"
CHANGE_HISTORY = Path(__file__).resolve().parent.parent / "demo-store" / "deploys.jsonl"   # written by deploy.py
MAX_LOG_LINES = 50        # returned to Claude; every line is paid for again on each later step
SEARCHED_LOG_LINES = 2000   # how far back errors_only looks for matches
METRICS_MINUTES = 10      # length of the get_metrics timeline, one row per minute
MAX_CHANGES = 10


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")   # reject arguments we never defined


def containers_by_service() -> dict[str, Container]:
    found = docker.from_env().containers.list(
        all=True, filters={"label": f"com.docker.compose.project={PROJECT}"})   # all: stopped ones too
    return {c.labels["com.docker.compose.service"]: c for c in found}


# ---------------------------------------------------------------- get_service_status

class GetServiceStatusInput(ToolInput):
    pass   # takes no arguments


def prometheus_up() -> dict[str, str]:
    """Could Prometheus reach each service on its last try? {"orders-api": "1", ...}"""
    response = requests.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": "up"}, timeout=5)
    response.raise_for_status()
    return {r["metric"]["job"]: r["value"][1] for r in response.json()["data"]["result"]}


def get_service_status() -> str:
    by_service = containers_by_service()
    try:
        up = prometheus_up()
        missing = "not monitored"
    except requests.RequestException:
        up = {}
        missing = "unknown (Prometheus did not answer)"

    lines = []
    for service in SERVICES:
        if service not in by_service:
            lines.append(f"{service}: no container found")
            continue
        state = by_service[service].attrs["State"]
        facts = [f"state={state['Status']}", f"started_at={state['StartedAt'][:19]}Z"]
        if state["Status"] == "running":
            facts.append(f"health_check={state.get('Health', {}).get('Status', 'none')}")
        else:   # the last health result is out of date once the container has stopped
            facts += [f"finished_at={state['FinishedAt'][:19]}Z", f"exit_code={state['ExitCode']}",
                      f"oom_killed={state['OOMKilled']}"]
        facts.append(f"prometheus_up={up.get(service, missing)}")
        lines.append(f"{service}: " + ", ".join(facts))
    return "\n".join(lines)


# ---------------------------------------------------------------- get_logs

class GetLogsInput(ToolInput):
    service: Literal["postgres", "inventory-svc", "orders-api"]   # no default, so it is required
    errors_only: bool = Field(                                    # has a default, so it is optional
        default=False,
        description="true: only WARN and ERROR lines. Leave out to get every line. No effect on "
                    "postgres, which uses different log levels.",
    )


def is_warning_or_error(line: str) -> bool:
    try:
        return json.loads(line)["level"] != "INFO"
    except (ValueError, KeyError, TypeError):
        return True   # not one of our JSON lines (a crash message, for example), so don't hide it


def get_logs(service: str, errors_only: bool = False) -> str:
    container = containers_by_service().get(service)
    if container is None:
        return f"{service}: no container found"

    # Postgres logs little, and reports queries stuck on a lock at its normal LOG level,
    # so filtering it by level would hide real evidence.
    filtered = errors_only and service != "postgres"
    text = container.logs(tail=SEARCHED_LOG_LINES if filtered else MAX_LOG_LINES)
    lines = text.decode(errors="replace").splitlines()
    if filtered:
        lines = [line for line in lines if is_warning_or_error(line)]
    lines = lines[-MAX_LOG_LINES:]

    kind = f"WARN/ERROR lines among its last {SEARCHED_LOG_LINES} lines" if filtered else "most recent lines"
    header = (f"{service}: {len(lines)} {kind}, oldest first. "
              f"Current time: {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}")
    return "\n".join([header, *lines])


# ---------------------------------------------------------------- get_metrics

class GetMetricsInput(ToolInput):
    service: Literal["inventory-svc", "orders-api"]   # the two that Prometheus collects from


def prometheus_timeline(query: str, start: int, end: int) -> dict[int, float]:
    """Run a query for every minute from start to end. {unix time: value}; minutes without data are left out."""
    response = requests.get(f"{PROMETHEUS_URL}/api/v1/query_range", timeout=5,
                            params={"query": query, "start": start, "end": end, "step": 60})
    response.raise_for_status()
    result = response.json()["data"]["result"]
    if not result:
        return {}
    values = {int(t): float(v) for t, v in result[0]["values"]}
    return {t: v for t, v in values.items() if not math.isnan(v)}   # NaN: nothing to calculate from


def get_metrics(service: str) -> str:
    end = int(time.time())
    start = end - (METRICS_MINUTES - 1) * 60
    job = f'job="{service}"'
    # [1m] with one row per minute: the rows sit side by side, with no gap or overlap to speak of.
    requests_s = prometheus_timeline(f"sum(rate(http_requests_total{{{job}}}[1m]))", start, end)
    errors_s = prometheus_timeline(f'sum(rate(http_requests_total{{{job},status=~"5.."}}[1m]))', start, end)
    p95 = prometheus_timeline(
        f"histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{{{job}}}[1m])))",
        start, end)

    lines = [f"{service}: each row covers the minute ending at that time (UTC). The last row ends now.",
             "time      requests/s  error_rate  p95_latency"]
    for t in range(start, end + 1, 60):
        clock = f"{datetime.fromtimestamp(t, timezone.utc):%H:%M:%S}"
        if t not in requests_s:
            lines.append(f"{clock}  no data")
            continue
        # With traffic but no 5xx series, there were simply no errors.
        error_rate = f"{errors_s.get(t, 0) / requests_s[t]:.0%}" if requests_s[t] else "-"
        latency = f"{p95[t]:.2f}s" if t in p95 else "-"
        lines.append(f"{clock}  {requests_s[t]:<10.1f}  {error_rate:<10}  {latency}")
    return "\n".join(lines)


# ---------------------------------------------------------------- get_recent_changes

class GetRecentChangesInput(ToolInput):
    pass   # takes no arguments


def get_recent_changes() -> str:
    now = f"Current time: {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
    try:
        records = [json.loads(line) for line in CHANGE_HISTORY.read_text(encoding="utf-8").splitlines()]
    except FileNotFoundError:   # deploy.py creates the file on the first change
        records = []
    if not records:
        return f"No changes recorded. {now}"
    lines = [f"{r['time']}  {r['service']}  {r['setting']}: {r['old']} -> {r['new']}"
             for r in records[-MAX_CHANGES:]]
    return "\n".join([f"{len(lines)} most recent changes, oldest first. {now}", *lines])


# ---------------------------------------------------------------- what Claude is told

TOOLS = [
    {
        "name": "get_service_status",
        "description": (
            "Get the current state of every service in the store: whether its container is running, "
            "when it started, its health check result, and whether Prometheus can reach it "
            "(prometheus_up: 1 = yes, 0 = no). For a stopped container it gives the exit code and stop "
            "time instead of the health check. A passing health check only means the process answers a "
            "basic check. It does not prove that customer requests succeed."
        ),
        "input_schema": GetServiceStatusInput.model_json_schema(),
    },
    {
        "name": "get_logs",
        "description": (
            f"Get the last {MAX_LOG_LINES} log lines of one service, oldest first. Works on stopped "
            "services too. Most lines are normal requests; set errors_only to skip those. Lines can be "
            "old, so compare their times with the current time given at the top. The same request_id in "
            "two services' logs means the same customer request."
        ),
        "input_schema": GetLogsInput.model_json_schema(),
    },
    {
        "name": "get_metrics",
        "description": (
            f"Get a minute-by-minute timeline of one service's last {METRICS_MINUTES} minutes: requests per "
            "second, error rate (share of requests answered with a 5xx status) and p95 latency (95% of "
            "requests were faster than this). \"no data\" means Prometheus collected nothing from the "
            "service in that minute."
        ),
        "input_schema": GetMetricsInput.model_json_schema(),
    },
    {
        "name": "get_recent_changes",
        "description": (
            f"Get the last {MAX_CHANGES} configuration changes deployed to the store's services: when, which "
            "service, which setting, and its old and new values. A change being recent does not prove "
            "that it caused a problem."
        ),
        "input_schema": GetRecentChangesInput.model_json_schema(),
    },
]

# The name Claude sends back -> the function our code runs, and the class that checks its inputs.
FUNCTIONS = {
    "get_service_status": (get_service_status, GetServiceStatusInput),
    "get_logs": (get_logs, GetLogsInput),
    "get_metrics": (get_metrics, GetMetricsInput),
    "get_recent_changes": (get_recent_changes, GetRecentChangesInput),
}


def run_tool(name: str, arguments: dict) -> str:
    """Run the tool Claude asked for. Problems come back as text, so Claude can react to them."""
    if name not in FUNCTIONS:
        return f"error: unknown tool {name}"
    function, input_class = FUNCTIONS[name]
    try:
        checked = input_class.model_validate(arguments)   # model output is untrusted input
        return function(**checked.model_dump())
    except ValidationError as e:
        problems = [f"{'.'.join(map(str, p['loc']))}: {p['msg']}" for p in e.errors()]
        return "error: invalid arguments: " + "; ".join(problems)
    except (DockerException, requests.RequestException) as e:
        return f"error: {name} could not get its data: {e}"


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(f"usage: python agent/tools.py TOOL [name=value ...]\ntools: {', '.join(FUNCTIONS)}")
    print(run_tool(sys.argv[1], dict(a.partition("=")[::2] for a in sys.argv[2:])))
