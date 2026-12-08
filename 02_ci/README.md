# 02 CI

Let three Python checks gate the proposed change of a branch, like CI on a merge request: a firewall that is not dual-homed to its router pair, and an application moved behind a weaker firewall, never reach `main`. [Step 1](../01_branching/README.md) explains what a branch is in the graph and what a merge does.

## The idea

### Three rules, two kinds

![The three checks: dual-homing and criticality are design rules, isolation is a state rule](images/rules.svg)

| Check | Kind | Fails when |
| --- | --- | --- |
| `firewall_dual_homing` | design | a firewall does not have exactly one uplink to each of the two core routers of its own site: one uplink only, two uplinks to the same router, an uplink to another pair. Cables `connected` **and** `planned` count |
| `application_criticality` | design | a path from an application to a router does not cross a firewall of at least the application's level (`non_prod` < `prod` < `restricted`). Every path counts, not only the shortest one. A direct attachment to a router fails at every level. A firewall in maintenance still counts |
| `application_isolation` | state | an application keeps no `active` firewall with a `connected` uplink to an `active` router. Planned cables and firewalls in maintenance do not count |

A **design rule** checks what the network is meant to be, so a planned cable and a firewall in maintenance still count. A **state rule** checks what the network can carry tonight, so they do not. Mixing the two in one check makes both answers wrong; step 3 uses the state rule.

The checks live in [`checks-repo/`](checks-repo/), a Git repository that Infrahub imports:

| File | Role |
| --- | --- |
| `.infrahub.yml` | Declares the query and the three check definitions |
| `queries/lab_inventory.gql` | One query for the three checks: routers, firewalls with their cables, applications. A link to [`labkit/queries/lab_inventory.gql`](../labkit/queries/lab_inventory.gql) |
| `checks/inventory.py` | Parses the query result into dataclasses; holds the state rule `is_reachable`, also used by step 3. A link to [`labkit/inventory.py`](../labkit/inventory.py) |
| `checks/firewall_dual_homing.py`, `checks/application_criticality.py`, `checks/application_isolation.py` | The three checks |

All the code that the steps share lives in [`labkit/`](../labkit/). A check can only import files of its own repository, so `checks-repo/` links to the two shared files, and `push_checks.sh` copies them in as real files when it publishes the repository.

`application_criticality` takes the candidate routers from the inventory (routers attached directly, and the uplinks and pair of each attached firewall), then asks Path mode for every path to each of them, up to 100 paths, with the `Location` namespace excluded (see step 3 for why). It does not use Dependencies mode, which can leave out objects it reaches (step 3). The check fails when a search is cut short, when it reaches the 100-path cap (Path mode stops there without saying so), and when an application has no cable path at all: a silent pass with zero paths would be the worst answer. It checks 8 applications at a time.

