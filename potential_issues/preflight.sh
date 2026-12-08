#!/bin/bash
# Check before a demo that the task workers take flows; clear and restart them when an old flow run blocks them.
set -euo pipefail

# The exit status of preflight.py when a worker must restart.
RESTART_WORKERS=3

usage() {
  cat <<USAGE
Usage: $(basename "$0") [-h]

Check that the lab is ready for a demo, after every "docker compose up":
  1. the work pool of the task workers is READY;
  2. the telemetry schedule is paused, and no telemetry flow run is running or
     waiting (it can block a worker);
  3. no flow run is queued for more than 10 min (a stack stopped while it was
     queued leaves it there, and it keeps the concurrency slot of its flow);
  4. a probe branch is created and deleted, so a worker takes flows.

When a worker is busy with a cancelled run, or the pool is not READY, the
script restarts the task-worker containers and checks again, once.

Exit status: 0 ready, 1 not ready.

Example:
  WEB_CONCURRENCY=1 INFRAHUB_TASK_WORKER_REPLICAS=2 docker compose -p infrahub-talk up -d --wait
  ./potential_issues/preflight.sh
USAGE
}

step() {
  if [[ -t 1 ]]; then
    printf '\n\033[1;34m==> %s\033[0m\n' "$1"
  else
    printf '\n==> %s\n' "$1"
  fi
}

if (( $# > 0 )); then
  [[ $1 == "-h" || $1 == "--help" ]] && { usage; exit 0; }
  usage >&2
  exit 1
fi

cd "$(dirname "$0")/.."

check() {
  ./run.sh python /lab/potential_issues/preflight.py 2>&1 | grep -v '^ Container '
  return "${PIPESTATUS[0]}"
}

step "Check the task workers"
status=0
check || status=$?

if (( status == RESTART_WORKERS )); then
  step "Restart the task workers"
  docker compose -p infrahub-talk restart task-worker 2>&1 | grep -v '^ Container .*Restarting'
  step "Check the task workers again"
  status=0
  check || status=$?
fi

if (( status == 0 )); then
  step "Ready"
  exit 0
fi
step "Not ready (status $status): see potential_issues/README.md"
exit 1
