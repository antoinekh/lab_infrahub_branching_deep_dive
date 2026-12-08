"""Check that the task workers take flows, and clear the flow runs that block them: run it before a demo."""

import asyncio
import datetime
import os
import sys
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any

import httpx
from infrahub_sdk import InfrahubClient

PREFECT_API = os.environ["PREFECT_API_URL"]
WORK_POOL = "infrahub-worker"
TELEMETRY_FLOW = "anonymous_telemetry_send"
PROBE_BRANCH = "preflight-probe"
POOL_READY_TIMEOUT_SECONDS = 90
PROBE_TIMEOUT_SECONDS = 120
# A run still waiting this long after its start time was left behind by a stack that stopped while it was queued.
STALE_AFTER = datetime.timedelta(minutes=10)


# The exit status of the script: preflight.sh restarts the task workers on 3, then runs the check once more.
class Outcome(Enum):
    READY = 0
    FAILED = 1
    RESTART_WORKERS = 3


@dataclass(frozen=True)
class FlowRun:
    id: str
    name: str
    flow: str
    state: str
    expected_start: str


async def prefect(http: httpx.AsyncClient, path: str, body: dict[str, Any] | None = None) -> Any:
    response = await (http.post(path, json=body) if body is not None else http.get(path))
    response.raise_for_status()
    return response.json()


async def flow_runs(http: httpx.AsyncClient, filters: dict[str, Any]) -> list[FlowRun]:
    flows = {flow["id"]: flow["name"] for flow in await prefect(http, "/flows/filter", {"limit": 200})}
    runs = await prefect(http, "/flow_runs/filter", {"flow_runs": filters, "limit": 200})
    return [
        FlowRun(
            id=run["id"],
            name=run["name"],
            flow=flows.get(run["flow_id"], "?"),
            state=run["state_name"],
            expected_start=run["expected_start_time"],
        )
        for run in runs
    ]


async def cancel(http: httpx.AsyncClient, run: FlowRun) -> None:
    """A cancelled run also gives back the concurrency slot of its deployment."""
    await prefect(
        http, f"/flow_runs/{run.id}/set_state", {"state": {"type": "CANCELLED", "name": "Cancelled"}, "force": True}
    )
    print(f"  cancelled {run.flow} ({run.state} since {run.expected_start[:19]})")


async def wait_for_pool(http: httpx.AsyncClient) -> bool:
    """The pool reads READY only once a worker has registered with Prefect after its start."""
    deadline = time.monotonic() + POOL_READY_TIMEOUT_SECONDS
    while True:
        status = (await prefect(http, f"/work_pools/{WORK_POOL}"))["status"]
        if status == "READY" or time.monotonic() > deadline:
            print(f"work pool {WORK_POOL}: {status}")
            return status == "READY"
        await asyncio.sleep(3)


async def pause_telemetry(http: httpx.AsyncClient) -> None:
    """The opt-out skips only the upload, so the daily run still gathers; Infrahub keeps the pause when it restarts."""
    deployments = await prefect(http, "/deployments/filter", {"deployments": {"name": {"any_": [TELEMETRY_FLOW]}}})
    for deployment in deployments:
        if not deployment["paused"]:
            await prefect(http, f"/deployments/{deployment['id']}/pause_deployment", {})
    print(f"telemetry schedule: paused{'' if all(d['paused'] for d in deployments) else ' now'}")


async def clear_telemetry(http: httpx.AsyncClient) -> bool:
    """Cancel every telemetry run that is not finished; return True when one was already running in a worker."""
    now = datetime.datetime.now(datetime.UTC).isoformat()
    running = await flow_runs(http, {"state": {"type": {"any_": ["RUNNING"]}}})
    waiting = await flow_runs(
        http, {"state": {"type": {"any_": ["PENDING", "SCHEDULED"]}}, "expected_start_time": {"before_": now}}
    )
    telemetry = [run for run in running + waiting if run.flow == TELEMETRY_FLOW]
    print(f"telemetry runs to cancel: {len(telemetry)}")
    for run in telemetry:
        await cancel(http, run)
    return any(run.state == "Running" for run in telemetry)


async def clear_stale_runs(http: httpx.AsyncClient) -> None:
    """A run queued for a long time holds a concurrency slot of its deployment, so the next runs of that flow wait for ever."""
    cutoff = (datetime.datetime.now(datetime.UTC) - STALE_AFTER).isoformat()
    stale = await flow_runs(
        http, {"state": {"type": {"any_": ["PENDING"]}}, "expected_start_time": {"before_": cutoff}}
    )
    print(f"runs queued for more than {STALE_AFTER.seconds // 60} min: {len(stale)}")
    for run in stale:
        await cancel(http, run)


async def probe() -> bool:
    """Create and delete a branch: both are flows, so they pass only when a worker takes them."""
    client = InfrahubClient()
    if PROBE_BRANCH in await client.branch.all():
        await client.branch.delete(PROBE_BRANCH)
    started = time.monotonic()
    try:
        await asyncio.wait_for(
            client.branch.create(branch_name=PROBE_BRANCH, sync_with_git=False, wait_until_completion=True),
            PROBE_TIMEOUT_SECONDS,
        )
        created_in = time.monotonic() - started
        started = time.monotonic()
        await asyncio.wait_for(client.branch.delete(PROBE_BRANCH), PROBE_TIMEOUT_SECONDS)
    except TimeoutError:
        print(f"probe branch {PROBE_BRANCH}: no answer within {PROBE_TIMEOUT_SECONDS} s")
        return False
    print(f"probe branch {PROBE_BRANCH}: created in {created_in:.1f} s, deleted in {time.monotonic() - started:.1f} s")
    return True


async def main() -> Outcome:
    # Prefect has no host port: the script runs in a task-worker container, which reaches the task manager directly.
    async with httpx.AsyncClient(base_url=PREFECT_API, timeout=30) as http:
        pool_ready = await wait_for_pool(http)
        await pause_telemetry(http)
        telemetry_was_running = await clear_telemetry(http)
        await clear_stale_runs(http)
    # A cancelled run keeps running inside the worker process that holds it: only a restart frees that worker.
    if telemetry_was_running or not pool_ready:
        return Outcome.RESTART_WORKERS
    return Outcome.READY if await probe() else Outcome.FAILED


if __name__ == "__main__":
    sys.exit(asyncio.run(main()).value)
