# 03 Dependencies

`rtr-par-01` goes into maintenance tonight. Which applications are touched? Graph Traversal answers from the source of truth, on the branch that holds the change, but its answer is **exposure**, not impact, and with the library model it first takes a shortcut that carries no traffic.

## The idea

### Exposure is not impact

![rtr-par-01 in maintenance: 6 applications exposed, 0 impacted; both routers in maintenance: 6 impacted](images/exposure-vs-impact.svg)

Dependencies mode lists every application connected to the router within a depth: the owners to notify, the applications to watch. It does not know that every firewall has a second uplink, so it cannot say what breaks. The dual-homing rule of step 2 is what turns "6 exposed" into "0 impacted"; a rule that reads the state (the `application_isolation` check, or `impact.py`) is what says it.

### The site route

![Two routes from rtr-par-01 to payments-01: the cable route, 5 hops, and the site route, 3 hops](images/site-route.svg)

The library requires a `location` on every physical device, and the traversal planner walks every relationship in both directions. So every device of a site is 3 hops from every other through the site, and that route is shorter than the cable route (5 hops). With "Shortest paths only" on, the default, Dependencies mode answers with the site route.

| Mode | Can it leave the site out? | GraphQL | Python SDK | UI |
| --- | --- | --- | --- | --- |
| Dependencies (`InfrahubReachableNodes`) | No | no filter: source, target kinds, depth, max results, max paths and shortest only | `reachable_nodes`: no filter argument | no filter |
| Path (`InfrahubPathTraversal`) | Yes | `excluded_namespaces`, `excluded_kinds`, `included_kinds`, `kind_filter`, `relationship_filter` | `traverse_paths`: the same 5 arguments | "Kinds to include", "Kinds to exclude", right-click "Exclude kind"; no namespace field |

