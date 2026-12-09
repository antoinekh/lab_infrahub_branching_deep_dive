# 01 Branching

How a branch works in Infrahub, on the lab data: how an object is stored, what a branch adds to the graph, how a read on a branch picks its data, and what a rebase and a merge change. Steps 2 to 4 all run on branches: this step is the model behind them.

## The idea

### An object is many nodes

![A textbook property graph of the lab: one node per object with its values as properties, one relationship per link, and a Cypher query of the same shape](images/textbook-graph.svg)

A textbook graph stores `rtr-par-01` as one node with its values as properties, and each link as one relationship.

![How Infrahub stores rtr-par-01: one node per object, per attribute, per value and per link, and the versioning on every relationship](images/object-split.svg)

Infrahub splits it: one node for the object, one `Attribute` node per attribute, one `AttributeValue` node per value, and a `Relationship` node in the middle of each link. Values are shared: every attribute set to `active` points to the same `AttributeValue` node.

The versioning lives on the relationships, not on the nodes. Every relationship carries:

| Relationship property | Meaning |
| --- | --- |
| `branch` | The branch that wrote the relationship |
| `branch_level` | 1 for `main` and the global branch, 2 for a branch made from `main` |
| `from` | When the relationship became valid |
| `to` | When it stopped being valid, `null` while it is current |
| `status` | `active` or `deleted` |

| Label | Role |
| --- | --- |
| `Root` | One node that anchors the graph |
| `Branch` | One per branch, with its `name` and its `branched_from` timestamp |
| `Node` (also labelled with its kind and generics, for example `DcimDevice`, `DcimGenericDevice`) | The object, with its `uuid` |
| `Attribute` | One per attribute of the object, for example `status` |
| `AttributeValue` | The value, shared by every attribute that holds it |
| `Relationship` | The middle node of a link, named after the relationship identifier (see the Tips of [00_setup](../00_setup/README.md)) |
| `Boolean` | Flags such as `is_protected` |

On the 3-site seed: 1,038 `Node`, 21,105 `Attribute`, 2,087 `AttributeValue` and 922 `Relationship` nodes.

### A branch is a tag on relationships, not a copy

![The status of rtr-par-01 has a main relationship and a branch relationship; the description changed on main after branched_from, so the branch does not see it](images/branch-read.svg)

When the branch `demo-branching` sets `rtr-par-01` to `maintenance`, Infrahub copies nothing. It adds one `HAS_VALUE` relationship, tagged `demo-branching`, from the existing `status` attribute to the existing `maintenance` value. The `main` relationship stays as it is. A read on a branch keeps a relationship when:

- it is on `main` (or the global branch) and was valid at the `branched_from` time of the branch, or
- it is on the branch itself and is valid now.

When several relationships compete for the same link, the highest `branch_level` wins, then the most recent `from`, then `active` before `deleted`.

### What a branch really adds

![What a branch with one change adds to the graph: A, one Branch node and one relationship to Root; B, one HAS_VALUE relationship tagged with the branch; C, the diff tree, written later by a flow](images/branch-footprint.svg)

Three things, at three different times, measured with the `footprint` beat on the 3-site seed:

| Beat | What Neo4j gains | Nodes | Relationships |
| --- | --- | --- | --- |
| `branch` | The `Branch` node `demo-branching` and its `IS_PART_OF` relationship to `Root` | +1 | +1 |
| `edit` | One `HAS_VALUE` relationship, tagged `demo-branching`, to the `maintenance` value that already existed | 0 | +1 |
| `diff` | The diff tree: 2 `DiffRoot`, then a `DiffNode`, a `DiffAttribute` and a `DiffProperty` | +5 | +4 |

<details>
<summary><b>Details</b></summary>

