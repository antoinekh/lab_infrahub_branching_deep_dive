"""Step 2 demo, one beat per call: a new firewall on one router, then an application moved to a weaker firewall."""

from infrahub_sdk import InfrahubClient
from infrahub_sdk.node import InfrahubNode

from labkit.beats import run_beats
from labkit.branches import (
    delete_branches,
    ensure_branch,
    merge_proposed_change,
    open_proposed_change,
    retry_proposed_change_checks,
)

FIREWALL_BRANCH = "add-fw-lys-r02"
APPLICATION_BRANCH = "move-payments-01"
NEW_FIREWALL = "fw-lys-r02"
# The seed uses et-0/0/10 to et-0/0/12 for the three firewalls of a site: et-0/0/13 is free on every router.
NEW_ROUTER_PORT = "et-0/0/13"
APPLICATION = "payments-01"
DEMO_BRANCHES = (FIREWALL_BRANCH, APPLICATION_BRANCH)


async def ports(client: InfrahubClient, firewall_port: str, router_name: str) -> list[InfrahubNode]:
    """A port of the new firewall and the free port of a router, on the firewall branch."""
    branch = FIREWALL_BRANCH
    firewall = await client.get(kind="SecurityFirewall", name__value=NEW_FIREWALL, branch=branch)
    router = await client.get(kind="DcimDevice", name__value=router_name, branch=branch)
    # Upserts: a port that already exists is reused, so every beat can run again.
    ends: list[InfrahubNode] = []
    for device, port in ((firewall, firewall_port), (router, NEW_ROUTER_PORT)):
        interface = await client.create(
            kind="InterfacePhysical", name=port, device=device, status="active", branch=branch
        )
        await interface.save(allow_upsert=True)
        ends.append(interface)
    return ends


async def connect(client: InfrahubClient, firewall_port: str, router_name: str) -> None:
    """Cable a port of the new firewall to a free port of a router, on the firewall branch."""
    branch = FIREWALL_BRANCH
    ends = await ports(client, firewall_port, router_name)
    cable = await client.create(
        kind="DcimCable",
        label=f"{NEW_FIREWALL}--{router_name}",
        status="connected",
        connected_endpoints=ends,
        branch=branch,
    )
    await cable.save(allow_upsert=True)
    print(f"{branch}: {NEW_FIREWALL} {firewall_port} cabled to {router_name} {NEW_ROUTER_PORT}")


async def cable_on(client: InfrahubClient, router_name: str) -> InfrahubNode | None:
    """The cable on the free port of a router, on the firewall branch, or None."""
    branch = FIREWALL_BRANCH
    # Found through the port, not the label: a cable drawn in the UI can have any label, or none.
    port = await client.get(
        kind="InterfacePhysical",
        device__name__value=router_name,
        name__value=NEW_ROUTER_PORT,
        branch=branch,
        raise_when_missing=False,
    )
    if port is None or not port.connector.id:
        return None
    return await client.get(kind="DcimCable", id=port.connector.id, branch=branch)


async def disconnect(client: InfrahubClient, router_name: str) -> None:
    """Remove the cable and keep both ports free, as the demo does in the UI."""
    branch = FIREWALL_BRANCH
    cable = await cable_on(client, router_name)
    if cable is None:
        print(f"{branch}: no cable on {router_name} {NEW_ROUTER_PORT}")
        return
    await cable.delete()
    print(f"{branch}: {NEW_FIREWALL} no longer cabled to {router_name}")


async def fw_single(client: InfrahubClient) -> None:
    """new restricted firewall in lys, cabled to rtr-lys-01 only, with free ports for the second uplink"""
    await ensure_branch(client, FIREWALL_BRANCH)
    site = await client.get(kind="LocationSite", name__value="lys", branch=FIREWALL_BRANCH)
    firewall = await client.create(
        kind="SecurityFirewall",
        name=NEW_FIREWALL,
        criticality="restricted",
        status="active",
        location=site,
        branch=FIREWALL_BRANCH,
    )
    await firewall.save(allow_upsert=True)
    await connect(client, "eth1", "rtr-lys-01")
    # The ports of every later uplink exist already, so the demo only draws a cable in the UI.
    for router_name in ("rtr-par-02", "rtr-lys-02"):
        await ports(client, "eth2", router_name)
    print(f"{FIREWALL_BRANCH}: free ports ready: {NEW_FIREWALL} eth2, {NEW_ROUTER_PORT} on rtr-par-02 and rtr-lys-02")


