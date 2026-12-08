# 04 Traversal

`webshop-01` in `par` cannot reach `crm-02` in `lys`. What is between them? Path mode draws every path between two objects, on any branch, without a query written in advance; but it draws them the same way whether a link is up or disabled.

## The idea

![The two paths between webshop-01 and crm-02, one per backbone plane; the odd link is disabled on the incident branch](images/app-to-app.svg)

Between two applications of two sites, a path crosses a firewall, its uplink, a router, the backbone link, a router, an uplink and a firewall: 14 hops, because every cable is an object between two interfaces. The lab has two shortest paths, one per backbone plane.

Path mode searches from both ends at once and joins in the middle, so a 14-hop path between two given objects is cheap, where Dependencies mode would have to expand everything within 14 hops. Like the rest of Graph Traversal, it follows relationships and ignores attribute values: an interface `disabled` is still a hop. To find the break, read the status of each hop of the answer.

> [!NOTE]
> Path mode does not show or filter the status of a hop for now (Infrahub 1.12.3). In the web UI, each hop shows its name and kind only: on `incident-par-lys`, `et-0/0/1` and `et-0/0/2` look the same as the active interfaces, and no search option can find or skip a `disabled` hop, because "Kinds to exclude" takes kinds, not values. GraphQL and the SDK have the same limit: no Path mode input filters on an attribute value. `paths.py` has no problem with it: it takes the hop ids from Path mode, reads `status` with one query per kind, and marks every hop that is not `active` or `connected`.

## Commands

```bash
make paths                                    # main: webshop-01 to crm-02, depth 16
make traversal BEAT=incident                  # branch incident-par-lys: the odd par-lys link disabled
make paths BRANCH=incident-par-lys
make paths SOURCE=payments-01 DESTINATION=payments-02 BRANCH=incident-par-lys
make traversal BEAT=cleanup
```

`paths.py` asks Path mode for the paths (site excluded), then reads the status of every hop with one query per kind, and marks the hops that are not `active` or `connected`:

```text
webshop-01 to crm-02 on incident-par-lys: 2 path(s) within 16 hops

path 1: 14 hops, BROKEN at et-0/0/1, et-0/0/2
  ServiceApplication   webshop-01
  SecurityFirewall     fw-par-p01
  InterfacePhysical    eth1
  DcimCable            fw-par-p01--rtr-par-01
  InterfacePhysical    et-0/0/11
  DcimDevice           rtr-par-01
  InterfacePhysical    et-0/0/1  <-- disabled
  DcimCable            rtr-par-01--rtr-lys-01
  InterfacePhysical    et-0/0/2  <-- disabled
  DcimDevice           rtr-lys-01
  InterfacePhysical    et-0/0/11
  DcimCable            fw-lys-p01--rtr-lys-01
  InterfacePhysical    eth1
  SecurityFirewall     fw-lys-p01
  ServiceApplication   crm-02

path 2: 14 hops, all hops active
  ...
```

## Demo flow

1. **Analysis on `main`.** Object Management, Path Traversal, Path. Source Application `webshop-01`, destination Application `crm-02`. In the search options: max depth 16, excluded kind `LocationSite`. 2 paths of 14 hops, one per plane: the "how are these two connected" question, answered from the source of truth.
2. **The incident.** Create the branch `incident-par-lys` and set both interfaces of the cable `rtr-par-01--rtr-lys-01` to `disabled` (`incident`), as an operator would record it.
3. **Same question on the branch.** Switch the branch selector to `incident-par-lys` and run the same search: the same 2 paths. Path 1 still goes through the disabled link.

   ![Path mode on the incident branch: the same 2 paths, path 1 through the disabled odd link](images/01-path-mode-incident.png)

4. **Find the break.** Run `paths.py --branch incident-par-lys`: path 1 is broken at `et-0/0/1` and `et-0/0/2`, path 2 is intact. The communication should still work over the even plane; if it does not, the problem is not in the source of truth.
5. **Without the exclusion.** Run the search again with no excluded kind: 2 paths of 10 hops, `webshop-01 > fw-par-p01 > par > rtr-par-01 > ... > rtr-lys-01 > lys > fw-lys-p01 > crm-02`. The site replaces the firewall uplinks at both ends, so the answer skips exactly the cables you want to check. The schema decides the answer.

## What it proves, where it stops

- **The path is found, not written.** Source, destination, depth: Infrahub finds the routes from the schema, on any branch and at any time (`at=`). With NetBox, the same question needs a query written for the exact chain of tables.
- **Path mode scales with the length, not the size.** It searches from both ends and keeps each object once at its shortest distance, so a 14-hop question between two given objects answers in seconds.
- **Relationships, not values.** A disabled link is still a path. Reading the status of each hop is your job, in a script or a check.
- **Shortest is not every.** By default Path mode returns the shortest paths only. A longer path through a weaker firewall is exactly what the criticality check of step 2 must see, so the check asks for every path.

<details>
<summary><h2>Timings</h2></summary>

Observed on a WSL2 laptop, lab sizing. Plain observations, not a benchmark.

