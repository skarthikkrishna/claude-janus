# Janus v2 — implementation spec

Status: revision 2, 2026-12-06, after adversarial review. Operator answers recorded in section 1, not yet folded into the rest. Nothing built.
Companion files: [plan.md](../../plan.md) (why and what), [tasks.md](tasks.md) (work breakdown), [review.md](review.md) (the review's findings and what was done with each).

**How to read this.** plan.md stays the source for needs (N1–N10, M1–M3), operator decisions (U1–U10) and architecture. This file does not repeat it. It pins down what plan.md leaves loose enough that two builders would build different things: schemas, hook contracts, algorithms, and what happens on each side of every platform fork. Where this file departs from plan.md the departure is listed in section 2 and needs the operator's yes.

Tags: **[probed]** run against Claude Code 2.1.332 during planning; **[docs]** read in the official documentation by a review agent on 2026-12-06 (through a page extractor, so re-check wording before quoting); **[estimate]**; **[assumed]** nobody has checked. Anything about the platform not tagged [probed] has a fallback in section 19 or is marked as a blocker.

---

## 1. Operator answers to the open questions

Answered by the operator on 2026-12-06. Amendments AM1–AM19 were accepted in outline the same day ("look overall OK"); a line-by-line ruling is still P0-01.

**Not yet folded into the sections below.** The "Changes" column lists what each answer overturns in this revision. That rework is the first job of the next session, before any build task.

| Q | Answer | Changes to this spec |
|---|---|---|
| 1 OpenAI route | Ignore OpenAI. Later, janus should work with Codex; not now. | None now. Keep model ids and the agent-spawn path behind interfaces so a second agent CLI can be added. |
| 2 Conductor tier | Opus 5.5 at medium effort by default; the operator can choose differently. | 5.1 `conductor.tier` default becomes strong, medium effort. Section 15: the main session is now the largest cost line, so the context thresholds, the price-step guard and the projected cost must be recomputed for it. Verify mode's "weak conductor" risk in section 21 shrinks. |
| 3 Base ref, fetch | Base is the default remote branch. Janus fetches by itself. | Section 3 point 3 ("never contacts a remote") is wrong: `git fetch` of registered repos is allowed, and nothing else. `fresh()` (13.3) gains a fetch step with a timeout; a failed fetch is `UNVERIFIED`. Fetching moves remote-tracking refs, so the ref digest in section 11 must exclude janus's own fetches. The `release` card (6.2) no longer needs the operator to fetch. |
| 4 Where changes are made | Never on `main`. If the operator is already on a separate branch, ask whether a worktree is needed at all. | New in-place mode: when the main checkout is on a non-default branch, the intake card asks `Work here` or `Use a worktree`. In-place work breaks section 3 point 1 by design for that checkout, and needs its own reconciliation rules (the operator and the builder share a tree). Refuse in-place on the default branch always. |
| 5 Who commits | The operator runs `git commit`, or asks janus to. | Ship prep (17) gains `Commit for me` on a card: janus commits the evaluated tree with the drafted message, on the feature branch, never pushes. Removes "harness-made commits" from the not-in-any-task list; pushes and pull requests stay out. |
| 6 Sharing | Single operator for now; sharing may come later. | None. Keep the session, lease and meter records keyed so an operator id can be added. |
| 7 Python floor | 3.11. | Drop the bundled TOML subset reader and the no-`tomllib` test switch; `tomllib` is used directly. P0-08's 3.9 interpreter is not needed; the doctor's floor is 3.11. |

Three facts about where this is being built, which shape Phase 0:

- **The development machine is personal Linux on WSL2** with Python 3.14 only. Managed-policy probes and macOS behaviour cannot be checked here, and nothing here exercises the 3.9 code path unless an interpreter is added.
- **No remote push is allowed for this work**, so CI cannot run. Until that changes the platform matrix is a script the operator runs.
- **The planning evidence** (`scratch/v2-recon/`) is gitignored and exists only in the `janus-v2` worktree on this machine.

---

## 2. Proposed amendments to plan.md

Each is a change, not a clarification. The second group came out of the review.

| id | Amendment | Why | If rejected |
|---|---|---|---|
| AM1 | **Split Phase 0.** Probes whose answer changes Phase 1 code block Phase 1. The rest block the phase that consumes them (section 19). Probe 0.13 (managed policy) is asked for at once and reported before Phase 2, but does not block Phase 1. | Several probes need the operator's hands on three surfaces and one needs a managed machine. Every fork has a design on both sides. | Phase 0 stays one gate. |
| AM2 | **Orders are released by a hook-written file**, not a nonce injected with `updatedInput`. | Drops the dependency on probe 0.6 with the same fail-closed property. | Keep the nonce. |
| AM3 | **Verify is the baseline, rewrite where documented or probed.** Where a model relays harness content, the hook compares it with what it expects and denies a mismatch. Rewriting with `updatedInput` is used for `Agent` [probed] and `AskUserQuestion` [docs]; elsewhere only after a probe. | Verification needs nothing unprobed. | Each rewrite site waits for its probe. |
| AM4 | **No runner role.** The hook issues the grant's full token list; it reaches the workflow as `args` and is checked by the hook. | One fewer role; plan.md already made it conditional. | Keep the runner. |
| AM5 | **Request verbs.** The CLI never writes. A few exact command lines are recognised by `PreToolUse(Bash)`, which does the write and leaves output for the CLI to print. Those that change enforcement (`leave`, `recover`) only raise a card. | Reconciles "hooks are the only writers" with "agents call `janus order`". | No alternative found. |
| AM6 | **Role outputs are files in a draft directory, including the status.** | The final message is not the report once a hand-back tool is used [docs], and weak models decorate prose. | Parse the last message. |
| AM7 | **Turn caps are counted by the hook** per `agent_id`; frontmatter `maxTurns` [docs] is set as well. | Deterministic. | Frontmatter only. |
| AM8 | **`janus doctor` writes only machine-local files.** Model profiles are captured from the first real spawn of each role. | A doctor that spawns a session costs tokens and nests a session. | Doctor runs a headless spawn. |
| AM9 | **Main-checkout changes during an order are reported, not failed**, and must be acknowledged on the next approval card. Hard failures are limited to this feature's worktrees, refs and git config. | The operator works in main checkouts while a grant runs. | Every operator edit during a grant parks the task. |
| AM10 | **The v1 tree is deleted from this branch in the first build task.** | v1 and v2 collide on `hooks/hooks.json`, `skills/`, `plugin.json`; two enabled plugins with one name lose one set of hooks [docs]. | Build v2 in a subdirectory and move it. |
| AM11 | **Probes added:** 0.15 confirm `/janus` text in `UserPromptSubmit`; 0.16 parallel tool calls and hook ordering; 0.17 main-session cost of a one-agent workflow; 0.18 what the CLI process can learn about its caller, and an agent's shell working directory. | Binding, the ledger transaction, the stepwise driver and the builder's shell rule depend on them. | — |
| AM12 | **Every role gets `Bash` and `Write`**, fenced by the hook: non-builders may run only an exact `janus` verb and write only under their draft directory. | plan 4.5 gives reviewer, judge and cartographer read-only tools, with which they cannot fetch an order or return a result. | No workable alternative. |
| AM13 | **Builder shell commands must begin with `cd '<worktree>' && `**, and a short list of words (`push`, `commit`, `gh`, `remote`, `fetch`, `pull`) is denied. Both are string checks that fail closed. | An agent's shell starts in the session's directory, often a main checkout. Without the prefix an ordinary `npm test` breaks N4. This is a guard rail in front of reconciliation, not the boundary plan.md dropped. | Rely on reconciliation alone and accept writes into main checkouts being caught late. |
| AM14 | **Tests lock when the judge approves the task, and the lock is feature-wide.** | Locking at first green stops the builder acting on a judge's "tests are meaningless" reject; a per-task lock lets a later task weaken an earlier task's tests. | First green, per task. |
| AM15 | **Snapshot objects live in an object directory under the state home**, with the repository's store as an alternate. | Loose objects in the target repository are pruned by ordinary gc after about two weeks, losing rollback points; and it removes one N4 carve-out. | Loose objects in the repo, plus a keep-alive ref (which N4 forbids). |
| AM16 | **Size is chosen on the intake card**, with a recommended default, instead of computed. Medium against large is computed after design. | Nothing deterministic can size free text. It costs no extra touch. | A strong-tier sizing step, at token cost. |
| AM17 | **Line estimate is 11–13k**, not 9–10k. Phase 1 is about 3.3k, not 1.5k. | Summing the tasks, and adding what the review found missing. | — |
| AM18 | **`janus doctor` is built in stages** across Phases 1, 2, 3 and 7, not delivered whole in Phase 0. | Most of its checks have nothing to check until the thing they check exists. | — |
| AM19 | **Touch-saving merges:** one card for plan approval plus grant; one card per challenge round; ship confirmation detected from git instead of asked. | The walkthrough of the first draft gave about 26 touches on a 12-task feature against a target of 12–15. | Separate cards; targets missed. |

---

## 3. Definitions

**Zero footprint (N4), made testable.** For every registered repository with main checkout `C`:

1. The set of paths under `C` outside `C/.git/`, and their content hashes, are identical before and after any janus operation. Ignored and untracked files included.
2. `C/.git/config`, `C/.git/info/exclude`, `C/.git/hooks/` are byte-identical, and no ref outside the operator's branch pattern is created, moved or deleted. Remote-tracking refs do not change.
3. Janus never runs a command that contacts a remote, and denies agents the obvious ones (AM13).

Janus adds, inside `C/.git/` only: worktree registrations (`worktrees/<name>/`) and local branch refs matching the operator's branch pattern. Both show in `git worktree list` and `git branch`; neither reaches the remote. Snapshot objects do not go there (AM15). **[assumed]** this reading of N4 is acceptable; see section 21.

**Threat model.** As plan.md 4.15: a weak model cutting corners and a tired operator. Not in scope: a model deliberately attacking the harness as the same OS user, another plugin's hook answering a question, a second OS user.

**Actor.** The main thread of a session (no `agent_id` in the payload) or a role agent (`agent_id` present). Hook decisions are keyed on `(session_id, agent_id)`.

**Bound session.** A session with a lease file under `$CLAUDE_PLUGIN_DATA/sessions/`. A lease is `active` or `detached`; a detached lease is still bound and denies everything until `/janus` is typed.

**Live agent.** A `SubagentStart` recorded for the session with no matching `SubagentStop`, in a session whose own heartbeat is younger than 15 minutes.

---

## 4. Code layout

Standard library only, no network.

| Module | Responsibility | Budget |
|---|---|---|
| `paths.py` | State-root resolver. The only place a state path is built. | 120 |
| `store.py` | Atomic JSON, JSONL append, schema versions, migration runner. | 300 |
| `ledger.py` | Event envelope, `transact()`, fold, snapshot cache. | 300 |
| `machine.py` | The transition table of section 6 as data plus guards. Pure. | 550 |
| `hooks/` | One module per event; dispatch; decision output. | 1,100 |
| `session.py` | Binding, leases, detach, takeover, liveness, actors. | 300 |
| `orders.py` | Tokens, authorisation, release, compile, budgets, recovery. | 500 |
| `cards.py` | Construction within the tool's limits, canonical form, allow records, capture, epochs. | 450 |
| `gitx.py` | Every git call: argv only, timeouts, typed errors, snapshot object directory. | 400 |
| `reconcile.py` | Section 11. | 350 |
| `checks.py` | Check runner; the only other caller of `subprocess`. | 300 |
| `pushback.py` | Items, admission, topics, budget, decisions, undo. | 700 |
| `graph/` | Registry, extractors, subset readers, facts, edges, `fresh()`. | 2,600 |
| `knowledge.py` | Cards, citations, staleness. | 300 |
| `compat.py` | Exported surface, prediction, obligations, consumer search. | 850 |
| `meter.py` | Usage, prices, month roll-up, context sensor, profiles. | 600 |
| `render.py` | Eval card, status, digests, ship prep. | 400 |
| `cli.py` | Read-only verbs and request-verb output. | 300 |
| `doctor.py` | Section 18. | 450 |

About 10,900 lines of Python; with agents, skill, workflow, shim and probe kit, 11–13k (AM17).

Rules that hold across modules:

- `subprocess` is called only from `gitx.py` and `checks.py`, always with an argv list, never through a shell.
- Nothing outside `paths.py` joins a path under the state home.
- A hook handler is a function of `(payload, state home, environment)` returning a decision. That is what makes replay possible (section 20).
- Every guard that reads state and then appends does so inside `ledger.transact()` (5.3).

---

## 5. State home schemas

All JSON files carry `"schema": <int>`. Code whose schema is lower than the data's refuses to write and says "update the plugin". Migrations are forward-only, run by `store.py` under the ledger lock. If the state home is a git repository, janus writes its `.gitignore` at creation: `wt/`, `local/`, `objects/`.

### 5.1 Workspace

`workspace.json`:

```json
{ "schema": 1, "name": "acme",
  "repos": [ { "id": "billing-api", "remote": "github.com/acme/billing-api",
               "role": "service | library | infra | contract",
               "external_consumers": false, "base_ref": "origin/main",
               "branch_pattern": "feature/{slug}", "test_roots": ["src/test/"] } ],
  "conductor": { "tier": "economy", "enforce": false },
  "budget": { "monthly_usd": 2000, "share": 1.0 } }
```

`workspace.local.json` (never tracked): machine paths per repo. If a recorded path no longer holds a repository whose normalised remote matches, the disk wins: the repo is `missing` and anything touching it parks.

**Registration** is a state before any feature. The first `/janus` on a machine with no workspace scans the session's directory and its parent for repositories and shows a `register` card listing what it found with detected remote, default branch and role guess. Values the scan cannot supply, or gets wrong, are set with the `set` verb (7.5) before the card is approved.

### 5.2 Feature

`features/<slug>/feature.json`:

```json
{ "schema": 1, "id": "f3", "slug": "retry-budget", "size": "S | M | L", "preset": "standard",
  "repos": { "billing-api": { "worktree": "wt/retry-budget/billing-api", "branch": "feature/retry-budget", "base_commit": "<sha>" } },
  "delegation": { "standing": [] } }
```

Created by the intake card's answer: the id is the next integer, the slug is derived from the intake text's first words and made unique. A repo entry is added, and its worktree created, when the first slice that touches the repo enters `build`; not before. `base_commit` is the base ref at that moment, which is what lets a consumer repo start from a base that already contains the provider's release.

### 5.3 Ledger

`features/<slug>/ledger.jsonl`, one object per line:

```json
{ "seq": 41, "ts": "2026-12-06T21:11:04Z", "ev": "order_released",
  "session": "<session_id>", "actor": "main | <agent_id>", "code": "2.0.0", "data": { } }
```

**`transact(guard)`** is the only way to append. It takes an exclusive `fcntl.flock` on `ledger.lock`, folds to the tail, runs `guard(state)`, and if the guard returns events, appends them, `fsync`s, and releases. A guard that fails appends nothing. Slow work (`fresh()`, compiling an order, running checks) happens outside the lock; its result is re-validated by the guard inside it. Two hook processes that both think an order is free therefore cannot both release it.

- Only an appender holding the lock may treat an unparseable last line as a torn tail and move it to `local/torn/`. Readers ignore a partial last line.
- The state is a fold over the ledger. `local/snapshot.json` caches it with the sequence number it covers; deleting it is always safe.
- Side files (a compiled order, a card) are written after the event that announces them. A file without its event is ignored; an event without its file is repaired by recompiling.
- Corruption-evident, not tamper-proof. No hash chain.

Event catalogue. Every state change in section 6 is one of these.

| Group | Events |
|---|---|
| Lifecycle | `feature_created`, `resized`, `parked`, `resumed`, `abandoned`, `done` |
| Session | `bound`, `detached`, `lease_transferred`, `left`, `rotation_required` |
| Operator input | `intake_recorded`, `value_set`, `scope_changed`, `changes_requested` |
| Artifacts | `artifact_ingested` (kind, path, hash, epoch), `artifact_changed`, `artifact_restored` |
| Gates | `card_issued` (gate, epoch, card hash), `card_shown` (tool_use_id), `card_answered` (option), `card_unanswered`, `card_voided`, `gate_passed` (artifact hashes) |
| Pushback | `items_ingested`, `item_demoted`, `decision_recorded`, `decision_undone`, `topic_closed` |
| Orders | `order_authorised`, `order_released` (agent_id), `order_refused`, `order_completed` (status), `order_orphaned` |
| Build | `reconciled` (tree, verdict), `check_run` (id, tree, exit, duration, log hash), `tests_locked`, `stop_blocked`, `task_done`, `task_stale` |
| Grants | `grant_issued` (shape), `grant_ended` (reason) |
| Graph | `fresh_verdict` |
| Compat | `obligation_predicted`, `obligation_acknowledged`, `obligation_armed`, `obligation_discharged` |
| Ship | `ship_prepped` (repo, tree), `ship_committed` (repo, commit), `release_confirmed` (repo) |
| Spend | `usage_recorded` |

### 5.4 Slice and task

The planner's design draft is `design.md` plus `slices.json` (`[{ "n": 1, "repo": "billing-api", "depends_on_release_of": [] }]`) plus `tasks.jsonl`. **A slice belongs to one repository.** In a multi-repo feature, provider slices come first.

```json
{ "id": "t04", "slice": 1, "title": "…", "requirement_ids": ["R3"],
  "owns": ["src/retry/Budget.java"], "new": ["src/retry/BudgetTest.java"],
  "pointers": [ { "path": "src/retry/Policy.java", "lines": [10, 60], "why": "exemplar" } ],
  "checks": ["unit"], "check_args": ["BudgetTest"],
  "consumes_topics": ["retry-semantics"], "depends_on": ["t02"] }
```

- `owns` and `new` are paths or directory prefixes. No globs.
- The planner writes pointers as path and line range only. **The ingest hook stamps the blob sha.** A pointer into a file that a task it depends on owns is marked `late` and stamped at release from the worktree; the order says the code shown is post-dependency.
- At ingest: every task's `owns` is compared with the feature's test lock (a locked path needs a line on the plan card: "t07 reopens BudgetTest") and with the exported surface of repos that have fan-out (section 14, prediction).

### 5.5 Machine-local

`$CLAUDE_PLUGIN_DATA/` (deleted when the plugin is uninstalled [docs]; nothing durable lives here): `sessions/<session_id>.json` = `{ workspace, feature, state: active | detached, transferable, plugin_version }`; `heartbeat/<session_id>/<event>`; `agents/<session_id>.json` (open `SubagentStart`s).

State home `local/`: `orders/`, `drafts/<token>/`, `cards/`, `approved/` (copies of approved artifacts), `out/`, `logs/`, `meter/<yyyy-mm>.jsonl`, `profiles/<model>.json`, `torn/`, `env/<repo>.json`. State home `objects/<repo>/`: snapshot object directories (AM15).

---

## 6. State machine

A feature has: one **stage**, a **slice cursor**, a **ship record per repo** (`none | prepped | committed | released`), and possibly a **park** wrapping the stage. Transitions fire only inside `transact()` in a hook handler. One row per (stage, cause).

### 6.1 Small path (S)

| Stage | Cause | Guard | Next |
|---|---|---|---|
| — | intake card: `Start` with size S | workspace registered; repo resolved | `setup` if the repo has no approved recipe and checks, else `build` |
| `setup` | repo setup card: `Approve` | recipe ran; checks ran once | `build` |
| `build` | builder's order completed `done`, checks green | reconciled; diff within S caps | `diff_review` |
| `build` | diff over S caps, or `needs_decision` / `needs_context` twice | — | park `resize` |
| `diff_review` | diff card: `Approve` | no unacknowledged main-checkout change | `ship_prep` |
| `diff_review` | diff card: `Request changes` | — | `build`, attempt n+1, operator's text in the order |
| `ship_prep` | git shows a commit on the branch | committed tree equals evaluated tree, or checks re-run green on it | `done` |

The S task is synthesised by the hook: `owns: ["."]`, `checks` are the repo's approved defaults, no pointers. Its guard is the cap, not the ownership set. S caps: one repo, at most 5 files, at most 150 changed lines **[assumed]**; tuned in the beta. No planner, reviewer, judge or converge on the S path under the `standard` preset; `strict` adds the judge.

**Touches for S**, repo already set up: `/janus <description>` (1), intake card (2), diff card (3). First use on a machine adds the `register` card; first use of a repo adds the setup card. Those are per machine and per repo, and are not counted against plan 4.6's target of three.

### 6.2 Feature path (M, L)

| Stage | Cause | Guard | Next |
|---|---|---|---|
| — | intake card: `Start` with size "feature" | workspace registered | `spec` (planner order authorised) |
| `spec` | planner's spec ingested | size caps | `spec` (reviewer challenge authorised, unless preset `prototype`) |
| `spec` | items ingested | — | `spec` (challenge card pending, section 10) |
| `spec` | challenge card answered | all P0/P1 ruled | `spec` (planner delta order if rulings changed text; then spec approval card) |
| `spec` | spec card: `Approve` | epoch current; no open P0/P1 | `design` for slice 1 (planner order) |
| `spec` | spec card: `Request changes` | — | `spec`: next operator prompt is staged as the change text; planner attempt n+1 |
| `design` | design draft ingested | schema; pointers stamp; compat prediction run | `design` (challenge at slice 1, and later only if a topic the spec did not settle appears) |
| `design` | plan card: `Approve and run …` (9.1) | epoch; predicted obligations acknowledged on this card; `fresh()` current; budget and context gates open | `build` with the chosen grant |
| `design` | plan card: `Request changes` | — | `design`, planner attempt n+1 |
| `build` | every task of the slice `task_done` | — | `converge` (reviewer order), or `slice_ready` when preset `prototype` |
| `converge` | verdict: nothing remaining | no armed obligation | `slice_ready` |
| `converge` | verdict: remaining work | — | `design`, delta: the planner turns findings into tasks; the plan card's digest is the delta only. Always a card. |
| `slice_ready` | slice card: `Approve` (or automatic under a one-shot grant with no stop condition) | no unacknowledged main-checkout change | next slice `design`; or `ship_prep(repo)` if this was the repo's last slice |
| `slice_ready` | slice card: `Request changes` | — | `design`, delta from the operator's text |
| `ship_prep(repo)` | git shows a commit on the branch | committed tree equals evaluated tree, or checks re-run green | `awaiting_external(repo)` if a later slice lists this repo in `depends_on_release_of`; else next slice, or `done` when none remain |
| `awaiting_external(repo)` | release card: `Released and fetched` | the consumer repo's base ref moved since `ship_committed`, or the operator confirms no pin change is needed | next slice `design` |

Medium against large is computed when the first design is ingested: more than 15 tasks, or more than one repo, is L. An L feature cannot be given a one-shot grant (U6).

### 6.3 Parks

A park records `(reason, stage)`. Each reason has a fixed card. `Abandon` is on every park card and is omitted below.

| Reason | Options and where they lead |
|---|---|
| `check_failed` | `Retry with a note` (builder n+1, operator's next prompt in the order) · `I fixed it` (adopt hand edit, re-run checks) |
| `check_hung` | `Re-run` · `Raise the time box` (re-approval of the check) |
| `env_blocked` | `Re-run setup` · `Edit the recipe` (back to `setup`) |
| `test_defect` | `Unlock the named tests for this task` · `Retry with a note` |
| `needs_decision` | a reviewer order turns the builder's note into one item; then a question card (section 10) |
| `needs_context` | `Add pointers` (planner delta for that task) · `Retry with a note` |
| `judge_reject` (second) | `Retry with a note` · `Accept as is` (recorded as an override) |
| `turn_cap` | `Retry` · `Split the task` (planner delta) |
| `obligation_armed` beyond what was acknowledged | `Acknowledge with a migration note` (staged by `set note:`) · `Rework` |
| `irreversible` (push detected, deletion class, …) | `Acknowledge` · `Roll back the task` |
| `fresh_unverified`, `repo_missing` | `Re-check` |
| `artifact_edited` (approved artifact changed on disk) | `Re-open the gate with my edit` · `Restore the approved version` |
| `scope_changed` | none: goes straight to `spec` with a planner delta order (7.5) |
| `budget_80` | `Continue` · `Switch strong roles to economy` |
| `budget_100`, `context_hard`, `permission_mode` | `Re-check` after the operator has acted |
| `resize` | `Re-size to a feature` (diff kept, go to `spec`) · `Raise the cap for this change` |
| `operator_stop`, `denials` | `Resume` |
| `worktree_missing` | `Re-create at the last snapshot` |

A card that gets no answer leaves the gate pending. The next action becomes "wait for the operator"; nothing re-asks until the operator sends a prompt. That is what "silence parks" means here: nothing moves, and nothing loops.

---

## 7. Hooks

### 7.1 The shim

`hooks/hooks.json` routes every event to `hooks/shim.sh <event>`, located through `CLAUDE_PLUGIN_ROOT`. POSIX `sh`:

1. Read stdin once into a variable.
2. Pass to Python if any holds: a lease file exists for the payload's `session_id` (extracted with `sed`); the event is `UserPromptSubmit` and the prompt begins `/janus`; the payload contains `janus ` followed by a request verb; the payload contains the state home's path, `.janus/` or `JANUS_HOME`.
3. Otherwise exit 0.

The check in step 2 is conservative on purpose: a false positive costs one Python start, a false negative loses enforcement. Target under 10 ms median on the exit path; a test reports the figure and fails above 30 ms.

`hooks.json` sets `onFailure: "block"` on `PreToolUse` entries: a hook that crashes, times out, cannot start or prints bad output then denies the call [docs]. It has no effect on `Stop` and `SubagentStop` [docs]; those rely on 7.3. Hook timeouts are set explicitly: 15 s for `PreToolUse`, `PostToolUse`, `UserPromptSubmit`; for `SubagentStop`, the largest approved check time box plus 60 s. The handler keeps its own deadline 30 s inside the hook's, because a hook that times out lets the action proceed [docs].

### 7.2 Handlers

| Event | Actor | What the handler does |
|---|---|---|
| `SessionStart` | main | If a lease exists for this session id (a resume): emit the rehydration summary as `additionalContext`, at most 3,000 characters, rendered from the ledger. |
| `UserPromptSubmit` | main | `/janus [text]`: bind (16.1). Otherwise, in a bound session: provenance (7.4); verbs (7.5); staging of a requested text (intake, change text, note). Otherwise pass through with one line of `additionalContext` naming the next action and a `systemMessage` status line. |
| `PreToolUse` | main, bound | Allowlist (7.6). Request verbs. Card show (section 9). |
| `PreToolUse` | agent, bound session | No held order: only `Bash` with exactly `janus order <token>` is considered (8.2); everything else is denied. Holding an order: write scope, shell rules, turn counter (8.5). |
| `PreToolUse` | unbound | Deny file-tool writes under the state home and `Bash` naming it, unless the command is a `janus` verb. |
| `PostToolUse` | main | `AskUserQuestion`: capture (9.2). |
| `SubagentStart` | agent | Record `(agent_id, agent_type)` as open. |
| `SubagentStop` | agent | Not a janus role (the platform fires this for its own internal agents too [docs]): allow. No held order: allow, log. Holding an order: the stop pipeline (8.4). |
| `Stop` | main | Record main-thread usage. If `next` is something the main session must do (not "wait for the operator", not "wait for an agent") and the continue counter since the last operator prompt is under 5: block with that action. Otherwise allow. |
| `PreCompact` | main | Record it; the context sensor treats the session as past its soft threshold. |
| `SessionEnd` | main | Best effort within 1.5 s [docs]: touch a marker. Nothing depends on it. The lease is **not** released, so a resumed session is still bound. |

Each handler writes `heartbeat/<session_id>/<event>` on entry and on clean exit.

### 7.3 What "fail closed" covers

**If hook code does not run, no order can be obtained and no gate can pass.** Three mechanisms, none a platform promise:

- An order's content exists only after `PreToolUse` compiles it; the CLI compiles nothing.
- A gate passes only on `card_answered`, which `PostToolUse` appends only when it finds the `card_shown` record that `PreToolUse` wrote for the same `tool_use_id` (9.2). A question the hook did not put on screen cannot pass a gate, whatever the operator clicks.
- The CLI, finding no heartbeat for any bound session in the last hour, says `hooks are not running: run janus doctor` and exits 3 for every verb except `doctor`.

A handler that raises is caught at the top level, logged, and denies (`PreToolUse`) or blocks (`Stop`, `SubagentStop`). A handler killed mid-run leaves an order released and not completed; that is an orphan with a recovery path that does not discard work (8.2).

What this does **not** cover, stated plainly: a session whose lease was removed by `leave` is unenforced by design; an agent's `Bash` is fenced only by the string rules of AM13 and by reconciliation afterwards.

### 7.4 Provenance

`UserPromptSubmit` also fires for a finishing background agent, a scheduled task, a loop iteration and a message from another session, with no origin field in the payload [docs, probed]. A prompt is **operator-origin** only when all hold: no `agent_id`; the text does not begin with a platform wrapper tag; **and the transcript row for this prompt is found at hook time** and carries no `origin.kind` and no `promptSource: system`. A row that is absent or late means "not operator".

Until probe 0.3 passes on a surface, typed state-changing verbs on that surface raise a confirm card instead of acting. Read-only verbs and `stop` always act.

### 7.5 Verbs

Whole message, exact grammar, no prefix matching. Read-only verbs block the prompt with `suppressOriginalPrompt` [docs] and show their text; no model turn.

| Verb | Effect | Operator origin needed |
|---|---|---|
| `status`, `why <id>` | Show. | no |
| `stop` | End the grant; park `operator_stop`. | no (fails safe) |
| `go` | Stepwise: authorise the next task. Never crosses a gate. | yes, else confirm card |
| `set <field>: <value>` | Stage an operator-supplied value: repo path, base ref, branch pattern, role, check argv (split with `shlex`, never run through a shell), recipe file, migration note, discovery list. Shown back on the card that consumes it. | yes, else confirm card |
| `scope: <text>` | Confirm card; on yes: `scope_changed`, grant ended, spec epoch bumped, stage `spec`, planner delta order, tasks whose `requirement_ids` the delta touches marked stale. | the card is the commitment |
| `undo <id>`, `defer <id>` | Confirm card. | the card is the commitment |
| `approve <gate>` | Typed fallback, plan 4.7. Off unless the doctor holds a passing provenance self-test for this surface and version. | yes |

The status line the operator sees always ends with the verbs that make sense now, so nobody has to remember them: for example `…  |  scope: <text> to change scope · stop`.

Free text that is not a verb goes to the main session. The skill tells it to answer questions from what `janus status` prints and, for anything that sounds like a change, to reply with the `scope:` line to type. That reply is prose and can be wrong; nothing is recorded from it.

### 7.6 Main-thread allowlist in a bound session

Allowed: `Bash` whose command is exactly one `janus` verb with arguments from `[A-Za-z0-9_.:/=-]`; `Agent` with a janus role and a prompt equal to the authorised token; `Workflow` named `janus:slice` with args equal to the current grant's; `AskUserQuestion` when a card is pending (its content is replaced, section 9); `Read` under the feature's state directory.

Denied, with one line naming the single legal next action: everything else. Plan mode is refused in a bound session, because a hook's allow has no effect there [docs]. Three denials of the same rule in one turn park the feature (`denials`).

Reading code in the bound main session is not allowed; that is how a conductor fills its context. The operator who wants a free conversation opens another session. `/janus leave` raises a confirm card, is refused while an order is released or a workflow is running, and on yes removes the lease.

### 7.7 Permission prompts

For an in-scope call the handler returns `permissionDecision: "allow"`, which skips the prompt [docs] and keeps "don't ask again" from writing a settings file into a repository [docs]. Exceptions the platform always prompts for (recursive deletion of critical paths, explicit ask rules) [docs] surface to the operator; that is acceptable. Builder shell commands that hit the AM13 word list are denied, not allowed.

Until probe 0.1 shows hook denials hold in bypass, auto, accept-edits and don't-ask modes, a bound session in one of those modes parks with `permission_mode`.

---

## 8. Orders and role agents

### 8.1 Tokens

`<feature>.<scope>.<task>.<role><attempt>`, for example `f3.s1.t04.b2`. Role letters: `p` planner, `r` reviewer, `b` builder, `j` judge, `c` cartographer. Tokens are issued by the hook and carried verbatim by whoever relays them. Nobody derives a token.

### 8.2 Authorisation, release, recovery

A feature has **at most one authorised order and at most one live holder**.

When an agent with no held order calls `janus order <token>`:

1. Outside the lock: `fresh(scope)` (section 13); compile the order; check budgets.
2. Inside `transact()`: the token is the authorised one; `agent_type` matches its role; no `order_released` exists for it; the session's lease is active for this feature; the permission mode is acceptable; the freshness stamp from step 1 still holds; approved artifacts still hash to their `gate_passed` values (else park `artifact_edited`); the worktree equals the last snapshot (else the hand-edit card, section 11). Append `order_released` with the `agent_id`.
3. Write `local/orders/<token>.txt`; allow the call. The CLI prints the file.

Any failure: append `order_refused` and **deny** the call with the reason and the sentence `stop now`. The CLI is never reached, so it never needs to know who called it. An agent with no held order can do nothing else, and its `SubagentStop` is allowed and logged. The draft directory `local/drafts/<token>/` is created at `order_authorised`.

**Orphans.** An order released and not completed, with no live holder. `janus next` reports it, and the main session's next action is the request verb `janus recover <feature>`, which raises a `recover` card:

- `Finish the stop pipeline` — offered when the worktree's tree equals the last `reconciled` tree or no reconcile was recorded; the pipeline runs from where the ledger shows it stopped. Finished work is kept.
- `Roll back and retry` — restore the task's base snapshot, authorise attempt n+1.

`recover` is refused while the holder is live. A `SubagentStop` for an order already orphaned or completed is a no-op.

### 8.3 Compilation

```
ROLE builder   TASK f3.s1.t04   ATTEMPT 2
WORKTREE /abs/…/wt/retry-budget/billing-api
EVERY SHELL COMMAND STARTS: cd '/abs/…/wt/retry-budget/billing-api' &&
YOU MAY EDIT: src/retry/Budget.java   NEW: src/retry/BudgetTest.java
DO: <task title and acceptance>
PREVIOUS ATTEMPT: <check excerpt, judge evidence or operator note, when attempt > 1>
RULES: <at most 12 lines from knowledge cards, each with path@blob>
CONTEXT: <inlined code per pointer, with path and line numbers; late pointers marked>
DONE WHEN: <check ids and what they run>
FINISH: write <draft>/status.json, then stop.
```

Budgets in characters, converted with a characters-per-token factor from the model profile (the standard library has no tokeniser): instruction part 1,500 tokens, inlined code 2,500. Over budget fails the release with a reason; nothing is truncated. A stale knowledge card is left out and named.

`status.json` per role:

| Role | Shape |
|---|---|
| builder | `{ "status": "done | needs_decision | needs_context | test_defect | env_blocked", "note": "…" }` |
| judge | `{ "status": "approve | reject | concern", "evidence": [ { "command": "…" } or { "requirement": "R3", "file": "…", "line": 41 } ], "note": "…" }` |
| planner, reviewer, cartographer | `{ "status": "done | needs_context", "note": "…" }`, plus their draft files |

`turn_cap` and `wrong_output` are assigned by the hook, never written by an agent.

### 8.4 The stop pipeline

`SubagentStop` for an agent holding a released order. Each step appends its event before the next begins, so a killed handler can be resumed from the ledger.

1. **Spend.** Sum usage by message id from `agent_transcript_path`; append `usage_recorded`. Unreadable: charge the role's ceiling. First, so failed and hung attempts are metered.
2. **Status.** Read `status.json`. Missing or invalid: block once with the exact shape.
3. **Ingest drafts** (non-builders): validate against the artifact's schema and caps, copy into the feature directory, append `artifact_ingested`. Invalid: block once with the error.
4. **Reconcile** (builder; section 11). Violation: block once with the paths.
5. **Checks** (builder; section 12), on the reconciled tree, recorded with that tree's hash. Failure: block once with at most 600 characters. Timeout: park `check_hung`, no retry.
6. **Re-snapshot** after checks, so what a check wrote is not later mistaken for a hand edit. Paths the checks added are recorded as `check_output` and are not owned by anyone.
7. **Advance.** Append `order_completed` and the machine's next event; authorise the next order if the stage allows.

One block per order across steps 2–5, counted on the order and cross-checked with `stop_hook_active` [docs]. After a second failure: `wrong_output` (steps 2–4) or park `check_failed` (step 5).

A block on `SubagentStop` returns the reason to the agent and it continues [docs]; probe 0.7 confirms this for workflow agents. If it does not hold there, the retry is a new attempt with the excerpt in the order.

**Checks run inside the handler.** The platform default hook timeout is 600 s and can be set per hook [docs]. A check whose approved time box exceeds what a hook may run (the maximum is undocumented; probe 0.7 measures it) uses the detached form: the handler starts the check as a detached process, blocks with `run: janus wait <id>` (not counted against the one block), and the following `SubagentStop` re-computes the tree and accepts the result only if it equals the tree the check ran on; otherwise it runs the check again.

### 8.5 Role files and fences

`agents/<role>.md`, under 1,600 characters each: what the role is, the first action (`janus order` plus the prompt it was given), the finishing action. Frontmatter: `tools`, `model`, `effort`, `maxTurns`, `omitClaudeMd` [docs]. `permissionMode` and `hooks` in frontmatter are ignored for plugin agents [docs] and are not used.

Fences, enforced in `PreToolUse` for an agent holding an order:

| | Builder | Planner, reviewer, judge, cartographer |
|---|---|---|
| File-tool writes | real path under its worktree and inside `owns` or `new`, or under its draft directory | under its draft directory only |
| `Bash` | must start with `cd '<worktree>' && `; must not contain a word from the AM13 list; otherwise unparsed | exactly one `janus` verb |
| Reads | anywhere under its worktree and the feature's state directory | the worktrees of the feature, read-only, and the feature's state directory |
| Turn cap (hook-counted) | 40 | planner 30, reviewer 25, judge 12, cartographer 30 |

At the cap the handler denies with `write status.json and stop`; the status is recorded as `turn_cap`.

---

## 9. Cards and approvals

### 9.1 Card

A card is the canonical JSON of one `AskUserQuestion` call. The tool's limits bound every card: at most 4 questions, 2 to 4 options each, a header of at most 12 characters [probed from the tool's schema in a 2.1.332 session]. `render.py` builds within them and a test enforces them.

| Kind | Questions and fixed option labels |
|---|---|
| `register` | `Register these` · `Not now` |
| `intake` | Size: `Small fix` · `Feature`. Preset: `Standard` · `Prototype` · `Strict`. Standing delegation: `Ask me` · `Decide reversible things for me`. |
| `setup` | Recipe and checks for one repo, shown as argv: `Approve` · `Not now` |
| `challenge` | Up to 3 reviewer questions (each: up to 3 options plus `You decide`, the last only if reversible), and a fourth question when more items remain: `Accept all recommendations` · `Go through them` |
| `approve` (spec, diff, slice) | `Approve` · `Request changes` · `Park` |
| `plan` | `Approve and run to ship prep` (S, M) · `Approve and run this slice` · `Approve, stepwise` · `Request changes`. The digest lists predicted compatibility obligations and reopened test locks; approving acknowledges them. |
| `park` | per reason, 6.3 |
| `recover`, `confirm`, `release`, `takeover`, `abandon` | two or three fixed labels each |

Irreversible items always take interactive question slots first and never appear behind `Accept all recommendations`. If there are more than three, further challenge cards follow.

### 9.2 Issue, show, capture

1. The handler that reaches a gate appends `card_issued` (gate, epoch, card hash) and stores the card.
2. The main session's next action is "call `AskUserQuestion`". What it puts in the call does not matter.
3. `PreToolUse(AskUserQuestion)`: if a card is pending, replace the input with the card (`updatedInput` with allow [docs]) and append `card_shown` with the `tool_use_id`. If none is pending, deny. If probe 0.2 shows replacement does not work on a surface, the fallback is verify mode there: the main session runs `janus card <feature>` and passes its output; a mismatch is denied.
4. `PostToolUse(AskUserQuestion)`, inside `transact()`: a `card_shown` exists for this `tool_use_id`; the gate's epoch is unchanged; the artifact hashes equal those in the card; the answer is one of the fixed labels. Then `card_answered`. Anything else is discarded with a visible reason: free text is treated as `Request changes`; no answer is `card_unanswered`.

**The answer-timeout setting.** If `askUserQuestionTimeout` is set (user or managed settings), a dialog closes itself, submits whatever was selected, and tells the model to proceed on its own judgment [docs]. Cards have no preselected option, but what the tool result looks like in that case is undocumented. So: the doctor reads the setting; while it is set and probe 0.2 has not shown a timeout to be distinguishable from a click, `approve`, `plan` and `challenge` cards are not issued and the feature parks with the reason.

Before a card about an artifact, the artifact's path goes to the status channel so the operator can open it.

### 9.3 Epochs and edits

Each gate has an integer epoch. A change to the gate's artifact bumps it and voids a pending card. Edits made outside janus are found by hash at three points: when a card is shown, when it is answered, and, for artifacts already approved, at every order release and at converge (8.2). An approved copy is kept under `local/approved/` so `Restore the approved version` is possible.

### 9.4 What cannot approve

No CLI verb. No sub-agent: it has no `AskUserQuestion` [docs]. No permission mode: none auto-answers it [docs]. No background completion, scheduled prompt or cross-session message: they produce prompts, and the typed fallback needs a positive operator-origin transcript row. No question the hook did not show. Phase 3's exit runs the first four against a pending gate, in replay and live.

---

## 10. Pushback

Reviewer item (`items.json`, a list):

```json
{ "topic": "retry-semantics", "severity": "P0 | P1 | P2", "kind": "gap | fork | risk | contradiction",
  "anchor": "R3", "outcomes": ["…", "…"], "question": "…", "why": "…",
  "options": [ { "label": "…", "pros": "…", "cons": "…" } ], "recommend": 0, "reversible": true }
```

At ingest, in code:

1. **Shape.** More than 3 options: rejected at ingest (one block for the reviewer to fix).
2. **Admission.** P0/P1 without a resolvable anchor or two distinct outcomes is demoted to P2.
3. **Topics.** An item on a closed topic is dropped and counted. A second round admits only items whose anchor text changed.
4. **Irreversible classes** force `reversible: false`: exported surface with consumers, migration paths, deletions, declared security paths.
5. **Standing delegation** rules reversible items in its classes, origin `delegated`.
6. **Budget.** Irreversible first, then by severity and number of consuming tasks. Up to three go on the `challenge` card as questions; remaining P0/P1 sit behind its fourth question. P2 is ruled by recommendation, origin `auto`.

One challenge round is therefore one card in the common case.

Decision record, `undo`, dependency blocking and metrics are as plan.md 4.6: an open question blocks only orders whose task consumes its topic; `undo` marks consuming tasks stale; `janus status --pushback` shows asked, demoted, dropped, auto-ruled, delegated, overridden, undone.

A builder's `needs_decision` carries only a note. The hook authorises a small reviewer order whose input is the note and the task; its output is one item, which goes through the same steps.

---

## 11. Reconciliation

Run in the stop pipeline for a builder, before an order is released, and at ship prep.

Recorded at `order_released`: base commit; last snapshot tree; tree hashes of the feature's other worktrees; for each repo of the feature, a digest of `git for-each-ref` over all namespaces and a hash of `.git/config`; for each main checkout, `HEAD`, index tree, and a hash of `status --porcelain --ignored`.

Snapshots: with `GIT_INDEX_FILE` pointing at a fresh file under `local/`, `GIT_OBJECT_DIRECTORY` at `objects/<repo>/` under the state home and `GIT_ALTERNATE_OBJECT_DIRECTORIES` at the repository's own store, `read-tree <base>`, `add -A`, `write-tree`. Nothing is written into the repository; assume-unchanged and skip-worktree files are seen.

At stop:

1. Worktree `HEAD` equals the base commit, else `head_moved`.
2. Take the snapshot. `diff-tree -r --name-status <previous snapshot> <tree>`: every path under `owns`, or under `new` and an addition, else `outside_ownership`.
3. No path in the **feature's** test lock changed, unless this task's plan line reopened it, else `test_edited`.
4. The feature's other worktrees are unchanged; the ref digest and config hash of each feature repo are unchanged, else `foreign_change`. A new remote-tracking ref or changed config parks at once as `irreversible`: something was pushed or reconfigured.
5. Main-checkout fingerprints: a difference is recorded as `main_checkout_changed` with the paths `status` shows, appears on the eval card, and must be acknowledged on the next approval card (AM9). It catches new untracked and newly ignored top-level paths; it does not see content changes inside directories that were already ignored. The doctor's full inventory check does.

Rollback to a snapshot: `read-tree`, `checkout-index -a -f`, and removal of paths not in the tree, in the worktree only.

**Hand edits.** If the worktree differs from the last snapshot when an order is about to be released, a `confirm` card offers adopt (new snapshot) or exclude (roll back).

**Test lock.** When the judge approves a task (or at `task_done` where the preset has no judge), the blob shas of files under the repo's `test_roots` that the task added or changed join the feature's lock set.

---

## 12. Checks

A check is `{ id, repo, argv, slots, timeout_s }`, approved on the repo's `setup` card and stored with its hash. An unapproved or changed check does not run.

- **Proposal.** At a repo's first touch the hook proposes checks from its manifests with a small table: `package.json` scripts `test`, `lint`, `typecheck`; Maven wrapper or `mvn` with `test`; Gradle wrapper with `test`; `pytest` when configured in `pyproject.toml` or `pytest.ini`. Nothing found: the card says so and the operator supplies one with `set check: <argv>`.
- `argv` is a list. Slots are filled from the task's `check_args`, one whole argv element each, validated against `[A-Za-z0-9_./:#-]+`.
- Run in the worktree as its own process group; on timeout `SIGTERM`, then `SIGKILL` after 5 s.
- Output to `local/logs/`, capped at 2 MB; the ledger gets exit code, duration, tree hash and log hash.
- **Environment.** If probe 0.11 shows hook processes lack the toolchain environment on a surface, the repo's setup includes one fixed builder order that runs `cd '<worktree>' && env -0 > <draft>/env` ; the hook stores it as `local/env/<repo>.json` (names on an allow-list pattern only, no values logged) and replays it for checks.

Assertion-presence: a per-ecosystem pattern over added test files, at least one assertion per added test function. A tripwire for empty tests, labelled as such on the eval card.

---

## 13. Graph and freshness

### 13.1 Facts

`graph/facts/<repo>.jsonl`: `{ repo, path, blob, kind, key, value, reliability }`, `kind` in `provides | requires | module | contract | declared_key | unparsed`. `graph/index.json`: `{ repo: { commit, extractor_versions } }`. Edges are the join of `requires.key` to `provides.key`, computed on demand. Extraction is a pure function of `(path, blob content)`, cached by blob sha, reading only `git show <commit>:<path>`.

### 13.2 Readers

| Reader | Covers | Yields `unparsed` on |
|---|---|---|
| XML | `pom.xml`: coordinates, in-workspace parent chain, modules, dependencies, dependencyManagement, same-file and parent properties | environment-activated profiles; BOM imports from outside the workspace |
| Gradle (patterns over known forms) | settings includes; version catalogs; `group`/`version`; string and catalog dependency notations | dependencies declared through code |
| JSON | `package.json`, workspaces, lockfile, `tsconfig` paths | — |
| TOML subset | `pyproject.toml` (PEP 621, Poetry), catalogs | multiline literal edge cases, dates |
| Requirements | `requirements*.txt`, includes, VCS and path references | — |
| YAML subset | OpenAPI (`info`, `servers`, `paths` keys, `$ref`), compose (`services`, `image`, `depends_on`, `environment` keys) | anchors, aliases, tags, nested flow style, multi-document |
| HCL subset | Terraform `module` (`source`, `version`), `required_providers` | expressions, `for_each`, heredocs |
| Proto | `package`, `import`, `service`, `rpc`, `message` | — |
| Declared keys | operator-declared strings, by `git grep <commit>` | — |

A reader that meets anything outside its subset stops and emits one `unparsed` fact with the reason. Any `unparsed` manifest makes that repo's fan-out `unknown`. Each reader has a corpus and a property test: expectation reproduced, or `unparsed`; never a wrong fact.

### 13.3 `fresh(scope)`

```
for repo in scope (feature repos + graph neighbours):
    base = rev-parse <base_ref>                        # any git error -> UNVERIFIED
    if base != index[repo].commit:
        if index.commit is an ancestor of base:
            re-extract the graph-relevant paths in diff-tree(index.commit, base)
        else:
            re-extract the repo in full
    if repo has a feature worktree:
        tree = snapshot tree of the worktree
        if tree != overlay[repo].tree: re-extract changed graph-relevant paths into the overlay
mark knowledge-card lines stale where the cited path@blob no longer matches
verdict CURRENT, stamp {repo: (commit, overlay tree)}
```

The stamp is re-checked inside the release transaction with one `rev-parse` per repo and one tree hash per worktree.

**Before the graph exists** (Phases 1–3) `fresh()` has the same interface and a smaller body: scope is the feature's repos, it resolves the base ref and the worktree tree, returns `UNVERIFIED` on any git error, and produces the stamp. Phase 4 replaces the body.

### 13.4 Knowledge cards

`knowledge/<repo>/<kind>.md`, kinds `commands`, `tests`, `style`, `rules`, `reuse`; at most 40 lines; every line ends `[path@blob]`. `commands` and `tests` come from manifests and the approved checks. `style`, `rules`, `reuse` are written by the cartographer, whose order is authorised once per repo when a feature-path slice first touches it, before that slice's design. A line without evidence is rejected at ingest; a line whose citation no longer matches is withheld. Re-derivation is a cartographer order the operator asks for from the status line, never automatic.

---

## 14. Compatibility

- **Exported surface** per ecosystem: JVM public and protected signatures by line-level scan (declared low reliability); JS/TS `exports` and exported declarations of entry points; Python `__all__` and top-level names of public modules; OpenAPI paths and schemas; proto messages, fields, services; Terraform variables and outputs; declared keys.
- **Prediction, at design ingest.** A task whose `owns` covers files that carry exported surface, in a repo whose fan-out is known and above zero or unknown, or which is a provider or has external consumers, records `obligation_predicted`. The plan card lists them with the consumers found; approving the card acknowledges them and takes the migration note (`set note:`).
- **Arming, at build.** The task's actual surface diff is computed in the stop pipeline. Removals and signature changes inside what was acknowledged pass. Anything beyond it parks `obligation_armed`.
- **Discharge**, per (repo, slice), at converge: an ecosystem checker the repo already runs as one of its approved checks; otherwise `git grep` of each changed exported name in each consumer at its base commit; otherwise the operator's consumer build, as a check. Zero hits discharges. Hits are listed on the slice card against the acknowledged migration note.
- Unknown fan-out or external consumers are never discharged by search; they stay acknowledged-with-note and are named at ship prep.

---

## 15. Meter, context and routing

- **Usage** from transcripts: the agent's at `SubagentStop` step 1, the main thread's at `Stop`. De-duplicated by message id. Cost from `lib/janus/data/prices.json`, keyed by resolved model and token class including the prompt-size step, with a "checked on" date. No price appears in logic.
- **Projected cost** is shown on the plan card: tasks × the role profile's measured mean, per tier.
- **Month roll-up** in `local/meter/`. Gates at 80% and 100% of `monthly_usd × share`. Strong-tier runs are count-capped per stage (2 challenge rounds at spec, 2 at design, 2 converge per slice); a revision the operator asked for is metered but not counted.
- The meter sees this machine's bound sessions and their agents only, and its 5% accuracy claim covers the direct route only; a gateway's usage shape is unknown until probe 0.12's second part. `status` says both.
- **Context sensor**: `input + cache_read + cache_creation` of the last main-thread assistant row [probed], behind a schema self-test at bind. Fallback: hook-kept byte counters times the profile's factor. Soft threshold warns on the status line. Hard threshold appends `rotation_required`, marks the lease transferable, denies new spawns and workflows, and tells the operator to open a new session and type `/janus`.
- **Profiles** `local/profiles/<model>.json`, captured at the first spawn that resolves to the model: price class, step size, thresholds, characters-per-token factor, calibration results.
- A role whose (model, effort) has no passing calibration runs with an "uncalibrated" mark on the eval card.

---

## 16. Drivers

### 16.1 Dialogue driver

The main session, held to 7.6. The skill is at most 4,000 characters: do what `janus next <feature>` prints; when told to ask, call `AskUserQuestion`; never write. The `Stop` hook keeps it moving whenever `next` is its job (7.2), so progress outside a grant does not depend on the model remembering to continue.

`janus next` prints exactly one of: ask (a card is pending); start the workflow with these args; spawn this role with this token; run this request verb; wait for the operator; wait for an agent.

**Binding** happens in `UserPromptSubmit` when the prompt begins `/janus` [docs: the hook receives the line as typed; probe 0.15 confirms]. No model turn is needed to bind. Cases:

- No workspace: start registration.
- `/janus <text>` with no open feature, or with `new` as the first word: stage the text as intake and issue the intake card. If the text names exactly one registered repo id, that is the repo; otherwise the card's digest asks for `set repo: <id>`.
- One open feature: bind to it. Several: a choosing card (the four most recent; others by `/janus <slug>`).
- Another session holds the lease: if it is `transferable`, or has no heartbeat for 15 minutes and no live agent, the lease moves without a card. Otherwise a `takeover` card; on yes the old lease becomes `detached`, and its session denies everything.

### 16.2 Grant driver

`workflows/slice.js`, run as `janus:slice`. Its `args` are produced by the hook when the grant starts or resumes and printed by `janus next`: the remaining work as issued tokens.

```json
{ "grant": "g7",
  "steps": [ { "b": "f3.s1.t03.b2", "j": "f3.s1.t03.j1", "rb": "f3.s1.t03.b3", "rj": "f3.s1.t03.j2" },
             { "b": "f3.s1.t04.b1", "j": "f3.s1.t04.j1", "rb": "f3.s1.t04.b2", "rj": "f3.s1.t04.j2" } ],
  "converge": "f3.s1.cv.r1" }
```

```
for s in args.steps:
    r = agent(s.b, {agentType: "janus:builder"})        # prompt = the token, nothing else
    if r.status != "done": return
    if s.j:
        v = agent(s.j, {agentType: "janus:judge"})
        if v.status == "reject":
            agent(s.rb, {agentType: "janus:builder"}); v = agent(s.rj, {agentType: "janus:judge"})
        if v.status == "reject": return
if args.converge: agent(args.converge, {agentType: "janus:reviewer"})
```

`agentType`, `model` and `effort` in `agent()` options are [probed]. `PreToolUse(Workflow)` allows only this name with args equal to the grant's current args; an inline script is denied.

The script's view of a status is model output and is not trusted. If it runs ahead of the ledger its next agent is denied at `janus order` and the script stops; if it stops early, `janus next` simply offers the workflow again with fresh args. Either way the cost is one economy spawn or one main turn. A resumed grant never re-requests a finished task because the args are rebuilt from the ledger.

A one-shot grant (`Approve and run to ship prep`) covers every slice of an S or M feature: all slice designs are produced and approved on the one plan card; at each `slice_ready` the hook passes the slice gate itself unless a stop condition of plan 4.12 fired or a main-checkout change is unacknowledged; the main session starts the next slice's workflow.

Stepwise mode uses one direct `Agent` spawn per task. Probe 0.17 decides whether a one-step workflow replaces it.

No parallelism.

---

## 17. Worktrees, shipping, lifecycle

- **Create**, when a slice first builds in a repo: `git worktree add -b <branch> <state home>/wt/<slug>/<repo> <base commit>`. Then the approved provisioning recipe: copy listed ignored files from the main checkout, run the setup argv through `checks.py`. Failure parks `env_blocked`.
- **Ship prep** for a repo, when its last slice is ready: `janus ship <feature>` prints the path list, check results at the evaluated tree, a commit message in the repo's convention (read from the base's `git log`, no mention of the harness), acknowledged compatibility notes, and the exact commands. The operator runs them.
- **Commit detection.** At the next operator prompt the hook compares the branch tip with the evaluated tree. Equal: `ship_committed`, no card. Different (a formatter, a hand edit): the repo's checks re-run on the committed tree; green continues, red parks.
- **Base drift.** If the base ref moved since the worktree was created, ship prep says so. Rebasing is the operator's; afterwards the hand-edit card adopts the result and slice-level checks re-run.
- **Abandon** (card): `git worktree remove --force`; delete the local branch only if it has no upstream and no commits; archive `features/<slug>/` under `features/.archive/`; remove `objects/<repo>/` entries for the feature. A branch with operator commits is kept and named.
- **Deleted worktree directory**: found at the next release; park `worktree_missing`.
- **Leases** are never deleted by time. A stale one is taken over under the rule in 16.1.

