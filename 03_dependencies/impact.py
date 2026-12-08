"""Applications behind a router: exposed (connected through the cables) and impacted (no working path tonight)."""

import argparse
import asyncio

from infrahub_sdk import InfrahubClient

from labkit.inventory import CABLE_PATH_EXCLUDED_NAMESPACES, is_reachable, parse_inventory
from labkit.queries import INVENTORY_QUERY


async def main(router_name: str, branch: str, depth: int) -> None:
    client = InfrahubClient()
    router = await client.get(kind="DcimDevice", name__value=router_name, branch=branch)
    # Dependencies mode has no exclusion input, so its answer includes the site route: use it only to list the candidates.
    # max_results is the maximum (200), because the default (50) can leave out applications in a larger seed.
    candidates = await client.reachable_nodes(
        router, ["ServiceApplication"], max_depth=depth, max_results=200, branch=branch
    )
    # The traversal reads the graph only, not the status of the devices and cables; this query reads the state for the rule below.
    data = await client.execute_graphql(query=INVENTORY_QUERY.read_text(), branch_name=branch)
    inventory = parse_inventory(data)
    applications = {application.id: application for application in inventory.applications}

    print(f"{router_name} on {branch}, status {router.status.value}")
    exposed = impacted = 0
    # Dependencies mode returns one entry per path, so the set keeps each application once.
    for application_id in sorted({d.node.id for d in candidates.dependencies}, key=lambda i: applications[i].name):
        application = applications[application_id]
        # The data is excluded here: the "Location" namespace removes the site, so only the cable paths are left.
        result = await client.traverse_paths(
            router, application_id, max_depth=depth, excluded_namespaces=CABLE_PATH_EXCLUDED_NAMESPACES, branch=branch
        )
        if not result.paths:
            # The application shares only the site with the router, not a cable: it is not exposed.
            continue
        exposed += 1
        state = "reachable"
        # A cable path says "exposed"; only the state of tonight (status, cable) says "impacted".
        if not is_reachable(application, inventory):
            impacted += 1
            state = "IMPACTED"
        hops = " > ".join(hop.node.display_label for hop in result.paths[0].hops)
        print(f"  {state:<9} {application.name:<13} {application.criticality.value:<10} {hops}")
    print(f"exposed: {exposed}, impacted: {impacted} (depth {depth}, site route excluded)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("router", help="router name, for example rtr-par-01")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--depth", type=int, default=5, help="max depth (default: 5, router to application)")
    args = parser.parse_args()
    asyncio.run(main(router_name=args.router, branch=args.branch, depth=args.depth))
