# Janus v2: module map

Each concept below has exactly one owner. Code anywhere else asks the owner; it does not do the owner's job again with its own logic. When two places do the same thing, the copy outside the owner is merged into the owner.

This file is janus's own ownership map (spec 23.1), and it is read by a machine: `tests/unit/test_hygiene.py` parses every table row whose first cell is a concept in backticks, and holds the code to it.

- Every file under `lib/`, `hooks/`, `bin/`, `workflows/`, `agents/` and `skills/` has exactly one owner: the row with the longest path that covers it.
- Every name in a row's Surface column is defined at the top level of one of the owner's files.
- A row added after 2026-12-09 says why it exists in its Reason column.
- A new top-level function or class lands only in an owner that the "Changes in progress" table names.

Change this file in the same commit as a change of ownership.

## Foundations

| Concept | Owner | What only the owner does | Surface | Reason |
|---|---|---|---|---|
| `state-paths` | `lib/janus/paths.py` | Builds every path under the janus root, a state home or `$CLAUDE_PLUGIN_DATA` | `StateHome`, `FeaturePaths`, `PluginData`, `state_home` | |
| `platform` | `lib/janus/hostos.py` | File locks, atomic replace, process spawn, detach and kill, the null device, WSL detection | `lock`, `atomic_replace`, `spawn`, `terminate` | |
| `durable-files` | `lib/janus/store.py` | Atomic writes, JSON and JSONL with schema versions, per-turn counters | `write_text`, `read_json`, `write_json`, `append_jsonl` | |
| `git` | `lib/janus/gitx.py` | Every `git` call (argv only, prompt-free environment, time boxes); repo predicates; snapshots into janus's own object directory | `run`, `snapshot`, `diff_names`, `changed_lines` | |
| `transcripts` | `lib/janus/transcript.py` | Reading Claude Code transcript rows (assistant messages, the last row of a message wins, tools called) | `messages`, `last_tool` | |
| `order-tokens` | `lib/janus/tokens.py` | Making, parsing and naming the role of an order token | `make`, `parse`, `role_of` | |

## State and decisions

| Concept | Owner | What only the owner does | Surface | Reason |
|---|---|---|---|---|
| `ledger` | `lib/janus/ledger.py` | Appending events (`transact`), folding, the snapshot cache, observers | `Ledger`, `event` | |
| `fold` | `lib/janus/fold.py` | Every event's effect on state | `apply`, `initial` | |
| `machine` | `lib/janus/machine.py`, `lib/janus/reading.py` | Guards that decide which events to append; the next action; grants, slices, release; in `reading.py`, the questions guards and hooks ask of a state | `next_action`, `answer_card`, `park`, `closing_due` | |
| `parks` | `lib/janus/parks.py` | The park table: labels, which options act on a builder's work, recover and re-evaluate kinds | `PARKS` | |
| `cards` | `lib/janus/cards.py` | Building, showing and capturing question cards; epochs; voiding | `show`, `capture` | |
| `render` | `lib/janus/render.py` | Card input within the tool's limits, the status line, digests, the eval card | `tool_input`, `status_line`, `eval_card` | |

## Work

| Concept | Owner | What only the owner does | Surface | Reason |
|---|---|---|---|---|
| `workspace` | `lib/janus/workspace.py` | Repo records, local paths, the base ref, the branch name from the pattern | `repo`, `base_ref`, `branch_name` | |
| `session` | `lib/janus/session.py` | Binding a session, leases, liveness, takeover, the bound feature | `bind`, `read_lease`, `bound_feature` | |
| `request-verbs` | `lib/janus/requests.py` | Parsing `janus <verb>`, the main-session preamble, the closing text | `run`, `open_main`, `outcome` | |
| `typed-verbs` | `lib/janus/verbs.py` | `status`, `stop`, `go`, `scope:`, `undo`, `defer`, `refresh knowledge`, `/janus leave` | `handle` | |
| `intake` | `lib/janus/intake.py` | Registration and intake cards, feature creation, staging `set` values | `on_intake`, `apply_set` | |
| `provision` | `lib/janus/provision.py` | Creating work trees, the recipe's copied files and setup, in-place eligibility, moving in-place work to a worktree | `provision`, `workdir`, `in_place` | |
| `in-place` | `lib/janus/inplace.py` | Which paths in the operator's checkout are the builder's; the owned snapshot | `mine`, `snapshot` | |
| `fences` | `lib/janus/fences.py`, `lib/janus/mainguard.py` | What a role agent and a bound main thread may call; turn counts | `check`, `held_order` | |
| `orders` | `lib/janus/orders.py`, `lib/janus/compiler.py` | Releasing an order (`janus order`), compiling its text | `request`, `compile_order` | |
| `stop-pipeline` | `lib/janus/stop.py` | Ending an order: spend, reconciliation verdicts, the evaluated tree, checks, advancing | `run`, `role_run`, `evaluate` | |
| `reconcile` | `lib/janus/reconcile.py` | Comparing a work tree with its release baseline (pure) | `judge`, `gather` | |
| `checks` | `lib/janus/checks.py` | Proposing, approving and running checks; which checks discharge obligations | `propose`, `approved`, `run_all` | |
| `recover` | `lib/janus/recover.py` | Orphans, park options that change the work tree, `janus restore` | `request`, `park_option` | |
| `acceptance` | `lib/janus/acceptance.py` | Acceptance checks: one `acceptance.json` entry's rules, running it (beside a running instance), its line for a card | `problem`, `run`, `text` | Spec 23.5: checks.py was over its size cap; running a spec's examples is its own idea, apart from the repo's approved checks |
| `closing` | `lib/janus/closing.py` | `janus close`: discharge, the acceptance checks and their fail-on-base guard, whole-diff ratchets, the traceability table, the delta landing in the map | `close_request`, `guard`, `land_delta` | Spec 23.6: converge was a reviewer's reading; what it checked is now code, and code needs an owner |
| `ship` | `lib/janus/ship.py` | Ship prep, commit for me, commit detection, release detection, abandon and clean | `prep`, `detect` | |
| `prepare` | `lib/janus/prepare.py` | `janus prepare`: base at a fetch wait point, provisioning, the `Released` wait point | `request` | |
| `fetch` | `lib/janus/fetch.py` | The background fetcher, its rate limit, wait points, when a hook starts one | `start`, `wait` | |