| Step | Time |
| --- | --- |
| Path mode, `webshop-01` to `crm-02`, depth 16, shortest paths only (UI) | 2.4 s |
| `paths.py`, Path query plus the status of every hop | a few seconds |

</details>

<details>
<summary><h2>Tips</h2></summary>

- **Adapt the limits and the filters to your scale.** The values of this lab fit 3 sites. On a real network, set them for each question:
  - **Depth.** `max_depth` (default 5, at most 30) must cover your longest real path, and no more: each extra hop makes the search wider. The lab paths are 14 hops, so `paths.py` asks for 16.
  - **Counts.** Path mode returns at most `max_paths` paths (default 10, at most 100). Dependencies mode stops at `max_results` targets (default 50, at most 200) and `max_paths` paths (default 500, at most 5,000). A limit that is reached cuts the answer without an error: raise it, or split the question (one site, or one target kind, at a time). See also "Truncation" below.
  - **Filters in and out.** The larger the graph, the more shared objects (a site, a platform) make shortcuts and widen the search. Take out what is not a dependency (`excluded_namespaces`, `excluded_kinds`), or keep only what is (`kind_filter`, `relationship_filter`). A tight filter makes the answer right and fast. Dependencies mode has no filter in 1.12.3 ([#11940](https://github.com/opsmill/infrahub/issues/11940)).
  - **Timeouts.** The server stops each Path mode query after 30 s (`INFRAHUB_DB_PATH_TRAVERSAL_QUERY_TIMEOUT`) and each Dependencies mode query after 75 s (`INFRAHUB_DB_REACHABLE_NODES_QUERY_TIMEOUT`). In a check, the SDK timeout of each call (`INFRAHUB_TIMEOUT`, 300 s in this lab) and the `timeout` of the check also apply. A search that is too wide can also fail with "Java heap space" ([#11227](https://github.com/opsmill/infrahub/issues/11227)): lower the depth or tighten the filters before you add memory.
- **Exclude a namespace or a kind.** In the UI, the excluded kinds are in the search options (and in the URL as `excludedKinds`). In GraphQL and the SDK, `excluded_namespaces` also exists: `["Location"]` removes every location kind at once.
- **Follow only the relationships you mean.** `relationship_filter` takes relationship identifiers. `["service_application__device", "device__interface", "connector__endpoint"]` (application to device, device to interface, interface to cable) gives the same 2 paths of 14 hops as the site exclusion, and it is the strictest way to say "physical path only".
- **Keep the kinds you mean.** `kind_filter` restricts the intermediate kinds (the destination is always allowed).
- **Truncation.** With `shortest_paths_only=False`, Path mode lists every path without a loop and stops when a half-search grows past 10,000 half-paths: the answer then sets `truncated_at_depth`. It also stops at `max_paths` (10 by default, 100 at most) **without** setting it. A check must treat both as a failure, as `application_criticality` does.
- **The same question in GraphQL**, on any branch:

  ```graphql
  query Paths($source: String!, $destination: String!) {
    InfrahubPathTraversal(data: {source_id: $source, destination_id: $destination, max_depth: 16, excluded_namespaces: ["Location"]}) {
      count
      truncated_at_depth
      paths { depth hops { node { kind display_label } relationship { from_rel to_rel } } }
    }
  }
  ```

  ![InfrahubPathTraversal in the GraphQL Sandbox: 2 paths of 14 hops, not truncated](images/03-graphql-path-traversal.png)

- **The same paths in Cypher.** Neo4j finds them with `allShortestPaths` over `IS_RELATED` relationships. One Infrahub hop is two Neo4j relationships (object, `Relationship` node, object), so 14 hops are 28 relationships; `none(... n:LocationGeneric)` plays the role of `excluded_namespaces: ["Location"]`:

  ```cypher
  MATCH (src:ServiceApplication)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[:HAS_VALUE]->(:AttributeValue {value: "webshop-01"})
  MATCH (dst:ServiceApplication)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[:HAS_VALUE]->(:AttributeValue {value: "crm-02"})
  MATCH p = allShortestPaths((src)-[:IS_RELATED*..32]-(dst))
  WHERE none(n IN nodes(p) WHERE n:LocationGeneric)
    AND all(e IN relationships(p) WHERE e.branch = "main" AND e.status = "active" AND e.to IS NULL)
  RETURN length(p) / 2 AS hops,
         [n IN nodes(p) WHERE n:Node | head([(n)-[:HAS_ATTRIBUTE]->(:Attribute {name: "display_label"})-[:HAS_VALUE]->(v) | v.value])] AS path
  ```

  ![allShortestPaths in Neo4j Browser: the same 2 paths of 14 hops](images/02-cypher-shortest-paths.png)

  The same 2 paths of 14 hops as Path mode, one through `rtr-par-01` and `rtr-lys-01`, one through the `-02` routers. Like Path mode, it does not read the `status` of the interfaces. It reads `main` only: on `incident-par-lys`, use GraphQL or `paths.py`.

- **A past state.** Add `?at=2026-11-26T10:00:00Z` to the GraphQL endpoint, or `at=` to the SDK call, to ask how two objects were connected before a change.

</details>

## Cleanup

```bash
make traversal BEAT=cleanup
```
