"""Step 4 demo, one beat per call: an incident disables the odd backbone link between par and lys."""

from infrahub_sdk import InfrahubClient

from labkit.beats import run_beats
from labkit.branches import delete_branches, ensure_branch

BRANCH = "incident-par-lys"
# Both ends of the cable rtr-par-01--rtr-lys-01 (the odd plane).
LINK_ENDS = (("rtr-par-01", "et-0/0/1"), ("rtr-lys-01", "et-0/0/2"))


async def incident(client: InfrahubClient) -> None:
    """both interfaces of the odd par-lys link disabled"""
    await ensure_branch(client, BRANCH)
    for device, port in LINK_ENDS:
        interface = await client.get(
            kind="InterfacePhysical", device__name__value=device, name__value=port, branch=BRANCH
        )
        # Both ends, as an operator records a link down; Path mode ignores statuses, so it still finds the path.
        interface.status.value = "disabled"
        await interface.save()
        print(f"{BRANCH}: {device} {port} disabled")


async def cleanup(client: InfrahubClient) -> None:
    """delete the demo branch"""
    await delete_branches(client, [BRANCH])


if __name__ == "__main__":
    run_beats(__doc__, {"incident": incident, "cleanup": cleanup})