## Knowledge, roles and money

| Concept | Owner | What only the owner does | Surface | Reason |
|---|---|---|---|---|
| `graph` | `lib/janus/graph.py`, `lib/janus/readers/`, `lib/janus/discovery.py` | Facts per repo, edges between repos, fan-out, neighbours; readers extract, discovery adds operator facts; inside a repo, the files near a feature | `edges`, `fanout`, `neighbours`, `neighbourhood` | |
| `fresh` | `lib/janus/fresh.py` | Whether a feature's scope is current; work tree snapshots for it | `fresh`, `snapshot_tree` | |
| `knowledge-cards` | `lib/janus/knowledge.py` | Deriving and reading cited cards, staleness; reading and writing a repo's `owners.json` | `cards`, `rules_for_order`, `map_rows` | |
| `ownership-map` | `lib/janus/owners.py` | The map's rows and their rules; who owns a file (longest path prefix); merging, staleness, the rows near a set of files | `validate`, `Tree`, `merge`, `near` | Spec 23.1: no module knew which concept owns which files |
| `definitions` | `lib/janus/definitions.py` | The top-level definitions of a source file, per language | `extract`, `added` | Spec 23.2: the conformance check and the map's surface both need them; the hygiene scan's unused check reads them here too |
| `import-edges` | `lib/janus/imports.py` | Which repository files a source file imports, per language; `unparsed` for a form it does not know | `edges`, `Files` | Spec 23.2: the graph had edges between repos only; planning needs the files a few imports away |
| `compat` | `lib/janus/compat.py`, `lib/janus/surface.py` | Exported surface, prediction, arming, discharge | `predict`, `arm` | |
| `pushback` | `lib/janus/pushback.py`, `lib/janus/decisions.py` | Reviewer items, admission, cards of questions, rulings | `compose`, `admit` | |
| `planning` | `lib/janus/planning.py`, `lib/janus/ingest.py`, `lib/janus/drafts.py`, `lib/janus/slices.py`, `lib/janus/tasks.py` | Planner and reviewer order text, draft validation and ingest, tasks and slices | `planner_spec`, `validate_tasks`, `draft_context` | |
| `judge` | `lib/janus/judge.py` | The judge's order and evidence rules | `pack`, `checkable` | |
| `spend` | `lib/janus/meter.py` | Prices, cost, the month roll-up, gates, projections | `ingest`, `gate`, `projected` | |
| `conductor` | `lib/janus/conductor.py`, `lib/janus/profiles.py` | The main session's model, context sensor, rotation advice; role profiles | `rotation`, `drift` | |
| `footprint` | `lib/janus/footprint.py` | The main checkout inventory and its allowed differences | `inventory`, `violations` | |
| `doctor` | `lib/janus/doctor.py` | Every environment check | `check_python`, `check_git` | |
| `hygiene-scan` | `lib/janus/hygiene.py` | The built-in scan of what a task added (duplicates, unused definitions) | `scan` | |
| `hooks` | `lib/janus/hook/`, `hooks/` | Parsing payloads, heartbeats, dispatch to handlers, rendering decisions; the shim | `Decision`, `pre_tool_use` | |
| `cli` | `lib/janus/cli.py`, `lib/janus/__init__.py`, `lib/janus/__main__.py`, `bin/` | The read-only verbs and the output of request verbs | `main`, `build_parser` | |
| `roles` | `agents/`, `skills/`, `workflows/` | The role files, the skill, the grant workflow | | |
| `data-tables` | `lib/janus/data/` | Prices, model families and presets as data: no price or preset appears in logic | | |

## Changes in progress

Before a change starts, it names the owners it will add top-level functions or classes to. A definition added since the base commit in any other owner fails `test_hygiene`. This is gate 2 of spec 23.3 applied to janus itself: decide who owns the new code before writing it. When the change lands, its rows stay as the record until the next change sets a new base.

Base: `2e8a503`

| Change | Owners it adds definitions to |
|---|---|
| G1: dogfood the ownership check | `definitions`, `ownership-map` |
| G2: the map | `definitions`, `ownership-map`, `import-edges`, `graph`, `knowledge-cards`, `planning`, `intake` |
| G3: gate 2, and the cuts | `ownership-map`, `planning`, `machine`, `orders`, `cards` |
| G4: gate 3a | `ownership-map`, `definitions`, `checks`, `stop-pipeline`, `git`, `judge` |
| G5: gate 1, gate 3b, the converge cut | `planning`, `checks`, `platform`, `closing`, `machine`, `knowledge-cards`, `cards` |
| Validation fixes: check time budgets, one definitions reader, close and unrequested names | `checks`, `stop-pipeline`, `closing` |
| Prepare in timed steps, with progress and resume; acceptance checks get their own owner | `checks`, `provision`, `prepare`, `acceptance` |

## How to use this map

- Adding code: find the concept's owner here first and add it there. If no row fits, add a row in the same commit, with its reason.
- Reviewing: a function that re-implements a row's "what only the owner does" outside the owner is a defect, even when the text is different (the line-level duplicate tools cannot see it).
- The size caps and the clone, dead-code and seam rules in `tests/unit/test_hygiene.py` keep the map true between reviews.