---

## 18. Doctor

Runs from a terminal or as a main-thread verb. Writes only machine-local files. Built in stages (AM18); the phase is in the last column.

| Check | Fails when | Phase |
|---|---|---|
| Python | below the floor, or not found by the shim | 1 |
| Plugin | hooks not registered; a second enabled plugin named `janus` (one set of hooks is dropped [docs]); code older than state schema | 1 |
| Heartbeats | no handler has run in a bound session; an entry without its exit | 1 |
| Locking | `flock` or atomic rename misbehave on the state home | 1 |
| Git | too old for the plumbing used; a registered repo missing or its remote changed | 1 |
| Permission mode | session in a mode probe 0.1 has not cleared; plan mode | 1 |
| Answer timeout | `askUserQuestionTimeout` set and not cleared by probe 0.2 | 1 |
| Footprint | full inventory of a registered main checkout differs from its baseline | 1 |
| Fixtures | no payload fixtures for the installed Claude Code version | 1 |
| Transcript schema | usage or provenance fields absent on this version | 2 |
| Prices | table older than 60 days, or lacking the resolved model | 2 |
| Provenance self-test | no passing result for this surface and version (typed fallback stays off) | 3 |
| Managed policy | hooks restricted to managed sources and the plugin is not managed; workflows or the question tool disabled; model allowlist excludes a pinned alias; minimum version | 7 |

