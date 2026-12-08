"""Paths between two applications through the cables, with the status of every hop that has one."""

import argparse
import asyncio
from collections import defaultdict

from infrahub_sdk import InfrahubClient
from infrahub_sdk.node import InfrahubNode

from labkit.inventory import CABLE_PATH_EXCLUDED_NAMESPACES

# Devices and interfaces say "active", cables say "connected"; any other value (disabled, maintenance, planned) breaks the hop.
HEALTHY_STATUSES = {"active", "connected"}


async def statuses(client: InfrahubClient, hops_by_kind: dict[str, set[str]], branch: str) -> dict[str, str]:
    """One query per kind: Graph Traversal returns the hops without their attribute values."""
    result: dict[str, str] = {}
    for kind, ids in hops_by_kind.items():
        nodes: list[InfrahubNode] = await client.filters(kind=kind, ids=list(ids), branch=branch)
        for node in nodes:
            # Not every kind on a path has a status (an application has none): such a hop cannot break the path.
            status = getattr(node, "status", None)
            if status is not None and status.value:
                result[node.id] = status.value
    return result


async def main(source: str, destination: str, branch: str, depth: int) -> None:
    client = InfrahubClient()
    ends = [
        await client.get(kind="ServiceApplication", name__value=name, branch=branch) for name in (source, destination)
    ]
    # Without the Location namespace, the site replaces the firewall uplinks at both ends and hides the cables to check.
    # Shortest paths only (the default) is enough here: both planes are 14 hops long, so both paths come back.
    result = await client.traverse_paths(
        ends[0],
        ends[1],
        max_depth=depth,
        # A safety limit, well above the 2 paths of the lab.
        max_paths=20,
        excluded_namespaces=CABLE_PATH_EXCLUDED_NAMESPACES,
        branch=branch,
    )
    # The paths share many hops; grouping the ids by kind reads every status with one query per kind, not one per hop.
    hops_by_kind: dict[str, set[str]] = defaultdict(set)
    for path in result.paths:
        for hop in path.hops:
            hops_by_kind[hop.node.kind].add(hop.node.id)
    status_of = await statuses(client, hops_by_kind, branch)

    print(f"{source} to {destination} on {branch}: {result.count} path(s) within {depth} hops")
    for number, path in enumerate(result.paths, start=1):
        # The traversal does not see the statuses, so a path through a disabled interface is still returned: judge it here.
        broken = [
            hop.node.display_label for hop in path.hops if status_of.get(hop.node.id, "active") not in HEALTHY_STATUSES
        ]
        verdict = f"BROKEN at {', '.join(broken)}" if broken else "all hops active"
        print(f"\npath {number}: {path.depth} hops, {verdict}")
        for hop in path.hops:
            status = status_of.get(hop.node.id, "")
            marker = "  <-- " + status if status and status not in HEALTHY_STATUSES else ""
            print(f"  {hop.node.kind:<20} {hop.node.display_label}{marker}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default="webshop-01")
    parser.add_argument("--destination", default="crm-02")
    parser.add_argument("--branch", default="main")
    # A lab path is 14 hops: 15 objects, that is 2 applications, 2 firewalls, 2 routers, 3 cables and their 6 interfaces.
    parser.add_argument("--depth", type=int, default=16, help="max depth (default: 16)")
    args = parser.parse_args()
    asyncio.run(main(source=args.source, destination=args.destination, branch=args.branch, depth=args.depth))
