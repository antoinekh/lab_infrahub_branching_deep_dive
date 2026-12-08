"""Add the Gitea checks repository to Infrahub as a read-only repository, or move it to a new commit, and wait for the import."""

import argparse
import asyncio
import time
from datetime import UTC, datetime, timedelta

from infrahub_sdk import InfrahubClient

REPOSITORY = "network-checks"
# The address inside the Docker network: Infrahub pulls from Gitea, not from the host.
LOCATION = "http://gitea:3000/lab/network-checks.git"
# The import is done only when each check definition exists: the sync status alone reads in-sync too early.
CHECKS = {"firewall_dual_homing", "application_criticality", "application_isolation"}
IMPORT_TIMEOUT_SECONDS = 180
POLL_SECONDS = 2
IN_SYNC = "in-sync"
# The import of a moved commit runs as this task; the sync status flips once per sub-task, so only its end counts.
PULL_TASK_TITLE = f"Pull latest commit on {REPOSITORY}"
TASK_FAILED_STATES = {"FAILED", "CRASHED", "CANCELLED"}
TASKS_QUERY = """
query Tasks($related: [String!]) {
  InfrahubTask(related_node__ids: $related, limit: 20) {
    edges { node { title state created_at } }
  }
}
"""


async def imported_checks(client: InfrahubClient) -> set[str]:
    definitions = await client.all(kind="CoreCheckDefinition")
    return {definition.name.value for definition in definitions}


async def pull_task_state(client: InfrahubClient, repository_id: str, since: datetime) -> str | None:
    """State of the pull task started after ``since``, or None while Infrahub has not started it."""
    data = await client.execute_graphql(query=TASKS_QUERY, variables={"related": [repository_id]})
    for edge in data["InfrahubTask"]["edges"]:
        task = edge["node"]
        if task["title"] == PULL_TASK_TITLE and datetime.fromisoformat(task["created_at"]) >= since:
            return task["state"]
    return None


async def main(commit: str) -> None:
    client = InfrahubClient()
    started = time.monotonic()
    moved_at: datetime | None = None
    repository = await client.get(kind="CoreReadOnlyRepository", name__value=REPOSITORY, raise_when_missing=False)
    if repository is None:
        # Read-only: Infrahub only reads the checks, and never pushes to the repository.
        repository = await client.create(kind="CoreReadOnlyRepository", name=REPOSITORY, location=LOCATION, ref="main")
        await repository.save()
        print(f"{REPOSITORY}: added on {LOCATION}")
    # A read-only repository stays on its commit: setting the new commit is what makes Infrahub import it.
    elif repository.commit.value != commit:
        # Containers share the host clock; the margin absorbs the rounding of task timestamps.
        moved_at = datetime.now(UTC) - timedelta(seconds=2)
        repository.commit.value = commit
        await repository.save()
        print(f"{REPOSITORY}: moved to commit {commit[:8]}")
    else:
        print(f"{REPOSITORY}: already on commit {commit[:8]}")

    # Right after a move the status still reads in-sync with the old definitions: wait for the pull task first.
    pulled = moved_at is None
    while time.monotonic() - started < IMPORT_TIMEOUT_SECONDS:
        if not pulled:
            state = await pull_task_state(client, repository.id, moved_at)
            if state in TASK_FAILED_STATES:
                raise SystemExit(
                    f"{REPOSITORY}: import of commit {commit[:8]} {state}, see the Tasks page of the repository"
                )
            pulled = state == "COMPLETED"
        repository = await client.get(kind="CoreReadOnlyRepository", name__value=REPOSITORY)
        if pulled and repository.commit.value == commit and repository.sync_status.value == IN_SYNC:
            missing = CHECKS - await imported_checks(client)
            if not missing:
                print(f"{REPOSITORY}: commit {commit[:8]} imported, checks: {', '.join(sorted(CHECKS))}")
                print("Branches created before this import keep the old checks until you rebase them.")
                return
        await asyncio.sleep(POLL_SECONDS)
    raise SystemExit(
        f"{REPOSITORY}: commit {commit[:8]} not imported after {IMPORT_TIMEOUT_SECONDS} s "
        f"(sync status {repository.sync_status.value}), see Integrations > Git Repositories"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True, help="commit pushed to Gitea")
    args = parser.parse_args()
    asyncio.run(main(commit=args.commit))
