# Janus v2: module map

Each concept below has exactly one owning module. Code anywhere else asks the owner; it does not do the owner's job again with its own logic. When two places do the same thing, the copy outside the owner is merged into the owner. Where a rule can be checked mechanically, `tests/unit/test_hygiene.py` checks it (the last column says how).

This file is the reference for that check and for review. Change it in the same commit as a change of ownership.

## Foundations

| Concept | Owner | What only the owner does | Checked by |
|---|---|---|---|
| Paths under the state home and plugin data | `paths.py` | Builds every path under the janus root, a state home or `$CLAUDE_PLUGIN_DATA` (named methods on `StateHome`, `FeaturePaths`, `PluginData`) | `state_paths_only_in_paths` |
| Platform calls | `hostos.py` | File locks, atomic replace, process spawn, detach and kill, the null device, WSL detection | `platform_calls_only_in_hostos` |
| Durable files | `store.py` | Atomic writes, JSON and JSONL with schema versions, per-turn counters | review |
| Git | `gitx.py` | Every `git` call (argv only, prompt-free environment, time boxes); repo predicates (`is_checkout`, `is_work_tree`); snapshots into janus's own object directory | `subprocess_only_in_seams` |
| Transcripts | `transcript.py` | Reading Claude Code transcript rows (assistant messages, last row of a message wins, tools called) | `transcripts_only_in_transcript` |
| Order tokens | `tokens.py` | Making, parsing and naming the role of an order token | review |

## State and decisions

| Concept | Owner | What only the owner does | Checked by |
|---|---|---|---|
| The ledger | `ledger.py` | Appending events (`transact`), folding, the snapshot cache, observers | review |
| Feature state from events | `fold.py` | `apply`: every event's effect on state | review |
| Transitions and the next action | `machine.py` | Guards that decide which events to append; `next_action`; grants, slices, release | review |
| Park reasons and their options | `parks.py` | The park table: labels, which options act on a builder's work, recover/re-evaluate kinds | review |
| Cards | `cards.py` | Building, showing and capturing question cards; epochs; voiding | review |
| Card and status text | `render.py` | Card input within the tool's limits, the status line, `where` (stage and park as one phrase), digests, the eval card | review |

## Work

| Concept | Owner | What only the owner does |
|---|---|---|
| Workspace registry | `workspace.py` | Repo records, local paths, the base ref, the branch name from the pattern (`branch_name`) |
| Binding and leases | `session.py` | Binding a session, leases, liveness, takeover, the bound feature (`bound_feature`) |
| Request verbs | `requests.py` | Parsing `janus <verb>`, the main-session preamble (`open_main`, which raises `Refusal`), the closing text (`outcome`, `refused_here`) |
| Typed verbs | `verbs.py` | `status`, `stop`, `go`, `scope:`, `undo`, `defer`, `refresh knowledge`, `/janus leave` |
| Intake and `set` | `intake.py` | Registration and intake cards, feature creation, staging `set` values |
| Work trees and the recipe | `provision.py` | Creating work trees, the recipe's copied files and setup, in-place eligibility, moving in-place work to a worktree |
| In-place ownership | `inplace.py` | Which paths in the operator's checkout are the builder's; the owned snapshot |
| Orders | `orders.py`, `compiler.py` | Releasing an order (`janus order`), compiling its text |
| The stop pipeline | `stop.py` | Ending an order: spend, reconciliation verdicts (`verdicts_for`), the evaluated tree (`evaluated_tree`), checks, advancing |
| Reconciliation rules | `reconcile.py` | Comparing a work tree with its release baseline (pure) |
| Checks | `checks.py` | Proposing, approving and running checks; which checks discharge obligations |
| Recovery | `recover.py` | Orphans, park options that change the work tree, `janus restore` |
| Ship and clean | `ship.py` | Ship prep, commit for me, commit detection, release detection, abandon and clean |
| Preparing a repo | `prepare.py` | `janus prepare`: base at a fetch wait point, provisioning, the `Released` wait point |
| Fetching | `fetch.py` | The background fetcher, its rate limit, wait points, when a hook starts one |

## Knowledge, roles and money

| Concept | Owner | What only the owner does |
|---|---|---|
| Graph facts and edges | `graph.py` (+ `readers/`, `discovery.py`) | Facts per repo, edges, fan-out, neighbours; readers extract, discovery adds operator facts |
| Freshness | `fresh.py` | Whether a feature's scope is current; work tree snapshots for it |
| Knowledge cards | `knowledge.py` | Deriving and reading cited cards, staleness |
| Compatibility | `compat.py`, `surface.py` | Exported surface, prediction, arming, discharge |
| Pushback | `pushback.py`, `decisions.py` | Reviewer items, admission, cards of questions, rulings |
| Planner orders | `planning.py`, `ingest.py`, `drafts.py`, `slices.py`, `tasks.py` | Planner and reviewer order text, draft validation and ingest, tasks and slices |
| Judge | `judge.py` | The judge's order and evidence rules |
| Spend | `meter.py` | Prices, cost, the month roll-up, gates, projections |
| Conductor | `conductor.py`, `profiles.py` | The main session's model, context sensor, rotation advice; role profiles |
| Footprint | `footprint.py` | The main checkout inventory and its allowed differences |
| Doctor | `doctor.py` | Every environment check |
| Built-in hygiene | `hygiene.py` | The scan of what a task added (duplicates, unused definitions) |
| Hooks | `hook/` | Parsing payloads, heartbeats, dispatch to handlers, rendering decisions |

## How to use this map

- Adding code: find the concept's owner here first and add it there. If no row fits, add a row in the same commit.
- Reviewing: a function that re-implements a row's "what only the owner does" outside the owner is a defect, even when the text is different (the line-level duplicate tools cannot see it).
- The size caps and the clone, dead-code and seam rules in `tests/unit/test_hygiene.py` keep the map true between reviews.