> [!NOTE]
> Dependencies mode does not support exclusions for now (Infrahub 1.12.3). The server is almost ready: the Dependencies query uses the same planner and reads the same filters as Path mode, but its GraphQL input does not declare them, so they are always empty. Feature request [opsmill/infrahub#11940](https://github.com/opsmill/infrahub/issues/11940) asks to add them to GraphQL, the SDK and the UI.

Removing `devices` from `LocationHosting` would not help: the planner also walks `location` backward. So the lab keeps the library as shipped, shows the shortcut, and uses Path mode with the `Location` namespace excluded wherever the answer must follow the cables (the checks and `impact.py`).

## Commands

```bash
make dependencies BEAT=maint-01        # branch maint-rtr-par-01: rtr-par-01 in maintenance
make impact BRANCH=maint-rtr-par-01
make dependencies BEAT=maint-02        # rtr-par-02 in maintenance too
make impact BRANCH=maint-rtr-par-01
make dependencies BEAT=propose         # proposed change: application_isolation fails
make dependencies BEAT=cleanup
```

`impact.py` asks Dependencies mode for the candidates, then Path mode (site excluded) for the cable path to each one, then applies the state rule of the `application_isolation` check (`is_reachable` in [`labkit/inventory.py`](../labkit/inventory.py), the same code as the check):

```text
rtr-par-01 on maint-rtr-par-01, status maintenance
  reachable cardvault-01  restricted rtr-par-01 > et-0/0/12 > fw-par-r01--rtr-par-01 > eth1 > fw-par-r01 > cardvault-01
  reachable crm-01        prod       rtr-par-01 > et-0/0/11 > fw-par-p01--rtr-par-01 > eth1 > fw-par-p01 > crm-01
  reachable payments-01   restricted rtr-par-01 > et-0/0/12 > fw-par-r01--rtr-par-01 > eth1 > fw-par-r01 > payments-01
  reachable sandbox-01    non_prod   rtr-par-01 > et-0/0/10 > fw-par-np01--rtr-par-01 > eth1 > fw-par-np01 > sandbox-01
  reachable staging-01    non_prod   rtr-par-01 > et-0/0/10 > fw-par-np01--rtr-par-01 > eth1 > fw-par-np01 > staging-01
  reachable webshop-01    prod       rtr-par-01 > et-0/0/11 > fw-par-p01--rtr-par-01 > eth1 > fw-par-p01 > webshop-01
exposed: 6, impacted: 0 (depth 5, site route excluded)
```

After `maint-02`, the same 6 applications show `IMPACTED`, and the last line reads `exposed: 6, impacted: 6`.

## Demo flow

1. **The change, on a branch.** Create the branch `maint-rtr-par-01` and set `rtr-par-01` to `maintenance` (`maint-01`). `main` still says `active`.
2. **Dependencies mode.** Object Management, Path Traversal, Dependencies; source `rtr-par-01`, target kind Application, depth 5, on the branch. 6 applications, each through the site `par`, 3 hops. The question has an answer in under a second, but look at the route: no cable in it.

   ![Dependencies mode: 6 applications, all through the site par](images/01-dependencies-site-route.png)

3. **Every path.** Untick "Shortest paths only" in the search options: 12 paths, the 6 site routes and the 6 cable routes.

   ![Shortest paths only off: the site routes and the cable routes](images/02-dependencies-all-paths.png)

4. **The cable route only.** Path mode from `rtr-par-01` to `payments-01`, with `LocationSite` in the excluded kinds: one path, 5 hops, through `et-0/0/12`, the cable and `eth1`.

   ![Path mode with LocationSite excluded: the cable route](images/03-path-cable-route.png)

5. **Exposure against impact.** Run `impact.py`: 6 exposed, 0 impacted. Every firewall keeps its uplink to `rtr-par-02`.
6. **The second router.** Set `rtr-par-02` to `maintenance` on the same branch (`maint-02`): 6 impacted. Open the proposed change: `application_isolation` fails and names the 6 applications, so this maintenance plan cannot be merged.

   ![The isolation check fails for the 6 par applications](images/04-isolation-failed.png)

## What it proves, where it stops

- **The question has an answer in the data.** Under a second, on the planned state of the change, before the merge: the list for the change board comes from the source of truth, not from memory.
- **Exposure, not impact.** Graph Traversal does not know the redundancy design. Impact needs a rule that knows it, and here that rule is one short function shared by a check and a script.
- **Relationships, not meaning.** The site is a relationship, so it is a route. The schema decides the answer: model what the question needs, and check what the model adds on its own.
- **Relationships, not values.** A router in `maintenance` is still a hop. Only a script or a check that reads the status of each hop sees the difference.
- **Dependencies mode cannot filter yet** (1.12.3). Path mode can; a script can combine the two.

<details>
<summary><h2>Timings</h2></summary>

Observed on a WSL2 laptop, lab sizing. Plain observations, not a benchmark.

| Step | Time |
| --- | --- |
| Dependencies mode, depth 5, shortest paths only (UI) | under 1 s |
| Dependencies mode, depth 5, every path, 12 paths (UI) | 0.8 s |
| Path mode, router to application, depth 5 (UI) | under 1 s |
| `application_isolation` in the proposed change | 9 s |
| First traversal query after a restart or on a new branch | up to 25 s |

</details>

<details>
<summary><h2>Tips</h2></summary>

- **Share a traversal as a link.** The Path Traversal page keeps its query in the URL. For example `/path-traversal?branch=maint-rtr-par-01&mode=dependencies&source=<router id>&targetKinds=ServiceApplication&depth=5&shortestPathsOnly=false` opens and runs the query. Path mode takes `source`, `destination`, `depth`, `maxPaths`, `kindFilter`, `excludedKinds` and `shortestPathsOnly`.
- **The defaults stay excluded.** `excluded_namespaces=["Location"]` is added to the default exclusions (`Core`, `Internal`, `Builtin`, `Lineage`, `Profile`, `Template`, and the IP namespace kind); it does not replace them.
- **SDK calls.** `client.reachable_nodes(source, ["ServiceApplication"], max_depth=5, branch=...)` and `client.traverse_paths(source, destination, max_depth=5, excluded_namespaces=["Location"], shortest_paths_only=False, branch=...)`. Both accept an object or an id, and `at=` for a past state.
- **The same question in GraphQL**, on any branch (`/graphql/maint-rtr-par-01`):

  ```graphql
  query Exposure($source: String!) {
    InfrahubReachableNodes(data: {source_id: $source, target_kinds: ["ServiceApplication"], max_depth: 5, max_results: 200}) {
      count
      dependencies {
        depth
        node { display_label }
        path { hops { node { kind display_label } } }
      }
    }
  }
  ```

  ![InfrahubReachableNodes in the GraphQL Sandbox: 6 applications, the first one through the site par](images/06-graphql-reachable-nodes.png)

- **The cable route in Cypher.** In Neo4j (see the Tips of [00_setup](../00_setup/README.md)), the route router > interface > cable > interface > firewall > application is a fixed pattern: each link is a `Relationship` node named after its identifier, with an `IS_RELATED` relationship from each side. The site cannot take a shortcut, because the pattern does not include it:

  ```cypher
  MATCH (rtr:DcimDevice)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[:HAS_VALUE]->(:AttributeValue {value: "rtr-par-01"})
  MATCH p = (rtr)-[:IS_RELATED]->(:Relationship {name: "device__interface"})<-[:IS_RELATED]-(:InterfacePhysical)
        -[:IS_RELATED]->(:Relationship {name: "connector__endpoint"})<-[:IS_RELATED]-(:DcimCable)
        -[:IS_RELATED]->(:Relationship {name: "connector__endpoint"})<-[:IS_RELATED]-(:InterfacePhysical)
        -[:IS_RELATED]->(:Relationship {name: "device__interface"})<-[:IS_RELATED]-(fw:SecurityFirewall)
        -[:IS_RELATED]->(:Relationship {name: "service_application__device"})<-[:IS_RELATED]-(app:ServiceApplication)
  WHERE all(e IN relationships(p) WHERE e.branch = "main" AND e.status = "active" AND e.to IS NULL)
  MATCH (fw)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[f:HAS_VALUE {branch: "main"}]->(fw_name)
  MATCH (app)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[a:HAS_VALUE {branch: "main"}]->(app_name)
  WHERE f.to IS NULL AND a.to IS NULL
  RETURN app_name.value AS application, fw_name.value AS firewall
  ORDER BY application
  ```

  ![The cable route in Neo4j Browser: 6 applications, each with its firewall](images/05-cypher-cable-route.png)

  The same 6 applications as Dependencies mode, each with its firewall. It reads `main` only: the maintenance branch needs the branch logic that GraphQL applies (see the 00_setup tip).

- **Answers stop at 200 objects** (`max_results`) and 5,000 paths (`max_paths`). For a larger blast radius, use plain GraphQL.
- **Depth is the cost.** Set the depth to the length of the path the schema models (5 here: router, interface, cable, interface, firewall, application). On this lab, Dependencies mode from `rtr-par-01` toward the firewalls at depth 8 did not return within 60 s.
- **Check a deep answer with Path mode.** From `rtr-par-01`, Dependencies mode returned the same 6 `par` applications at depth 5, 7 and 9, while Path mode finds `crm-02` in `lys` in 9 hops through `rtr-lys-01`, and a larger `max_paths` did not change it. The Dependencies answer comes from one fixed-depth query per depth with a cap between hops; when the answer must be complete across the backbone, confirm it with Path mode for the objects you expect. For the same reason, the criticality check of step 2 takes its candidate routers from the inventory, not from Dependencies mode.

</details>

## Cleanup

```bash
make dependencies BEAT=cleanup
```
