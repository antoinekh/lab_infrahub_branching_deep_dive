# Potential issues

Known issues of the lab stack that stop branch operations during a demo, and the check that clears them before you start.

> [!IMPORTANT]
> Run `make preflight` after every start (`make up` runs it for you), and before a live demo. When the stack was stopped over a night, the late flow runs of the night start with it, and one of them can block a task worker: then branch operations, diffs and checks wait for ever. The script clears them, restarts the workers when needed, and proves with a probe branch that flows run.

## The check

```bash
make preflight
```

It runs `preflight.py` in a one-off task-worker container:

1. waits up to 90 s for the work pool `infrahub-worker` of the task workers to read `READY`;
2. pauses the schedule of the telemetry flow, and cancels every telemetry flow run that runs or is late (issue 1);
3. cancels every flow run that is queued for more than 10 minutes, which gives back its concurrency slot (issue 2);
4. creates and deletes the branch `preflight-probe`: both are flows, so they pass only when a worker takes them.

When a worker was busy with a run that it cancelled, or the pool is not `READY`, the script restarts the `task-worker` containers and checks once more. It exits 0 when the lab is ready, 1 when it is not.

```text
==> Check the task workers
work pool infrahub-worker: READY
telemetry schedule: paused
telemetry runs to cancel: 0
runs queued for more than 10 min: 0
probe branch preflight-probe: created in 3.7 s, deleted in 6.7 s

==> Ready
```

A healthy stack passes in about 20 s. With the workers stopped, the script restarts them and passes in about 3 minutes; the first branch after a worker start took 45 s.

## Issue 1: a telemetry run blocks the task worker

**Symptom.** A branch create, delete, diff, merge or check never starts. The SDK fails with `ServerNotResponsiveError ... (timeout: 300 sec)`. In the Prefect API (`http://task-manager:4200/api`, from a container), the flow runs stay `Scheduled / Late`, the work pool `infrahub-worker` reads `NOT_READY`, and the worker process uses most of a CPU core.

**Cause, as far as known.** Infrahub runs the flow `anonymous_telemetry_send` once a day at 02:xx UTC (the minute is random per install). When the stack was stopped over a night, Prefect starts the missed runs with the stack. On 2026-12-07 two such runs stayed for 15 minutes in their gather tasks ("Gather 24h Activity", "Gather Account Information"), and the only task worker took no other flow. Two runs started by hand on a running stack finished in 7 s: the hang needs the start after a stop, and its exact cause is still open.

**The opt-out does not prevent it.** In the 1.12.3 source (`infrahub/telemetry/tasks.py`), the flow always gathers the data and stores a snapshot; `INFRAHUB_TELEMETRY_OPTOUT=true` only skips the upload. The schedule is registered whatever the opt-out (`infrahub/workflows/catalogue.py`). The lab sets the opt-out, so nothing leaves the laptop, but the daily run still starts.

**What the lab does.**

- `preflight.sh` pauses the deployment `anonymous_telemetry_send` in Prefect. A paused deployment gets no new run, and Prefect removes the runs it had already scheduled. Infrahub saves its deployments again at each start but keeps the pause; a `down -v` resets Prefect, so the script pauses it again at each run.
- 2 task workers (`INFRAHUB_TASK_WORKER_REPLICAS=2`), so a hung run blocks one worker, not all flows.
- `preflight.sh` cancels the telemetry runs and restarts the workers: a cancelled run keeps running inside the worker process until it restarts.

## Issue 2: a flow that never runs again

**Symptom.** A periodic flow, for example `merge-watcher` (detects failed merges) or `git_repositories_sync`, does not run any more; each new run is cancelled at once.

**Cause.** A stack stopped while a run was queued leaves that run in `Pending / Submitting`. Several Infrahub flows have a deployment concurrency limit of 1 with `CANCEL_NEW`: the stuck run keeps the only slot, so Prefect cancels every later run. On 2026-12-07 four runs were stuck this way since the stop of 2026-12-04.

**What the lab does.** `preflight.sh` cancels the runs queued for more than 10 minutes; their slots go back to 0.

<details>
<summary><h2>Tips</h2></summary>

- **Before a stream, test the real case once.** Stop the stack over a night (after 02:xx UTC), start it with `make up` (it runs the preflight check), then run the demo beats.
- **Read the state by hand.** From a container of the stack:

  ```bash
  docker compose -p infrahub-talk exec infrahub-server python -c "import httpx; print(httpx.get('http://task-manager:4200/api/work_pools/infrahub-worker').json()['status'])"
  ```

- **Restart only the workers.** `docker compose -p infrahub-talk restart task-worker` restarts both replicas and leaves the server, the database and the data as they are.

</details>
