# 01 Setup

Start Infrahub 1.12.3, load the OpsMill schema library and a small lab extension, and seed a backbone of router pairs, firewalls and applications.

## The idea

Infrahub ships with no network model. The [schema library](https://github.com/opsmill/schema-library) gives a maintained starting point, and the lab uses it as shipped:

| Library file | What the lab uses from it |
| --- | --- |
| `base/dcim.yml` | `DcimDevice` for the routers, `InterfacePhysical`, the generics `DcimGenericDevice` and `DcimPhysicalDevice` |
| `base/location.yml`, `extensions/location_site` | `LocationSite`: every physical device must have a location |
| `extensions/cable` | `DcimCable`, which connects two `InterfacePhysical` endpoints |
| `base/ipam.yml`, `base/organization.yml` | Required by `dcim.yml`, not used by the seed |

The library has no firewall role and no application, so [`schemas/lab.yml`](schemas/lab.yml) adds two kinds:

- `SecurityFirewall` inherits `DcimGenericDevice` and `DcimPhysicalDevice`, so it gets a name, interfaces, cables and a location like any library device. It adds a required `criticality` (`non_prod`, `prod`, `restricted`) and a `status` (`active`, `maintenance`).
- `ServiceApplication` has a `name`, a `criticality`, a `service_ip` and a `devices` relationship to `DcimGenericDevice`. The peer is the generic on purpose: an application attached directly to a router is exactly the bypass that the criticality check must catch.

The service IP is an `IPHost` attribute, not an IPAM object: Graph Traversal leaves the IP namespaces out by default, and the application must stay one hop from its firewall.

## Commands

### Start the stack

```bash
make up
make info
```

- `make up` runs `WEB_CONCURRENCY=1 INFRAHUB_TASK_WORKER_REPLICAS=2 docker compose -p infrahub-talk up -d --wait`, then `issue_solution/preflight.sh`.
- `WEB_CONCURRENCY=1` sizes the stack for a laptop: 1 API worker instead of 4. `INFRAHUB_TASK_WORKER_REPLICAS=2` keeps the 2 task workers of the release file: a flow run that hangs then blocks one worker, not every flow (see [issue_solution](../issue_solution/README.md)). `make up` sets both on every start; set them too when you start the stack by hand: compose reads them each time, and without them the override keeps 2 task workers but the server goes back to 4 API workers. Use the defaults for a measurement.
- `make preflight` checks that the task workers take flows. `make up` runs it; run it again before a demo.
- UI: `http://localhost:8000` (`admin` / `infrahub`). Neo4j Browser: `http://localhost:7474` (`neo4j` / `admin`). Gitea: `http://localhost:3000` (`lab` / `labpassword1`, created in step 2).
- `make info` runs `infrahubctl info`, which must print `Infrahub Version: 1.12.3` and a green connection status.

### Load the schemas

```bash
make load_schema
```

It runs `infrahubctl schema load` once, on the library base, the `location_site` and `cable` extensions and `lab.yml`. One call loads the 7 files together, so the generics and their nodes arrive in one schema update. `--wait 60` waits until every worker has the new schema.

### Seed the data

```bash
make seed
```

It prints `sites=3 routers=6 firewalls=9 applications=18 cables=25`. The script saves every object with `allow_upsert=True`, so you can run it again after a failure: the counts stay the same. `make seed SITES=N` grows the backbone (the chain of sites goes on: `bdx`, `lil`, `nte`, ...), `BRANCH=` seeds on a branch.

## Demo flow

1. Open **Network Device**, then `rtr-par-01`: the role `core`, the site `par`, the interfaces.
2. Open **Firewall**, then `fw-par-r01`: criticality `restricted`, two interfaces, each with a cable to one router of the pair, and two applications.
3. Open **Application**, then `payments-01`: its service IP and its device `fw-par-r01`.
4. Open **Object Management**, **Schemas**, then the **Graph** view, and find `SecurityFirewall`: its inherited relationships (`interfaces`, `location`) are where the traversal of steps 3 and 4 will walk.

## What it proves, where it stops

- **A shared model is a fast start.** Seven library files and 100 lines of YAML give a working model with interfaces, cables and sites.
- **The library is a starting point, not a design.** Every relationship you inherit is a path for Graph Traversal. `DcimPhysicalDevice.location` is required, so every device of a site is 3 hops from every other through the site: step 3 shows what that does to a dependency question.

<details>
<summary><h2>Tips</h2></summary>

- **Extend a library node without editing the library.** The `extensions:` block of a schema file adds attributes or relationships to an existing kind: `lab.yml` adds `applications` to `DcimDevice` this way, so the vendored files stay as OpsMill ships them and can be updated.
- **A relationship needs the same `identifier` on both sides.** `ServiceApplication.devices`, `SecurityFirewall.applications` and the extension on `DcimDevice` all use `service_application__device`: that is what makes them one relationship seen from three kinds.

  ![One identifier, three declarations in the schema, one Relationship node per link in the graph](images/relationship-identifier.svg)

  In Neo4j, each link is one `Relationship` node named after the identifier, with one `IS_RELATED` relationship from each side:

  ```cypher
  MATCH (app:ServiceApplication)-[e1:IS_RELATED]->(r:Relationship {name: "service_application__device"})<-[e2:IS_RELATED]-(device)
  WHERE all(e IN [e1, e2] WHERE e.branch = "main" AND e.status = "active" AND e.to IS NULL)
  MATCH (app)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[:HAS_VALUE]->(a)
  MATCH (device)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[:HAS_VALUE]->(d)
  RETURN a.value AS application, r.name AS link, d.value AS device, device.kind AS device_kind
  ORDER BY device, application LIMIT 6
  ```

  ```text
  application     link                           device         device_kind
  "sandbox-02"    "service_application__device"  "fw-lys-np01"  "SecurityFirewall"
  "staging-02"    "service_application__device"  "fw-lys-np01"  "SecurityFirewall"
  "crm-02"        "service_application__device"  "fw-lys-p01"   "SecurityFirewall"
  "webshop-02"    "service_application__device"  "fw-lys-p01"   "SecurityFirewall"
  "cardvault-02"  "service_application__device"  "fw-lys-r01"   "SecurityFirewall"
  "payments-02"   "service_application__device"  "fw-lys-r01"   "SecurityFirewall"
  ```

  And the count, which shows that no second copy exists on the firewall side:

  ```cypher
  MATCH (r:Relationship {name: "service_application__device"})
  RETURN count(r) AS links, sum(COUNT { (r)<-[:IS_RELATED]-() }) AS relationships
  ```

  ```text
  links  relationships
  18     36
  ```

  18 applications, each attached to one firewall: 18 links, 2 relationships each. No application is attached to a router: the criticality check fails if one is.
- **Make the seed idempotent with upsert.** Run `seed.py` twice and you still get one `rtr-par-01`, not two: an upsert updates the object when it exists and creates it when it does not. `node.save(allow_upsert=True)` sends a `<Kind>Upsert` mutation with the fields of the object and no `id`. The server tries to create the object; when an object with the same human-friendly ID (HFID) values already exists, it updates that object instead. The HFID is the key: `name__value` for devices, firewalls, applications and sites, `device__name__value` + `name__value` for an interface, `label__value` for a cable. Give every seeded kind an HFID that is unique and stable: without one, each run creates new objects; with one that is not unique enough (`name__value` alone for interfaces), the `eth1` of one firewall would match the `eth1` of another, and the upsert would silently move it.
- **One schema load, many files.** Pass all the directories and files to one `infrahubctl schema load`: the generics and the nodes that inherit them must arrive together.
- **Choose the branch in the SDK.** Per call: `client.get(..., branch="maint-rtr-par-01")` (`branch_name=` on `execute_graphql`). Per client: `InfrahubClient(config=Config(default_branch="maint-rtr-par-01"))`, for every call that does not give its own branch; `seed.py --branch` works this way. Per environment: `INFRAHUB_DEFAULT_BRANCH`. With none of them, calls go to `main`. `InfrahubClient(default_branch=...)` fails with a `TypeError`: the client takes only `address` and `config`.
- **Check the result in GraphQL.** Every kind gets a query with a `count`:

  ```bash
  curl -s -H 'Content-Type: application/json' localhost:8000/graphql \
    -d '{"query": "{ SecurityFirewall { count } ServiceApplication { count } DcimCable { count } }"}'
  ```

  ![The count query in the GraphQL Sandbox: 9 firewalls, 18 applications, 25 cables](images/02-graphql-counts.png)

- **Look at the graph itself in Cypher.** Open the Neo4j Browser (`http://localhost:7474`, `neo4j` / `admin`) or run `make cypher`. An object is one node, each attribute is an `Attribute` node with a `HAS_VALUE` relationship to its value, and each link goes through a `Relationship` node named after its identifier. Every relationship carries `branch`, `status`, `from` and `to`, so a plain read must say which branch and which time it wants:

  ```cypher
  MATCH (d:DcimDevice)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[:HAS_VALUE]->(:AttributeValue {value: "rtr-par-01"})
  MATCH (d)-[:HAS_ATTRIBUTE]->(a:Attribute)-[v:HAS_VALUE {branch: "main", status: "active"}]->(value)
  WHERE v.to IS NULL
  RETURN a.name AS attribute, value.value AS value, v.from AS since
  ORDER BY attribute
  ```

  ![The attributes of rtr-par-01 in Neo4j Browser](images/01-cypher-device-attributes.png)

  `rtr-par-01` is 1 node, 9 attributes (`name`, `role`, `status`, `display_label`, `human_friendly_id`, ...) and 6 links (5 interfaces and its site). The Cypher queries of this lab read `main` as it is now, and only read: on a branch, Infrahub combines the relationships of `main` before `branched_from` with the relationships of the branch and keeps the newest one, which GraphQL does for you ([step 1](../01_explanation/README.md) shows it on a branch). Never write to Neo4j directly.

</details>
