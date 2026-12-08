"""Create a branch and show what it costs in the graph: time, nodes and relationships. Optionally delete it and time that too."""

import argparse
import asyncio
import time

from infrahub_sdk import InfrahubClient

from labkit.graph import graph_size


async def main(name: str, delete: bool) -> None:
    client = InfrahubClient()
    # Counted in Neo4j before and after: the difference is what the branch itself adds to the graph.
    before = await graph_size()

    # The time seen by a client, including the flow that the task worker runs for the create.
    started = time.monotonic()
    await client.branch.create(branch_name=name, sync_with_git=False, wait_until_completion=True)
    created_in = time.monotonic() - started
    after = await graph_size()
    print(
        f"branch {name} created in {created_in:.1f} s: "
        f"{after.nodes - before.nodes:+d} node(s), {after.relationships - before.relationships:+d} relationship(s) "
        f"(graph before: {before.nodes:,} nodes, {before.relationships:,} relationships)"
    )

    # A delete is timed too, because it costs more than a create (see step 1).
    if delete:
        started = time.monotonic()
        await client.branch.delete(name)
        deleted_in = time.monotonic() - started
        final = await graph_size()
        print(
            f"branch {name} deleted in {deleted_in:.1f} s: "
            f"{final.nodes - after.nodes:+d} node(s), {final.relationships - after.relationships:+d} relationship(s)"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="cost-demo", help="branch name (default: cost-demo)")
    parser.add_argument("--delete", action="store_true", help="delete the branch afterwards, and time the delete")
    args = parser.parse_args()
    asyncio.run(main(name=args.name, delete=args.delete))
