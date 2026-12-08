"""Branches and proposed changes of the demo steps."""

from infrahub_sdk import InfrahubClient
from infrahub_sdk.exceptions import GraphQLError


async def ensure_branch(client: InfrahubClient, name: str) -> None:
    branches = await client.branch.all()
    # Idempotent, so any beat can start the demo; data only (no Git branch), and wait so the next call can use it.
    if name not in branches:
        await client.branch.create(branch_name=name, sync_with_git=False, wait_until_completion=True)
        print(f"branch {name} created")


async def delete_branches(client: InfrahubClient, names: list[str]) -> None:
    branches = await client.branch.all()
    # A missing branch is not an error, so a cleanup can run twice.
    for name in names:
        if name in branches:
            await client.branch.delete(name)
            print(f"branch {name} deleted")
        else:
            print(f"branch {name} does not exist")


async def open_proposed_change(client: InfrahubClient, branch: str, name: str) -> None:
    """Open a proposed change from the branch to main, unless one is already open: its checks start at once."""
    existing = await client.filters(kind="CoreProposedChange", source_branch__value=branch, state__value="open")
    if existing:
        print(f"proposed change already open for {branch}: {existing[0].name.value}")
        return
    proposed_change = await client.create(
        kind="CoreProposedChange", name=name, source_branch=branch, destination_branch="main"
    )
    await proposed_change.save()
    print(f"proposed change opened for {branch}: {name}")


async def _open_proposed_change_id(client: InfrahubClient, branch: str) -> str | None:
    existing = await client.filters(kind="CoreProposedChange", source_branch__value=branch, state__value="open")
    if not existing:
        print(f"no open proposed change for {branch}")
        return None
    return existing[0].id


async def retry_proposed_change_checks(client: InfrahubClient, branch: str) -> None:
    """Run every validator of the open proposed change again: an edit on the branch does not."""
    proposed_change_id = await _open_proposed_change_id(client, branch)
    if proposed_change_id is None:
        return
    await client.execute_graphql(
        query="mutation Retry($id: String!) { CoreProposedChangeRunCheck(data: {id: $id, check_type: ALL}) { ok } }",
        variables={"id": proposed_change_id},
    )
    print(f"checks started again for {branch}")


async def merge_proposed_change(client: InfrahubClient, branch: str) -> None:
    """Merge the open proposed change; Infrahub refuses it while a check fails."""
    proposed_change_id = await _open_proposed_change_id(client, branch)
    if proposed_change_id is None:
        return
    try:
        await client.execute_graphql(
            query="mutation Merge($id: String!) { CoreProposedChangeMerge(data: {id: $id}, wait_until_completion: true) { ok } }",
            variables={"id": proposed_change_id},
        )
    # The refusal is the expected answer of the demo, not a crash: print the reason that Infrahub gives.
    except GraphQLError as error:
        print(f"merge of {branch} refused: {error.errors[0]['message']}")
        return
    print(f"{branch} merged into main")