- **The `Branch` node has one relationship, to `Root`**, like `main` and `-global-`, and this relationship has no properties. It has no relationship to the data and none to `main`: a branch finds its data through the `branch` string on each relationship, and finds `main` through the `origin_branch` and `branched_from` properties of the node.
- **An edit adds a relationship, not an object.** A value node comes too only when the value is new to the whole graph.
- **The diff is not written by the branch create, nor by the edit.** A flow writes it: a proposed change, a diff refresh (the `DiffUpdate` mutation of the `diff` beat), a rebase or a merge. It is a tree of plain nodes whose relationships carry no `branch`, `from` or `to`: it is a computed result, not versioned data. Its size grows with the changes: up to 3 nodes and 3 relationships per changed attribute, more for a changed link or a conflict.
- **A merge or a delete freezes the diff tree, and it stays in the graph.** Its `tracking_id` becomes `frozen.<branch>` (or `frozen.<proposed change id>`): it records what the merged or deleted branch changed.

</details>

### A branch reads main frozen at branched_from

![The life of a branch: main moves on after branched_from, the branch does not see it until a rebase; the merge writes the branch value on main](images/branch-timeline.svg)

As in Git, a branch does not see the changes made on `main` after it started. Infrahub does not warn you that `main` moved: the queries, the checks and the generators of the branch all read the old `main`. A **rebase** moves `branched_from` to now. A **merge** writes the latest value of each change on `main` and closes the old `main` relationships with a `to` timestamp.

### What a branch costs

![What a branch costs: create adds one node and one relationship, delete must find every relationship of the branch](images/branch-cost.svg)

