# Infrahub branching, performance and scalability: a hands-on lab

This lab supports the talk ["Infrahub Branching Performance and Scalability: Technical Deep Dive"](https://www.linkedin.com/events/7530646265999843328/) (LinkedIn event). It runs [Infrahub](https://github.com/opsmill/infrahub) 1.12.3 Community on a laptop, with the data model of the [OpsMill schema library](https://github.com/opsmill/schema-library), and walks through four steps: how a branch works in the graph, CI rules on a proposed change, the dependencies of a router in maintenance, and the paths between two applications. Each step shows what Infrahub does well and where it stops.

It builds on two blog posts and their lab, which hold the full measurements:

- [Infrahub branching deep dive: inside the graph, the costs, and the limits](https://blog.antoinekh.dev/posts/infrahub-branching-cost/)
- [Which services sit behind this router? Infrahub Graph Traversal](https://blog.antoinekh.dev/posts/infrahub-graph-traversal/)
- [The lab of the posts](https://github.com/antoinekh/labs/tree/master/infrahub_branching): Infrahub 1.11.9, a BGP backbone of up to 1,064 routers, and the benchmark scripts.

## Words

The graph has two sets of names for the same things. This lab uses the Neo4j names:

| Neo4j (this lab) | Graph theory, and the Infrahub database code |
| --- | --- |
| node | vertex |
| relationship | edge |

Infrahub also uses these two words for its own data, so the lab keeps them apart:

- **`Node`** (in backticks) is a Neo4j label: the node of an object, such as `rtr-par-01`.
- **`Relationship`** (in backticks) is a Neo4j label: the node in the middle of a link.
- A **link** is one Infrahub schema relationship between two objects, for example an application and its firewall. Neo4j stores it as one `Relationship` node, with one `IS_RELATED` relationship from each object.

## The story

| Step | Question | Infrahub feature | Where it stops |
| --- | --- | --- | --- |
| [00_setup](00_setup/README.md) | What do we model? | Schema library, schema extensions, SDK upserts | The library is a starting point: its relationships decide what the traversal can see |
| [01_explanation](01_explanation/README.md) | What is a branch in the graph? | Versioned relationships, `branched_from`, rebase, merge, time travel | A branch does not see `main` move until a rebase; merges run one at a time |
| [02_ci](02_ci/README.md) | Can a rule block a bad change before it reaches `main`? | Branches, proposed changes, Python checks in a Git repository | A rule checks only what it encodes: a planned cable passes the redundancy rule |
| [03_dependencies](03_dependencies/README.md) | A router goes into maintenance: which applications are touched? | Graph Traversal, Dependencies mode, on a branch | Exposure is not impact; Dependencies mode cannot exclude the site shortcut |
| [04_traversal](04_traversal/README.md) | Two applications cannot talk: what is between them? | Graph Traversal, Path mode | Traversal follows relationships, not attribute values: a disabled link is still a path |

## The lab

![The lab topology: three sites, a router pair per site, three firewalls per site, two applications per firewall](00_setup/images/topology.svg)

- **Routers** simulate the backbone: one pair per site (`rtr-par-01` odd, `rtr-par-02` even), linked inside the pair. The backbone is a cable from each router to the router of the same number in the next site (`rtr-par-01` to `rtr-lys-01`, `rtr-par-02` to `rtr-lys-02`, and so on).
- **Firewalls** carry a criticality (`non_prod`, `prod`, `restricted`) and must be dual-homed to the router pair of their site.
- **Applications** stand for the service IPs that production uses. Each has a criticality and sits behind a firewall of at least its level.

| Container | Role |
| --- | --- |
| `infrahub-server` | GraphQL and REST API, web UI |
| `task-worker` | Runs the Prefect flows: branch operations, diffs, checks, Git imports |
| `task-manager` and its PostgreSQL | Prefect server: queues the flows and keeps their state |
| `message-queue` (RabbitMQ), `cache` (Redis) | Message bus, cache and distributed locks |
| `database` (Neo4j 2026.05.0 Community) | The graph: all data, all branches, all history |
| `gitea` | Local Git server for the repository of the checks, so the lab needs no internet once the images are pulled |

## Prerequisites

- Docker with Compose v2.24 or later (the override uses `!override`).
- About 8 GB of free RAM: Neo4j takes about 4.5 GB, the rest about 2.5 GB with the lab sizing.
- `make`, `git` and `curl` on the host.
- No Python on the host: every script runs in a one-off task-worker container through `run.sh`, with the SDK and `infrahubctl` of the running Infrahub image.

## Quickstart

```bash
make setup
```

`make setup` runs `make up` (start the stack with the laptop sizing, then the preflight check), `make load_schema`, `make seed` and `make push_checks`. Run `make` to list every target: each one prints the command it runs.

Then open `http://localhost:8000` (`admin` / `infrahub`) and follow the steps in order. [00_setup](00_setup/README.md) explains each command.

> [!IMPORTANT]
> Run `make preflight` after every start (`make up` runs it for you), and before a live demo. When the stack was stopped over a night, the late flow runs of the night start with it, and one of them can block a task worker: then branch operations, diffs and checks wait for ever. The script clears them, restarts the workers when needed, and proves with a probe branch that flows run. Before a stream, test the real case once: stop the stack over a night, start it, run the script, then run the demo beats. See [issue_solution](issue_solution/README.md).

> [!TIP]
> Port 8000 already taken? Start with `INFRAHUB_PORT=8001 make up`, and open `http://localhost:8001`. `run.sh` talks to the server inside the Docker network, so it does not change.

## Strengths and limits

What Infrahub does well, as seen in this lab:

- **A branch is cheap to open.** One node and one relationship, 1.5 to 6 s on the client, whatever the size of the graph; reads on a branch cost the same as on `main` (first post).
- **CI on data.** A Python check in a Git repository blocks the merge of a proposed change and names the faulty object and path.
- **Questions on a planned state.** Graph Traversal and the checks run on any branch: you see what a change exposes before you merge it.
- **No path to write.** Dependencies and Path modes find the routes from the schema, in the UI, in GraphQL and in the SDK.

Where it stops:

- **The life of a branch costs more than its birth.** A delete takes 4 to 15 s here, even for an empty branch; merges run one at a time under a global lock (16 to 43 s on 1.11.9 in the first post; 1.12.3 cuts most of that cost, see the note below).
- **A rule checks what it encodes, nothing more.** The redundancy rule counts a planned cable on purpose; a different team would decide otherwise.
- **Relationships, not meaning.** The site that the library links to every device is a 3-hop shortcut between any two devices of a site, and Dependencies mode cannot exclude it in 1.12.3.
- **Relationships, not values.** A disabled interface or a router in maintenance is still a path: impact needs a script or a check that reads the status of each hop.
- **The Community edition.** No enforced approvals, no clustering, one CPU core for Neo4j. See the first post for the full list.

> [!NOTE]
> **1.12.3 makes the life of a branch much cheaper on a large graph.** Two OpsMill pull requests, merged on 2026-11-24 and shipped in [1.12.3](https://github.com/opsmill/infrahub/releases/tag/infrahub-v1.12.3), make the branch operations read only the changed data, not data in proportion to the whole graph. Neither adds an index or a migration.
>
> - [#11709](https://github.com/opsmill/infrahub/pull/11709): the rebase, the merge checks and the diff update. It closes [#11705](https://github.com/opsmill/infrahub/issues/11705) (rebase time grows with the size of the graph).
> - [#11712](https://github.com/opsmill/infrahub/pull/11712): the four bulk merge queries, which still scanned a whole label after #11709 and took about 11 s of a 13 s merge. They now read the relationships of the merged branch through the branch index.
>
> Figures from #11709, 1.12.2 against the #11709 branch (so without #11712):
>
> | Measure | 1.12.2 | #11709 branch |
> | --- | --- | --- |
> | Diff update, 10,000 devices x 48 interfaces, 1 changed interface | 5.50 s | 0.13 s |
> | Branch rebase, same graph | 234.6 s | 2.07 s |
> | Proposed change merge, same graph | 247.2 s | 13.2 s |
> | Kind check during a merge, 4 changed interfaces (database time) | 446.9 s, 194 queries | 19 ms, 2 queries |
> | Branch rebase, large performance-test dataset of the PR, 1 changed device | 19.96 s | 7.43 s |
> | Branch rebase, same dataset, 50 changed devices | 36.82 s | 4.08 s |
> | Proposed change, same dataset, 1 changed device | 48.04 s | 9.28 s |
>
> **Work still open** on the cost of branch operations, as of 2026-11-26:
>
> - [#11706](https://github.com/opsmill/infrahub/issues/11706): merging a proposed change with one attribute change takes about 43 s on a graph with 16 million relationships (reported on 1.12.2). #11709 and #11712 address part of it; the issue stays open.
> - [#11707](https://github.com/opsmill/infrahub/issues/11707): updating the diff of a branch with one attribute change takes about 14 s on the same graph (reported on 1.12.2). #11709 addresses part of it; the issue stays open.
> - [#11412](https://github.com/opsmill/infrahub/pull/11412) (draft pull request): the queries that list the changed nodes of a diff start from the per-type branch indexes.
> - [#10812](https://github.com/opsmill/infrahub/issues/10812): refreshing a large branch diff from the UI times out, and the computed diff is lost.
>
> The direction is clear: the cost of a rebase, a diff or a merge must follow the size of the change, not the size of the graph. The merge figures of the first post come from 1.11.9, before this work, and this lab does not measure merges at that scale.

## Reset

Each step has a `cleanup` command that deletes its branches. To start from zero:

```bash
make reset
make setup
```

`make setup` runs again (about 4 minutes once the images are pulled). Log out and in again in the browser: the old session points to an account that no longer exists ("Unable to find the node ... CoreGenericAccount").

## License

Apache 2.0, see [LICENSE](LICENSE). The files in `00_setup/schemas/library/` are an unmodified copy of the OpsMill schema library, also under Apache 2.0: see [their notice](00_setup/schemas/library/NOTICE.md).