---

## 19. Platform forks

What is still open after the documentation check, what consumes it, and the design on each side. "Blocks" is the first phase that cannot start without the answer.

| Probe | Question | Default side (in the spec) | Other side | Blocks |
|---|---|---|---|---|
| 0.1 | Hook deny holds in bypass, auto, accept-edits, don't-ask | Bound sessions refuse those modes | Modes allowed | soft |
| 0.2 | `AskUserQuestion`: replacement works on each surface; `PostToolUse` payload for click, free text, timeout | Replace [docs]; cards withheld while the timeout setting is on | Verify mode on a surface where replacement fails; timeout setting tolerated if distinguishable | P1 |
| 0.3 | Transcript row present at `UserPromptSubmit`; fields per surface, for typed, scheduled, cross-session | Typed state-changing verbs raise a confirm card; no typed approve | Verbs act directly; typed approve available | P3 |
| 0.4 | `systemMessage` shown to the operator and not the model, on desktop and IDE; session title | Status by `systemMessage` [probed headless; docs say "shown to the user"] | Status only through cards and `janus status` | soft |
| 0.5 | `onFailure: "block"` | Answered [docs]: works on `PreToolUse`, not on `Stop`/`SubagentStop`. Confirm with one run. | — | soft |
| 0.7 | For plain and workflow agents: a `SubagentStop` block continues the agent; the longest a hook may run | In-hook checks; in-context retry [docs] | Detached checks; retry as a new attempt | P1 |
| 0.8 | Workflow: `args` visible to `PreToolUse`; agents' hook payloads; what wakes the main session when it ends; resume | Args verified | Runner role | P1 (moved up: it changes the order and stop code) |
| 0.9 | Hook allow suppresses prompts for edits and shell in a worktree outside the session's directories; nothing is written into a repo | Worktrees under the state home | Session started with the state home as an added directory; doctor checks it | P1 |
| 0.10 | Repo instruction files reaching an `omitClaudeMd` agent | Not loaded | Role start-up budgets include them | P2 |
| 0.11 | Hook processes have the Bash tool's toolchain environment on desktop and IDE | Checks inherit | Environment capture order (section 12) | P1 |
| 0.12 | Context sensor self-test; gateway usage shape | Sensor from transcript | Byte counters; role-ceiling charging | P2 |
| 0.13 | Managed policy and distribution | Install as a user plugin | Managed distribution | asked now; reported before P2; blocks P7 |
| 0.14 | Locking and atomic rename on the state-home path | — | Doctor refuses the path | P1 |
| 0.15 | `/janus` text arrives in `UserPromptSubmit` | Bind there [docs] | Bind by a request verb `janus open` | P1 |
| 0.16 | Hooks for parallel tool calls: concurrency, ordering | `transact()` makes order irrelevant | — | soft |
| 0.17 | Main-session cost of a one-step workflow against a direct spawn | Two drivers | One driver; delete the direct path | P1 (moved up: it decides what Phase 1 builds) |
| 0.18 | An agent's shell working directory; whether the CLI can learn its caller | `cd` prefix rule (AM13); denials instead of caller-specific output | Rule relaxed if the platform sets the directory | P1 |

