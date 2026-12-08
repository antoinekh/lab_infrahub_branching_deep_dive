"""Step 3 demo, one beat per call: the routers of the par pair go into maintenance, one after the other."""

from infrahub_sdk import InfrahubClient

from labkit.beats import run_beats
from labkit.branches import delete_branches, ensure_branch, open_proposed_change

BRANCH = "maint-rtr-par-01"


async def set_maintenance(client: InfrahubClient, router_name: str) -> None:
    await ensure_branch(client, BRANCH)
    router = await client.get(kind="DcimDevice", name__value=router_name, branch=BRANCH)
    # Only the status changes: the traversal still goes through the router, and only a rule that reads the status sees it.
    router.status.value = "maintenance"
    await router.save()
    print(f"{BRANCH}: {router_name} in maintenance")


async def maint_01(client: InfrahubClient) -> None:
    """rtr-par-01 in maintenance"""
    await set_maintenance(client, "rtr-par-01")


async def maint_02(client: InfrahubClient) -> None:
    """rtr-par-02 in maintenance as well: the par pair is down"""
    await set_maintenance(client, "rtr-par-02")


async def propose(client: InfrahubClient) -> None:
    """open a proposed change for the maintenance branch"""
    await open_proposed_change(client, BRANCH, "Maintenance of the par router pair")


async def cleanup(client: InfrahubClient) -> None:
    """delete the demo branch"""
    await delete_branches(client, [BRANCH])


if __name__ == "__main__":
    run_beats(__doc__, {"maint-01": maint_01, "maint-02": maint_02, "propose": propose, "cleanup": cleanup})
