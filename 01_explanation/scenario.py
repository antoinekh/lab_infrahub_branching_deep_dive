"""Step 1 demo, one beat per call: a branch reads main frozen at branched_from, plus its own relationships."""

from infrahub_sdk import InfrahubClient

from labkit.beats import run_beats
from labkit.branches import delete_branches, ensure_branch
from labkit.graph import graph_size, read_graph

BRANCH = "demo-branching"
ROUTER = "rtr-par-01"
MAIN_DESCRIPTION = "core router of par, odd plane"
# The default name of branch_cost.py, left behind when it runs without --delete.
COST_BRANCH = "cost-demo"

# The diff is computed on demand: a proposed change, a rebase or a merge triggers it, and this mutation does it directly.
DIFF_UPDATE = """
mutation DiffUpdate($branch: String!) {
  DiffUpdate(data: {branch: $branch}, wait_until_completion: true) { ok }
}
"""
# A branch is one Branch node in Neo4j; its properties say from which branch and from which time it reads.
BRANCH_NODE = """
MATCH (b:Branch {name: $branch})
RETURN b.branched_from AS branched_from, b.origin_branch AS origin_branch, b.hierarchy_level AS level,
       [(b)-[r]-(peer) | type(r) + " -> " + labels(peer)[0]] AS relationships
"""
# Every relationship that the branch wrote carries its name: this counts what the branch added, by type.
BRANCH_RELATIONSHIPS = """
MATCH ()-[r {branch: $branch}]->()
RETURN type(r) AS relationship_type, count(*) AS count ORDER BY relationship_type
"""
# A diff tree hangs from two partner roots that share the tracking id of the branch; a merge or a delete freezes it.
DIFF_TREE = """
MATCH (root:DiffRoot) WHERE root.tracking_id IN ["branch." + $branch, "frozen." + $branch]
OPTIONAL MATCH (root)-[:DIFF_HAS_NODE|DIFF_HAS_ATTRIBUTE|DIFF_HAS_RELATIONSHIP|DIFF_HAS_ELEMENT|DIFF_HAS_PROPERTY|DIFF_HAS_CONFLICT*]->(part)
WITH coalesce(root.is_frozen, false) AS frozen, collect(DISTINCT root) + collect(DISTINCT part) AS diff_nodes
UNWIND diff_nodes AS diff_node
RETURN frozen, labels(diff_node)[0] AS label, count(*) AS count ORDER BY frozen, label
"""


def counts(rows: list[dict], key: str) -> str:
    return ", ".join(f"{row[key]} {row['count']}" for row in rows) or "none"


# branched_from is the time the branch reads main at: printed by each beat that depends on it.
async def show_branch(client: InfrahubClient) -> None:
    branch = await client.branch.get(BRANCH)
    print(f"{BRANCH}: branched_from {branch.branched_from}")


async def branch(client: InfrahubClient) -> None:
    """create the branch demo-branching"""
    await ensure_branch(client, BRANCH)
    await show_branch(client)


async def edit(client: InfrahubClient) -> None:
    """rtr-par-01 in maintenance, on the branch only"""
    await ensure_branch(client, BRANCH)
    router = await client.get(kind="DcimDevice", name__value=ROUTER, branch=BRANCH)
    # One attribute changed on the branch: Infrahub adds one relationship, it copies nothing.
    router.status.value = "maintenance"
    await router.save()
    print(f"{BRANCH}: {ROUTER} status maintenance")


async def main_moves(client: InfrahubClient) -> None:
    """a description set on main, after the branch was created"""
    # A change on main after branched_from: the branch does not see it until a rebase.
    router = await client.get(kind="DcimDevice", name__value=ROUTER, branch="main")
    router.description.value = MAIN_DESCRIPTION
    await router.save()
    print(f"main: {ROUTER} description {MAIN_DESCRIPTION!r}")


async def compare(client: InfrahubClient) -> None:
    """read rtr-par-01 on main and on the branch"""
    await show_branch(client)
    print(f"{'read on':<16} {'status':<12} description")
    for name in ("main", BRANCH):
        router = await client.get(kind="DcimDevice", name__value=ROUTER, branch=name)
        print(f"{name:<16} {router.status.value:<12} {router.description.value or '-'}")


async def diff(client: InfrahubClient) -> None:
    """compute and store the diff of the branch, as a proposed change, a rebase or a merge does"""
    await client.execute_graphql(query=DIFF_UPDATE, variables={"branch": BRANCH})
    print(f"{BRANCH}: diff updated")
    await footprint(client)


async def footprint(client: InfrahubClient) -> None:
    """what the branch adds to the graph: its Branch node, the relationships it wrote, its diff tree"""
    rows = await read_graph(BRANCH_NODE, branch=BRANCH)
    if rows:
        branch_node = rows[0]
        print(
            f"Branch node {BRANCH}: branched_from {branch_node['branched_from']}, "
            f"origin_branch {branch_node['origin_branch']}, hierarchy_level {branch_node['level']}"
        )
        print(f"  its relationships:  {', '.join(branch_node['relationships'])}")
    else:
        print(f"Branch node {BRANCH}: none")
    written = await read_graph(BRANCH_RELATIONSHIPS, branch=BRANCH)
    print(f"  relationships on {BRANCH}: {counts(written, 'relationship_type')}")
    tree = await read_graph(DIFF_TREE, branch=BRANCH)
    print(f"  diff tree:          {counts([row for row in tree if not row['frozen']], 'label')}")
    print(f"  frozen diff trees:  {counts([row for row in tree if row['frozen']], 'label')}")
    size = await graph_size()
    print(f"graph: {size.nodes:,} nodes, {size.relationships:,} relationships")


async def rebase(client: InfrahubClient) -> None:
    """rebase the branch: branched_from moves to now, the branch sees main again"""
    await client.branch.rebase(BRANCH)
    print(f"{BRANCH}: rebased")
    await compare(client)


async def merge(client: InfrahubClient) -> None:
    """merge the branch into main, without a proposed change: the latest branch value wins"""
    # A direct merge runs no check; step 2 merges through a proposed change instead.
    await client.branch.merge(BRANCH)
    print(f"{BRANCH}: merged into main")
    await compare(client)


async def cleanup(client: InfrahubClient) -> None:
    """delete the branches of this step, put rtr-par-01 on main back as seeded"""
    await delete_branches(client, [BRANCH, COST_BRANCH])
    # The merge and main-moves beats changed main itself, and deleting the branch does not undo that.
    router = await client.get(kind="DcimDevice", name__value=ROUTER, branch="main")
    if router.status.value != "active" or router.description.value:
        router.status.value = "active"
        router.description.value = None
        await router.save()
        print(f"main: {ROUTER} back to status active, no description")


if __name__ == "__main__":
    run_beats(
        __doc__,
        {
            "branch": branch,
            "edit": edit,
            "main-moves": main_moves,
            "compare": compare,
            "diff": diff,
            "footprint": footprint,
            "rebase": rebase,
            "merge": merge,
            "cleanup": cleanup,
        },
    )