Dropped: 0.6 (AM2).

---

## 20. Testing

Runner: `python3 -m unittest` through `tests/run.sh`, which takes `PYTHON=` and a switch that hides `tomllib`.

| Layer | What | Tokens |
|---|---|---|
| Unit | Store, ledger (multi-process appenders, torn tail), machine, readers, admission, card limits | none |
| Property | Machine: random event sequences never reach a stage with no legal next action, never pass a gate without `card_shown` and `card_answered`, never have two released orders. Readers: expectation or `unparsed`. | none |
| Contract | Each handler against captured payloads per Claude Code version. Empty output is a failure. | none |
| Conformance | Every payload the replay builder synthesises has the same keys and types as the newest captured fixture of that event. Fails on drift. | none |
| Replay | Temp workspace of real git repos; payload sequences fed to `hooks/shim.sh`; a fake actor that edits files where a model would, including badly (wrong directory, outside ownership, a commit). | none |
| Footprint | Full inventory (section 3) of every fixture main checkout before and after each replay scenario | none |
| Script | `workflows/slice.js` run under `node` with a stubbed `agent()`, when `node` is present | none |
| Live smoke | A fixed short scenario through a real session on the economy tier; re-run as the last task of each phase | small |
| Calibration | Seeded sets per (role, model, effort) | capped per run |