Creating a branch writes one `Branch` node and one `IS_PART_OF` relationship, whatever the size of the graph. The cost comes later, in the life of the branch: diffs, rebases, merges under a global lock, and deletes. The [first blog post](https://blog.antoinekh.dev/posts/infrahub-branching-cost/) measures each of them on 1.11.9; 1.12.3 makes the rebase, the merge checks and the diff update read only the changed data (see [the note in the top README](../README.md#strengths-and-limits)).

```bash
make branch_cost
```

```text
branch cost-demo created in 3.4 s: +1 node(s), +1 relationship(s) (graph before: 25,165 nodes, 67,162 relationships)
branch cost-demo deleted in 4.8 s: -1 node(s), -1 relationship(s)
```

The counts come straight from Neo4j. Run it again after `make seed SITES=30` (60 routers, 90 firewalls, 180 applications, 268 cables): the graph grows to about 38,500 nodes, and the branch still costs one node and one relationship. Run this scale beat last, then reset the lab (see the top README): the step READMEs and screenshots assume the 3-site seed.

### The merge

![The six steps of a merge: lock, block writes, revalidate, write the latest values on main, close the old main relationships, mark the branch MERGED](images/merge-steps.svg)

A merge is not one database transaction. It takes a global lock, so merges and rebases run one at a time on the whole instance, and it refuses writes to `main` and to the source branch while it runs. "Latest value wins": the history inside the branch does not travel to `main`. Step 2 puts a gate in front of the merge: a proposed change and its checks.

### Not all data is branched

Each kind of the schema has a branch support mode ([Infrahub docs: Branch awareness](https://docs.infrahub.app/schema/branch-awareness)):

- **aware**, the default for your data: the model above.
- **agnostic**: stored once on the global branch (`-global-`) and seen by every branch at once. Accounts, tokens and resource pool reservations work this way, so two branches cannot take the same IP address from a pool.
- **local**: stays on the branch that wrote it and is never merged.

## Commands

### The scenario

```bash
make branching                   # list the beats
make branching BEAT=branch       # branch demo-branching
make branching BEAT=edit         # rtr-par-01 in maintenance, on the branch only
make branching BEAT=main-moves   # a description set on main, after the branch was created
make branching BEAT=compare      # read rtr-par-01 on main and on the branch
make branching BEAT=diff         # compute and store the diff of the branch, then print the footprint
make branching BEAT=footprint    # what the branch adds: its Branch node, its relationships, its diff tree
make branching BEAT=rebase       # branched_from moves to now, the branch sees the description
make branching BEAT=merge        # merge into main, without a proposed change
make branching BEAT=cleanup      # delete the branch, put rtr-par-01 back as seeded
```

`compare`, before the rebase:

```text
demo-branching: branched_from 2026-12-03T18:36:02.185297Z
read on          status       description
main             active       core router of par, odd plane
demo-branching   maintenance  -
```

After `rebase`, `branched_from` reads `18:36:43` and the branch line shows the description too.

`footprint` after `branch`, `edit` and `diff`:

```text
Branch node demo-branching: branched_from 2026-12-07T20:40:02.370029Z, origin_branch main, hierarchy_level 2
  its relationships:  IS_PART_OF -> Root
  relationships on demo-branching: HAS_VALUE 1
  diff tree:          DiffAttribute 1, DiffNode 1, DiffProperty 1, DiffRoot 2
  frozen diff trees:  DiffAttribute 4, DiffNode 4, DiffProperty 4, DiffRoot 8
graph: 26,225 nodes, 69,373 relationships
```

The frozen diff trees come from earlier runs of `merge` and `cleanup` on `demo-branching`.

<details>
<summary><h3>Go deeper: Cypher and time travel</h3></summary>

#### Read the relationships in Cypher

In Neo4j Browser (`http://localhost:7474`, `neo4j` / `admin`), or with `make cypher`. This query reads every relationship, of every branch and every time, so it shows the raw model:

```cypher
MATCH (d:DcimDevice)-[:HAS_ATTRIBUTE]->(:Attribute {name: "name"})-[:HAS_VALUE]->(:AttributeValue {value: "rtr-par-01"})
MATCH (d)-[:HAS_ATTRIBUTE]->(a:Attribute)-[v:HAS_VALUE]->(value)
WHERE a.name IN ["status", "description"]
RETURN a.name AS attribute, value.value AS value, v.branch AS branch, v.branch_level AS level, v.from AS from, v.to AS to
ORDER BY attribute, from
```

After `edit` and `main-moves`:

```text
attribute      value                            branch            level  from                           to
"description"  "NULL"                           "main"            1      "2026-12-03T18:34:22.666714Z"  "2026-12-03T18:36:20.736069Z"
"description"  "core router of par, odd plane"  "main"            1      "2026-12-03T18:36:20.736069Z"  NULL
"status"       "active"                         "main"            1      "2026-12-03T18:34:22.666714Z"  NULL
"status"       "maintenance"                    "demo-branching"  2      "2026-12-03T18:36:10.921998Z"  NULL
```

The branch wrote one relationship. The description change on `main` closed the old relationship (`to`) and opened a new one, at `18:36:20`, after `branched_from` (`18:36:02`): the branch does not see it.

After `rebase`, the branch relationship starts at the new `branched_from`: a rebase rewrites the branch relationships and drops their older history.

```text
"status"       "maintenance"                    "demo-branching"  2      "2026-12-03T18:36:43.355186Z"  NULL
```

After `merge`, `main` has its own `maintenance` relationship, the old `active` relationship is closed, and the branch keeps its relationship until it is deleted:

```text
"status"       "active"                         "main"            1      "2026-12-03T18:34:22.666714Z"  "2026-12-03T18:47:29.763484Z"
"status"       "maintenance"                    "demo-branching"  2      "2026-12-03T18:47:14.998934Z"  NULL
"status"       "maintenance"                    "main"            1      "2026-12-03T18:47:29.763484Z"  NULL
```

The branches and what each one wrote:

```cypher
MATCH (b:Branch)-[:IS_PART_OF]->(:Root)
RETURN b.name AS branch, b.branched_from AS branched_from, b.hierarchy_level AS level
ORDER BY branch
```

```cypher
MATCH ()-[r]->() WHERE r.branch = "demo-branching"
RETURN type(r) AS relationship, count(*) AS relationships ORDER BY relationships DESC
```

![The branches in Neo4j Browser: -global- and main at level 1, demo-branching at level 2](images/01-cypher-branches.png)

#### Read the footprint in Cypher

Run these in Neo4j Browser after `branch`, `edit` and `diff`. A query that returns a path (`RETURN p`) shows a graph view; the others return a table.

Every branch hangs from `Root` by one relationship without properties:

```cypher
MATCH p = (:Branch)-[:IS_PART_OF]->(:Root) RETURN p
```

![The three Branch nodes main, -global- and demo-branching, each with one IS_PART_OF relationship to the Root node, which Neo4j Browser labels with its creation time](images/01-cypher-branch-root.png)

```cypher
MATCH (b:Branch)-[r:IS_PART_OF]->(:Root)
RETURN b.name AS branch, b.hierarchy_level AS level, keys(r) AS edge_properties ORDER BY branch
```

```text
branch, level, edge_properties
"-global-", 1, []
"demo-branching", 2, []
"main", 1, []
```

The edit, next to the `main` relationship of the same attribute:

```cypher
MATCH (a:Attribute)-[:HAS_VALUE {branch: "demo-branching"}]->()
MATCH p = (:Node)-[:HAS_ATTRIBUTE]->(a)-[r:HAS_VALUE]->() WHERE r.to IS NULL
RETURN p
```

The diff tree, from its two roots:

```cypher
MATCH p = (:DiffRoot {tracking_id: "branch.demo-branching"})-[:DIFF_HAS_PARTNER|DIFF_HAS_NODE|DIFF_HAS_ATTRIBUTE|DIFF_HAS_PROPERTY*0..3]->()
RETURN p
```

![The diff tree of demo-branching in Neo4j Browser: two DiffRoot nodes linked by DIFF_HAS_PARTNER (both captioned main, their base branch), then the DiffNode rtr-par-01, the DiffAttribute status and the DiffProperty updated](images/01-cypher-diff-tree.png)

```cypher
MATCH (:DiffRoot {tracking_id: "branch.demo-branching", diff_branch: "demo-branching"})-[:DIFF_HAS_NODE]->(n:DiffNode)-[:DIFF_HAS_ATTRIBUTE]->(a:DiffAttribute)-[:DIFF_HAS_PROPERTY]->(p:DiffProperty)
RETURN n.kind AS kind, n.label AS object, a.name AS attribute, p.property_type AS property, p.previous_value AS previous, p.new_value AS new
```

```text
kind, object, attribute, property, previous, new
"DcimDevice", "rtr-par-01", "status", "HAS_VALUE", "active", "maintenance"
```

The frozen diffs, one per merged or deleted branch or proposed change:

```cypher
MATCH (root:DiffRoot {is_frozen: true}) WHERE root.diff_branch <> "main"
RETURN root.diff_branch AS branch, root.tracking_id AS tracking_id, root.to_time AS until ORDER BY until
```

```text
branch, tracking_id, until
"demo-branching", "frozen.demo-branching", "2026-12-03T18:36:56.685204Z"
"move-payments-01", "frozen.move-payments-01", "2026-12-03T18:44:03.354002Z"
"add-fw-lys-r02", "frozen.18edd253-3c6a-a0ca-38e7-c51e9bb9b8db", "2026-12-03T18:44:11.170162Z"
```

#### Time travel

Nothing is overwritten, so any read takes a point in time. `?at=` on the GraphQL endpoint reads `main` as it was:

```bash
curl -s -H 'Content-Type: application/json' 'localhost:8000/graphql/main?at=2026-12-03T18:35:00Z' \
  -d '{"query": "{ DcimDevice(name__value: \"rtr-par-01\") { edges { node { status { value } description { value } } } } }"}'
```

```text
at=2026-12-03T18:35:00Z  {"data":{"DcimDevice":{"edges":[{"node":{"status":{"value":"active"},"description":{"value":null}}}]}}}
at=2026-12-03T18:37:00Z  {"data":{"DcimDevice":{"edges":[{"node":{"status":{"value":"active"},"description":{"value":"core router of par, odd plane"}}}]}}}
```

Use a time of your own run: the timestamps above come from the run of this README.

</details>

## Demo flow

1. **Branch cost.** Run `branch_cost.py` without `--delete`, then show the new `Branch` node in Neo4j Browser. One node, one relationship, whatever the size of the graph.
2. **The object in the graph.** Show `textbook-graph.svg`, then `object-split.svg`, then run the first Cypher query on `main`: `rtr-par-01` is not one node, and every relationship carries `branch`, `from` and `to`.
3. **An edit on a branch.** In the UI, create the branch `demo-branching` and set `rtr-par-01` to `maintenance` (or `branch`, then `edit`). Switch the branch selector to `main`: still `active`. Run the Cypher query: two `HAS_VALUE` relationships, one per branch.
4. **What the branch really added.** Run `footprint`: one `Branch` node with its one relationship to `Root`, one relationship on the branch, no diff yet. Then `diff`: the diff tree appears, +5 nodes and +4 relationships. Show `branch-footprint.svg`, then the graph views of the footprint queries (in "Go deeper: Cypher and time travel"): the branches on `Root`, the two `HAS_VALUE` relationships, the diff tree.
5. **Main moves on.** On `main`, set a description on `rtr-par-01` (`main-moves`). On the branch, the description is still empty (`compare`): the branch reads `main` as of `branched_from`.
6. **Rebase.** Rebase the branch from its page in the UI (`rebase`). The description appears on the branch; in Cypher, the branch relationship now starts at the new `branched_from`.
7. **Merge.** Merge the branch (`merge`). `main` reads `maintenance`; in Cypher, the old `active` relationship is closed, not deleted. Step 2 puts checks in front of this merge.
8. **Cleanup** (`cleanup`): lab steps 03 and 04 expect `rtr-par-01` active on `main`.

## What it proves, where it stops

- **A branch is a filter, not a copy.** One node and one relationship to create; a change on a branch is one relationship. The diff tree comes later, from a flow, and a frozen copy of it stays after the merge or the delete.
- **The history is in the graph.** A change closes a relationship and opens one, so "what did the source of truth say last night?" is one `?at=` query. Nothing trims the history of `main` in 1.11.9 (first post): size the disk for the history that you keep.
- **A branch does not know that main moved.** Its checks run against `main` as of `branched_from`; rebase before you trust them.
- **A rebase rewrites the branch history.** The branch relationships restart at the new `branched_from`.
- **A merge is "latest value wins", one at a time.** The global lock serializes merges and rebases on the whole instance, and a merge that dies in the middle needs `infrahub recover merge`.
- **The model costs hops.** Reading one value walks object, attribute and value, and filters every relationship by branch and time. GraphQL and the SDK do this for you; a hand-written Cypher query must do it too, and must never write.

<details>
<summary><h2>Timings</h2></summary>

Observed on a WSL2 laptop, lab sizing (1 API worker, 1 task worker, measured before the lab moved to 2 task workers). Beat times include the start of the one-off container, about 3 s.

| Step | Time |
| --- | --- |
| Branch create / delete, client side (`branch_cost.py`), 4 runs (3 and 30 sites) | 1.5 to 5.7 s / 3.8 to 14.9 s |
| `rebase` beat, one change on the branch | 12 to 18 s |
| `merge` beat, one change | 13 s |

</details>

<details>
<summary><h2>Tips</h2></summary>

- **Read a branch in Cypher only to learn the model.** The first query above shows every relationship; a query that returns what the branch sees must apply the read rule (`main` relationships at `branched_from`, branch relationships now, highest `branch_level`), which GraphQL does for you.
- **Choose the branch and the time in the SDK.** `client.get(..., branch="demo-branching")` for a branch, `at=` for a time; `/graphql/<branch>?at=<time>` in HTTP.
- **A merge without a proposed change has no gate.** `client.branch.merge()` and the branch page merge at once. Step 2 opens a proposed change, so the checks run first.
- **Frozen diffs stay.** In 1.12.3, `infrahub db delete-diffs` always keeps frozen diffs, even with `--branch` or `--include-branch-diffs`: the diff tree of a merged or deleted branch stays in the graph as a record of what it changed. Count them before you measure the size of the graph.
- **The delete cleans the branch relationships, not the `main` history.** After `cleanup`, the `main` relationships of `maintenance` and of the description stay in the history, closed: `cleanup` writes `active` again, it does not undo.

</details>

## Cleanup

```bash
make branching BEAT=cleanup
```
