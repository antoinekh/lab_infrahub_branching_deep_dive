#!/bin/bash
# Run a command in a one-off task-worker container, with this repository mounted on /lab.
set -euo pipefail

usage() {
  cat <<USAGE
Usage: $(basename "$0") [-h] COMMAND [ARGS...]

Run COMMAND in a one-off task-worker container of the lab stack (project infrahub-talk).
The container has the Python SDK and infrahubctl of the running Infrahub image.
This repository is mounted on /lab.

Environment:
  INFRAHUB_MAX_CONCURRENT_EXECUTION  SDK batch concurrency (default: 2)

Examples:
  $(basename "$0") infrahubctl info
  $(basename "$0") python /lab/00_setup/seed.py
  $(basename "$0") python /lab/03_dependencies/impact.py rtr-par-01 --branch maint-rtr-par-01
USAGE
}

if [[ -z ${1:-} ]]; then
  usage >&2
  exit 1
fi
if [[ $1 == "-h" || $1 == "--help" ]]; then
  usage
  exit 0
fi

cd "$(dirname "$0")"
# --no-deps: without it, compose re-creates the running server with the default sizing (4 API workers, 2 task workers).
# PYTHONDONTWRITEBYTECODE: the container runs as root and would leave root-owned .pyc files in the repository.
# INFRAHUB_TIMEOUT: after a restart, the server loads the schema of every branch and the first calls pass the 60 s default.
docker compose -p infrahub-talk run --rm --no-deps -v "$PWD:/lab" \
  -e INFRAHUB_TIMEOUT=300 \
  -e PYTHONPATH=/lab \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e INFRAHUB_MAX_CONCURRENT_EXECUTION="${INFRAHUB_MAX_CONCURRENT_EXECUTION:-2}" \
  task-worker "$@"