What replay cannot see, and what covers it: the effect of a decision on the platform and on a model (live tracers early in Phase 1 and the smoke after every phase); `hooks.json` registration and timeouts (live smoke); real concurrency (multi-process unit tests on `transact()`); payload drift (conformance plus the doctor's fixtures check).

A phase's exit is met when its replay scenario and one recorded live run both pass. Phase 4 has no model in it and is exempt from the live run.

---

## 21. Risks and open items

| Item | Kind | Note |
|---|---|---|
| N4 reading: branch refs and worktree registrations inside `.git/` | needs operator yes | The alternative is full clones under the state home. |
| Amendments AM1–AM19 | needs operator yes | AM12, AM13, AM14 and AM16 change behaviour the plan described. |
| Touch counts | estimate | Paper count after AM19: S 3; 12-task M under one grant about 8 plus parks; 60-task, 8-slice L about 35 plus parks. To be measured in replay (Phase 5) and in the beta. |
| Bound main session cannot read code | usability | Strict by design; the beta measures how often the operator leaves the session. |
| `cd` prefix and word list on builder shell | reliability | A weak builder may burn turns on denials. Calibrated in Phase 2; relaxed if probe 0.18 shows the platform sets the directory. |
| Main-checkout fingerprint misses writes inside already-ignored directories | detection gap | Covered only by the doctor's inventory, which is not run per task. |
| Answer-timeout setting | platform | Cards are withheld while it is on and unproven. If it is set by managed policy, janus cannot be used until probe 0.2 clears it. |
| Session-ending by hook | platform | The documentation mentions a `continue: false` output that "stops processing"; whether it helps forced rotation is unknown and nothing relies on it. |
| Check environment on GUI surfaces | portability | Fork in section 12. |
| No Mac, no CI, no 3.9 interpreter in the loop | coverage | Phase 1's exit requires macOS; it is an operator task and the exit is not met without it. |
| Subset readers | correctness | Wrong becomes `unknown`, which parks. Expect Gradle to be mostly `unparsed` on real builds. |
| Single operator (Q6) | scope | Two people on one state home break leases and the meter. |
| Documentation facts were read through an extractor | evidence | Every [docs] tag that code depends on is re-confirmed by a probe or the live tracer before the code relies on it. |

---

## 22. Traceability

| Need | Where met | Proved by |
|---|---|---|
| N1 | 8.3, 16, 7.6 | Role start-up budgets; main-session growth per slice (P5 exit) |
| N2 | 10, 9 | Seeded-gap recall, one card per round (P3 exit) |
| N3 | 8.5, 15, 16.1 | Builder 8 of 10 on economy (P2 exit); meter within 5% |
| N4 | 3, 11, 17, AM13, AM15 | Footprint layer on every scenario, including the badly behaved actor |
| N5 | 5.2, 5.4, 6.2 | Multi-repo replay (P6 exit) |
| N6 | 13.4 | Evidence and staleness tests |
| N7 | 13, 14 | Fixture edges; provider change blocked until acknowledged (P4, P6 exits) |
| N8 | 12, 8.4, 11 | Calibration sets; lock and assertion tests |
| N9 | 8.4, 16.2 | Judge is a separate actor per task |
| N10 | 15, 16, 9.1 | Touch counts in replay; rotation resume (P5 exit) |
| M1 | 7 | Contract and property layers; `Stop`-driven continuation |
| M2 | 8.5, 16.1 | Size tests on role files and skill |
| M3 | 7.5, 16.1 | `/janus` plus cards; verbs shown on the status line |
| U6 | 16.2, 9.1 | One-shot grant scenario |
| U9 | 13.3, 8.2 | Freshness scenarios; stamp re-check in the release transaction |
| U10 | 9.4, 7.3, 7.4 | Four non-operator sources fail to approve, replay and live (P3 exit) |