async def fw_wrong_pair(client: InfrahubClient) -> None:
    """second uplink to rtr-par-02, a router of another pair"""
    await connect(client, "eth2", "rtr-par-02")


async def fw_fix(client: InfrahubClient) -> None:
    """second uplink moved to rtr-lys-02, the other router of its own pair"""
    await disconnect(client, "rtr-par-02")
    await connect(client, "eth2", "rtr-lys-02")


async def fw_planned(client: InfrahubClient) -> None:
    """the cable to rtr-lys-02 only planned: the design rule still counts it"""
    cable = await cable_on(client, "rtr-lys-02")
    if cable is None:
        raise SystemExit(f"{FIREWALL_BRANCH}: no cable on rtr-lys-02 {NEW_ROUTER_PORT}, run fw-fix first")
    cable.status.value = "planned"
    await cable.save()
    print(f"{FIREWALL_BRANCH}: the cable to rtr-lys-02 is planned")


async def attach(client: InfrahubClient, firewall_names: list[str]) -> None:
    await ensure_branch(client, APPLICATION_BRANCH)
    application = await client.get(kind="ServiceApplication", name__value=APPLICATION, branch=APPLICATION_BRANCH)
    firewalls: list[InfrahubNode] = [
        await client.get(kind="SecurityFirewall", name__value=name, branch=APPLICATION_BRANCH)
        for name in firewall_names
    ]
    # Replace the whole list of devices, so each beat sets one exact attachment and can run in any order.
    await application.devices.fetch()
    for peer in list(application.devices.peers):
        application.devices.remove(peer.id)
    for firewall in firewalls:
        application.devices.add(firewall)
    await application.save()
    print(f"{APPLICATION_BRANCH}: {APPLICATION} attached to {', '.join(firewall_names)}")


async def app_move(client: InfrahubClient) -> None:
    """payments-01 (restricted) moved to fw-par-p01 (prod)"""
    await attach(client, ["fw-par-p01"])


async def app_hurried(client: InfrahubClient) -> None:
    """payments-01 on fw-par-p01, with fw-par-r01 kept as well"""
    await attach(client, ["fw-par-r01", "fw-par-p01"])


async def app_fix(client: InfrahubClient) -> None:
    """payments-01 back on fw-par-r01 only"""
    await attach(client, ["fw-par-r01"])


async def propose(client: InfrahubClient) -> None:
    """open a proposed change for each demo branch that exists"""
    # Only for the branches that the beats created so far: a proposed change needs a source branch.
    branches = await client.branch.all()
    for branch, name in (
        (FIREWALL_BRANCH, "Add restricted firewall fw-lys-r02"),
        (APPLICATION_BRANCH, "Move payments-01"),
    ):
        if branch in branches:
            await open_proposed_change(client, branch, name)


async def retry(client: InfrahubClient) -> None:
    """run the checks of each proposed change again, like Retry all"""
    for branch in DEMO_BRANCHES:
        await retry_proposed_change_checks(client, branch)


async def merge(client: InfrahubClient) -> None:
    """merge the payments-01 proposed change: refused while a check fails"""
    # Only this branch: after app-fix it leaves main as seeded, where a merged fw-lys-r02 would stay after cleanup.
    await merge_proposed_change(client, APPLICATION_BRANCH)


async def cleanup(client: InfrahubClient) -> None:
    """delete the demo branches"""
    await delete_branches(client, list(DEMO_BRANCHES))


if __name__ == "__main__":
    run_beats(
        __doc__,
        {
            "fw-single": fw_single,
            "fw-wrong-pair": fw_wrong_pair,
            "fw-fix": fw_fix,
            "fw-planned": fw_planned,
            "app-move": app_move,
            "app-hurried": app_hurried,
            "app-fix": app_fix,
            "propose": propose,
            "retry": retry,
            "merge": merge,
            "cleanup": cleanup,
        },
    )
