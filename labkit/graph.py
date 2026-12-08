"""Read-only Cypher on the lab graph, with the credentials that the Infrahub containers use."""

import os
from dataclasses import dataclass
from typing import Any

from neo4j import AsyncGraphDatabase


@dataclass(frozen=True)
class GraphSize:
    nodes: int
    relationships: int


async def read_graph(query: str, **parameters: Any) -> list[dict[str, Any]]:
    uri = f"{os.environ['INFRAHUB_DB_PROTOCOL']}://{os.environ['INFRAHUB_DB_ADDRESS']}:{os.environ['INFRAHUB_DB_PORT']}"
    auth = (os.environ["INFRAHUB_DB_USERNAME"], os.environ["INFRAHUB_DB_PASSWORD"])
    # A pattern may name a relationship type that the graph does not hold yet, such as a diff conflict: not an error here.
    async with AsyncGraphDatabase.driver(uri, auth=auth, notifications_min_severity="OFF") as driver:
        records, _, _ = await driver.execute_query(query, parameters_=parameters)
    return [record.data() for record in records]


async def graph_size() -> GraphSize:
    nodes = await read_graph("MATCH (n) RETURN count(n) AS count")
    relationships = await read_graph("MATCH ()-[r]->() RETURN count(r) AS count")
    return GraphSize(nodes=nodes[0]["count"], relationships=relationships[0]["count"])