> [!NOTE]
> A check can read its data in three ways, all on the branch of the proposed change:
>
> - **Its own GraphQL query**, named in `.infrahub.yml` (here `lab_inventory`): Infrahub runs it and gives the result to `validate()`. Use it when you know the shape of the data in advance: one call, fast, easy to try in the GraphQL Sandbox. `firewall_dual_homing` and `application_isolation` use only this.
> - **Path mode**, `self.client.traverse_paths(source, destination, ..., branch=self.branch_name)`: for "how are these two objects connected?", when you cannot write the chain of objects in advance. `application_criticality` uses it.
> - **Dependencies mode**, `self.client.reachable_nodes(source, ["ServiceApplication"], ..., branch=self.branch_name)`: for "which objects of this kind can this object reach?". It has no filter in 1.12.3 ([#11940](https://github.com/opsmill/infrahub/issues/11940)) and can stop at its limits without an error, so use it to list candidates only, then confirm each one with Path mode or the query data.
>
> Each traversal is one more SDK call: a check that makes many of them needs larger timeouts and a limit on the calls in flight (`application_criticality` checks 8 applications at a time). To adapt the limits and the filters to your scale, see the Tips of [step 4](../04_traversal/README.md).

## Commands

### Publish the checks

```bash
make push_checks
```

It creates the Gitea user `lab` and the repository `network-checks`, pushes `checks-repo/`, adds it to Infrahub as a read-only repository on `http://gitea:3000/lab/network-checks.git` (or moves it to the new commit), and waits until Infrahub has imported the three checks. Run it again after every change in `checks-repo/`.

> [!IMPORTANT]
> Import the checks **before** you create the demo branches. A branch runs the checks of the repository commit it was created with: a branch created before the import keeps the old checks until you rebase it.

### Run a check locally

```bash
make check CHECK=firewall_dual_homing BRANCH=main
```

It runs `infrahubctl check` in `checks-repo/`.

The same code, the same query, without a proposed change: the fastest loop while you write a check.

### The scenario

Each demo beat is also a script, as a fallback when the UI is slow on stage:

```bash
make ci                      # list the beats
make ci BEAT=fw-single       # branch add-fw-lys-r02: fw-lys-r02, one uplink to rtr-lys-01
make ci BEAT=fw-wrong-pair   # second uplink to rtr-par-02
make ci BEAT=app-move        # branch move-payments-01: payments-01 behind fw-par-p01
make ci BEAT=propose         # a proposed change for each branch
make ci BEAT=merge           # merge move-payments-01: refused while a check fails
make ci BEAT=fw-fix          # second uplink to rtr-lys-02
make ci BEAT=fw-planned      # that cable only planned
make ci BEAT=app-hurried     # payments-01 on fw-par-r01 and fw-par-p01
make ci BEAT=app-fix         # payments-01 on fw-par-r01 only
make ci BEAT=retry           # Retry all on both proposed changes
make ci BEAT=cleanup         # delete both branches
```

An edit on the branch does not run the checks again: after each fix beat, run `retry` (Retry all in the UI) and wait about 1 minute. `merge` acts on `move-payments-01` only: after `app-fix` it leaves `main` as seeded, where a merged `fw-lys-r02` would stay after `cleanup`.

```text
merge of move-payments-01 refused: Unable to merge proposed change containing failing checks
move-payments-01 merged into main
```

## Demo flow

1. **A new firewall, in a hurry.** Check that `make push_checks` ran before this step: a branch keeps the checks of the commit it was created with. In the UI, create the branch `add-fw-lys-r02`. Create the firewall `fw-lys-r02` (criticality `restricted`, location `lys`), an interface `eth1`, and a cable to `rtr-lys-01`. Or run `fw-single`.
2. **The wrong second uplink.** Add `eth2` and a cable to `rtr-par-02`, a router of the Paris pair (`fw-wrong-pair`). Two uplinks, two different routers: a rule that only counts would pass.
3. **Open the proposed change** to `main` (Proposed Changes, or `propose`). Data Integrity and Schema Integrity pass; `firewall_dual_homing` fails and names the routers. Reload the Checks tab to see the results.

   ![The dual-homing check fails: 2 uplinks to rtr-lys-01 and rtr-par-02, expected rtr-lys-01 and rtr-lys-02](images/01-firewall-wrong-pair-failed.png)

4. **Try to merge** (`merge`). The merge is refused: "Unable to merge proposed change containing failing checks".

   ![The merge is refused](images/03-merge-refused.png)

5. **Fix on the same branch.** Move the second uplink to `rtr-lys-02` (`fw-fix`), then Retry all (`retry`): the check passes.
6. **The honest limit.** Set that cable to `planned` (`fw-planned`), Retry all: the check still passes, and its message says `fw-lys-r02: 2 uplinks (1 planned)`. The rule counts planned cables on purpose, because it checks the design; your team decides whether a planned cable is redundancy. The rule checks what it encodes, nothing more.

   ![The check passes with an information line: 2 uplinks, 1 planned](images/05-firewall-planned-passed.png)

7. **An application moved behind a weaker firewall.** On the branch `move-payments-01`, attach `payments-01` (restricted) to `fw-par-p01` (prod) instead of `fw-par-r01` (`app-move`), and open the proposed change. `application_criticality` fails, with the full path for each router.

   ![The criticality check fails: payments-01 reaches rtr-par-01 and rtr-par-02 through fw-par-p01](images/04-application-move-failed.png)

8. **The hurried move.** Attach it to both firewalls (`app-hurried`): the path through `fw-par-r01` is fine, but the path through `fw-par-p01` still fails. Here both paths have 5 hops, so a shortest-paths search would see this one too. The check still reads every path, because a weak path can be longer than a good one: with shortest paths only, a restricted application with a 5-hop path through its own firewall and a 7-hop path through a prod firewall would pass.
9. **Fix:** `fw-par-r01` only (`app-fix`), Retry all (`retry`): every check passes, and the merge goes through (`merge`).

## What it proves, where it stops

- **CI on data works like CI on code.** A rule written once in Python blocks the merge and points to the faulty object and path. No reviewer has to remember the pairing rule.
- **A rule checks what it encodes.** The planned cable passes. A rule nobody wrote does not exist.
- **The Community edition has no enforced approvals.** A failing check blocks the merge; a missing review does not. See the first post for the Enterprise policies.

<details>
<summary><h2>Timings</h2></summary>

Observed on a WSL2 laptop, lab sizing (1 API worker, 1 task worker, measured before the lab moved to 2 task workers), two proposed changes running at the same time. Plain observations, not a benchmark.

| Step | Time |
| --- | --- |
| `make push_checks`, import included | 35 s |
| `firewall_dual_homing`, `application_isolation` | 6 to 29 s |
| `application_criticality`, 18 applications, warm (`infrahubctl check`) | 11 s |
| `application_criticality`, 180 applications (`--sites 30`), new branch / warm | 37 s / 24 s |
| Retry all, until the checks start | about 1 min |
| Merge of a proposed change, one application moved (`merge` beat) | 11 s |

</details>

<details>
<summary><h2>Tips</h2></summary>

- **Relative imports inside a checks repository.** Infrahub imports a check as `commits.<sha>.checks.<file>`, so `from checks.inventory import ...` fails on the worker with `No module named 'checks'`, while `infrahubctl check` works locally. Use a relative import: `from .inventory import parse_inventory`.
- **One query, several checks.** Two check definitions can name the same query; a shared module (`checks/inventory.py`) keeps the parsing in one place.
- **Global or targeted checks.** This lab uses **global** checks: `.infrahub.yml` gives no `targets`, so each check runs once per proposed change, reads the whole inventory with one query, and reports each faulty object with `log_error(object_id=...)`.

  A **targeted** check adds `targets: <group>` and `parameters:` to its definition. Infrahub then runs it once for each member of the group, with that member's values as query variables, and shows one result per object.

  | | Global | Targeted |
  | --- | --- | --- |
  | Runs | once per proposed change | once per member of a group |
  | Query | the whole inventory | one object, through query variables |
  | Results | one check, many messages | one result per object |
  | Needs | nothing | a group, kept up to date (by hand, or by a generator) |
  | Fits | rules across objects (a pair, every path, a total) | rules on one object at a time, on large inventories |

  Both rules here compare objects with each other (a firewall with its pair, an application with every path), and the inventory is small, so global checks are the simpler choice. On thousands of firewalls, a targeted check per firewall spreads the work over the task workers and keeps each result short.
- **Size the timeouts.** The first traversal queries on a fresh branch are slow (the first call took 25 s here). Two timeouts apply: `timeout = 300` on the check class limits the whole run (default 60 s), and `INFRAHUB_TIMEOUT` on the task worker limits each SDK call inside the check (60 s in the release file, 300 s in the lab override).
- **Information messages.** `log_info()` does not fail the check, but it is stored with the result and shown in the Checks tab (yellow border): a good place for "passed, but look at this".
- **The Checks tab does not refresh by itself** in 1.12.3. Reload the page to see the new results.
- **Read-only repository and new commits.** A read-only repository stays on its commit. Set the new `commit` on the `CoreReadOnlyRepository` object (that is what `import_checks.py` does), then wait for `sync_status` to read `in-sync`.
- **The question of the dual-homing rule in GraphQL.** The check reads `lab_inventory.gql` for every firewall; for one firewall, on any branch (`/graphql/<branch>`):

  ```graphql
  query FirewallUplinks {
    SecurityFirewall(name__value: "fw-par-r01") {
      edges {
        node {
          name { value }
          criticality { value }
          interfaces {
            edges {
              node {
                name { value }
                ... on InterfacePhysical {
                  connector { node { display_label ... on DcimCable { status { value } } } }
                }
              }
            }
          }
        }
      }
    }
  }
  ```

  ![The uplinks of fw-par-r01 in the GraphQL Sandbox: eth1 and eth2, each with its cable](images/08-graphql-firewall-uplinks.png)

  `eth1` answers `fw-par-r01--rtr-par-01` and `eth2` `fw-par-r01--rtr-par-02`, both `connected`. The `... on InterfacePhysical` fragment is needed because `interfaces` returns the generic `DcimInterface`, and the cable is on `InterfacePhysical`.
- **What a branch wrote.** Every relationship carries its branch, so one Cypher query lists the relationships written on a branch:

  ```cypher
  MATCH ()-[r]->() WHERE r.branch = 'move-payments-01'
  RETURN type(r) AS edge, count(*) AS edges ORDER BY edges DESC
  ```

  ![The relationships written on move-payments-01: 6 IS_RELATED and 3 IS_PROTECTED](images/07-cypher-branch-edges.png)

  Three moves of `payments-01` wrote 6 `IS_RELATED` and 3 `IS_PROTECTED` relationships, and nothing on `main`.

</details>

## Cleanup

```bash
make ci BEAT=cleanup
```
