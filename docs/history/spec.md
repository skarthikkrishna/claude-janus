> Historical. Describes the build, not the current behavior.

# Janus v2 — implementation spec

Status: revision 4, 2026-12-09. Revision 3 (2026-12-06) was accepted by the operator, reviewed once ([review.md](review.md)) and built in Phases 1 to 6. Revision 4 adds section 23, the gates, from [docs/design/gates.md](../design/gates.md); sections it changes carry a pointer to it.
Companion files: [plan.md](../../plan.md) (why and what), [tasks.md](tasks.md) (work breakdown), [review.md](review.md) (the review's findings and what was done with each).

**How to read this.** plan.md stays the source for needs (N1–N10, M1–M3), operator decisions (U1–U16) and architecture. This file does not repeat it. It pins down what plan.md leaves loose enough that two builders would build different things: schemas, hook contracts, algorithms, and what happens on each side of every platform fork. It agrees with plan.md; section 2 records why the less obvious rules are what they are.

Tags: **[probed]** run against Claude Code 2.1.332 during planning; **[docs]** read in the official documentation by a review agent on 2026-12-06 (through a page extractor, so re-check wording before quoting); **[estimate]**; **[assumed]** nobody has checked. Anything about the platform not tagged [probed] has a fallback in section 19 or is marked as a blocker.

---

## 1. Operator answers to the open questions

Answered by the operator on 2026-12-06; recorded in plan.md as U11–U16. Decisions D20–D26 in section 2 carry them.

The last column says where each answer lives in this file.

| Q | Answer | Where it landed |
|---|---|---|
| 1 OpenAI route | Ignore OpenAI. Later, janus should work with Codex; not now. | No design change. Spawning a role and reading its usage sit behind one seam in `orders.py` and `meter.py` (section 4), so a second agent CLI is an addition, not a rewrite. The HTTP judge backend is dropped from the plan. |
| 2 Conductor tier | Opus 5.5 at medium effort by default; the operator can choose differently. | D25. 5.1 `conductor`; 15 cost model, thresholds by cache-rewrite cost, write prices per cache lifetime; 16.1 drift check warns, never refuses unless `enforce` is set. |
| 3 Base ref, fetch | Base is the default remote branch. Janus fetches by itself. | D20, D21. Section 3 (footprint definition); 13.5 (fetching); 11 (push detection no longer trips on fetches); 6.2 (`release` card); 18 (git floor and a fetch check). `fresh()` itself stays local and fast; fetches feed it. |
| 4 Where changes are made | Never on `main`. If the operator is already on a separate branch, ask whether a worktree is needed at all. | D22, D23. 17.1 (never on the default branch, as an invariant); 17.2 (in-place mode, asked only when it is possible); 9.1 (`Where` question); 11 (in-place reconciliation); 6.3 (new parks). Phase 2, not Phase 1. |
| 5 Who commits | The operator runs `git commit`, or asks janus to. | D24. 17.4 (commit for me); 9.1 (`Approve and commit`); 6.1, 6.2. Pushes and pull requests stay out. |
| 6 Sharing | Single operator for now; sharing may come later. | No design change. Leases, ledger envelopes and meter rows carry an `operator` field, always `local` for now (5.3, 5.5). |
| 7 Python floor | 3.11. | D26. `tomllib` replaces the TOML subset reader (13.2); the no-`tomllib` test switch and the 3.9 run are gone (20). |

Three facts about where this is being built, which shape Phase 0:

- **The development machine is personal Linux on WSL2** with Python 3.14, and WSL2 is where every phase is built and gated (U17, D27). Managed-policy probes cannot be checked here; macOS, raw Linux and native Windows are tested in Phase 7.
- **No remote push is allowed for this work**, so CI cannot run. Until that changes the platform matrix is a script the operator runs.
- **The planning evidence** (`scratch/v2-recon/`) is gitignored and exists only in the `janus-v2` worktree on this machine.

---

## 2. Decision record

Decisions taken while writing this spec, all accepted by the operator on 2026-12-06 and folded into plan.md. They are the design, not departures from it; the ids are kept so the rest of this file, tasks.md and review.md can point at the reason for a rule.

| id | Decision | Why | plan.md |
|---|---|---|---|
| D1 | **Phase 0 is split.** Probes whose answer changes Phase 1 code block Phase 1; the rest block the phase that consumes them (section 19). Probe 0.13 (managed policy) is asked for at once and reported before Phase 2. | Several probes need the operator's hands on three surfaces and one needs a managed machine. Every fork has a design on both sides. | 7, Phase 0 |
| D2 | **Orders are released by a hook-written file.** | Needs no probe of input rewriting on `Bash`, with the same fail-closed property. | 4.4 |
| D3 | **Verify is the baseline; rewrite where documented or probed.** Where a model relays harness content, the hook compares it with what it expects and denies a mismatch. Rewriting with `updatedInput` is used for `Agent` [probed] and `AskUserQuestion` [docs]; elsewhere only after a probe. | Verification needs nothing unprobed. | 4.1 (5) |
| D4 | **No relay role.** The hook issues the grant's full token list; it reaches the workflow as `args` and is checked by the hook. | One fewer role and nothing for a model to mis-relay. | 4.4, 4.5 |
| D5 | **Request verbs.** The CLI never writes. A few exact command lines are recognised by `PreToolUse(Bash)`, which does the work and leaves output for the CLI to print. Those that weaken enforcement (`leave`, `recover`) only raise a card. | Reconciles "hooks are the only writers" with "agents call `janus order`". | 4.1 (2) |
| D6 | **Role outputs are files in a draft directory, including the status.** | The final message is not the report once a hand-back tool is used [docs], and weak models decorate prose. | 4.4 |
| D7 | **Turn caps are counted by the hook** per `agent_id`; frontmatter `maxTurns` [docs] is set as well. | Deterministic. | 4.5 |
| D8 | **`janus doctor` writes only machine-local files and never spawns a session.** Model profiles are captured from the first real spawn of each role, and the conductor's at bind. | A doctor that spawns a session costs tokens and nests a session. | 4.5 |
| D9 | **Main-checkout changes during an order are reported, not failed**, and must be acknowledged on the next approval card. Hard failures are limited to the feature's own work trees, branch refs and config. | The operator works in main checkouts while a grant runs. | 4.8 |
| D10 | **The v1 tree is deleted from this branch in the first build task.** | v1 and v2 collide on `hooks/hooks.json`, `skills/`, `plugin.json`; two enabled plugins with one name lose one set of hooks [docs]. | 5, Phase 1 |
| D11 | **Probes 0.15–0.18:** `/janus` text in `UserPromptSubmit`; parallel tool calls and hook ordering; main-session cost of a one-agent workflow; an agent's shell working directory and what the CLI can learn about its caller. | Binding, the ledger transaction, the stepwise driver and the builder's shell rule depend on them. | 7, Phase 0 |
| D12 | **Every role has `Bash` and `Write`**, fenced by the hook: non-builders may run only an exact `janus` verb and write only under their draft directory. | Without them a role cannot fetch its order or return a result. | 4.5 |
| D13 | **Builder shell commands must begin with `cd '<work tree>' && `**, and a short list of words (`push`, `commit`, `gh`, `remote`, `fetch`, `pull`) is denied; in place, more (8.5). String checks that fail closed. | An agent's shell starts in the session's directory, often a main checkout; without the prefix an ordinary `npm test` breaks N4. A guard rail in front of reconciliation, not a boundary. | 4.1 (4) |
| D14 | **Tests lock when the judge approves the task, and the lock is feature-wide.** | Locking at first green stops the builder acting on a judge's "tests are meaningless" reject; a per-task lock lets a later task weaken an earlier task's tests. | 4.8 |
| D15 | **Snapshot objects live in an object directory under the state home**, with the repository's store as an alternate. | Loose objects in the target repository are pruned by ordinary gc after about two weeks, losing rollback points, and they would be a footprint. | 4.8 |
| D16 | **Size is chosen on the intake card**, with a recommended default. Medium against large is computed after the first design. | Nothing deterministic can size free text. It costs no extra touch. | 4.4 |
| D17 | **About 13k lines; Phase 1 about 3.8k.** | Summing the tasks. | 7, 10 |
| D18 | **`janus doctor` is built in stages** across Phases 1, 2, 3 and 7. | Most of its checks have nothing to check until the thing they check exists. | 7, Phase 0 |
| D19 | **Touch-saving merges:** one card for plan approval plus grant; one card per challenge round; a commit detected from git instead of confirmed. | Without them a 12-task feature took about 26 touches against a target of 12–15. | 4.6 |
| D20 | **Janus fetches.** The hook process runs one fixed `git fetch` per registered repo, for the default branch only, in the background, rate-limited (13.5). `fresh()` never touches the network. A failed fetch parks only where a fresh base is needed and the last good fetch is older than a day. | U13. Fetching inside the gate would put network time on every order. | 4.9 |
| D21 | **Push detection is keyed on the feature's own branches**, in worktree mode, until the repo ships. | Any other rule parks on the operator's own fetches, an editor's auto-fetch, janus's fetch, or the operator's deliberate push after ship. | 4.8 |
| D22 | **In-place mode** (17.2). When a repo's main checkout is clean and on a branch that is not the default, the card where the repo first enters build asks `Where`: here, or a new worktree. Not asked when it is not possible. Lands in Phase 2. | U14. Saves a worktree and its provisioning on the commonest small change. | 4.13 |
| D23 | **Never on the default branch, as an invariant** checked at every write release and stop (17.1). | U14. | 4.8, 4.13 |
| D24 | **Commit for me** (17.4): an option on the last approval card of a repo. Janus runs the repository's own `git commit`, with its hooks, under the operator's git identity, then checks the committed tree. Never pushes, amends or adds a trailer. | U15. | 4.13 |
| D25 | **Conductor defaults to Opus 5.5 at medium effort.** A different model or effort is a warning, not a refusal, unless the operator sets `enforce`. Rotation follows cache state, not a price step (15). | U12. The main session is most of the bill. | 3, 4.3, 4.12 |
| D26 | **Python 3.11 floor.** `tomllib` is used directly. | U16. | 4.9 |
| D27 | **WSL2 first, behind a platform seam.** Every phase is built and gated on WSL2. Locking, child processes and the null device live in `hostos.py`, paths in `paths.py`; nothing else touches them, and a test enforces it. macOS is run once a working implementation exists; raw Linux and native Windows when machines exist; Windows adds a native shim and its side of the seam. | U17. Only WSL2 is available now, and a seam drawn on day one is cheap where a port later is not. | 4.16 |

---

## 3. Definitions

**Zero footprint (N4), made testable.** For every registered repository with main checkout `C`:

1. The set of paths under `C` outside `C/.git/`, and their content hashes, are identical before and after any janus operation. Ignored and untracked files included. **Exception, in-place mode only (17.2):** the change itself, meaning paths the feature owns or declared new, and ignored paths that an approved check created. Nothing of the harness is ever among them.
2. `C/.git/config`, `C/.git/info/exclude`, `C/.git/hooks/` are byte-identical, and no local ref outside the operator's branch pattern is created, moved or deleted, except the operator's own branch in in-place mode, which moves only by a commit the operator asked for (17.4). Of remote-tracking refs, janus moves exactly one per repo: `refs/remotes/<remote>/<default>`, by its fetch.
3. Janus contacts a remote in two ways only, both from the hook process: the fetch of 13.5, and `git ls-remote --symref <remote> HEAD` once at registration when the default branch is not known locally. It never pushes. Agents are denied fetch, pull, push and the rest of the D13 list.

Janus adds, inside `C/.git/` only: worktree registrations (`worktrees/<name>/`), local branch refs matching the operator's branch pattern, objects that its fetch downloads, and, after `Commit for me`, the commit on the feature's branch. All of it is what the operator's own `git worktree add`, `git fetch` and `git commit` would leave; none of it reaches the remote. Snapshot objects do not go there (D15). **[assumed]** this reading of N4 is acceptable; see section 21.

**Threat model.** As plan.md 4.15: a weak model cutting corners and a tired operator. Not in scope: a model deliberately attacking the harness as the same OS user, another plugin's hook answering a question, a second OS user.

**Actor.** The main thread of a session (no `agent_id` in the payload) or a role agent (`agent_id` present). Hook decisions are keyed on `(session_id, agent_id)`.

**Bound session.** A session with a lease file under `$CLAUDE_PLUGIN_DATA/sessions/`. A lease is `active` or `detached`; a detached lease is still bound and denies everything until `/janus` is typed.

**Live agent.** A `SubagentStart` recorded for the session with no matching `SubagentStop`, in a session whose own heartbeat is younger than 15 minutes.

---

## 4. Code layout

Standard library only, no network.

| Module | Responsibility | Budget |
|---|---|---|
| `paths.py` | State-root resolver; the only place a state path is built. Real paths, compared the way git does (`core.ignorecase`), so case-insensitive file systems and macOS's `/var` symlink behave (D27). | 150 |
| `hostos.py` | The platform seam (D27): file lock, atomic replace, null device, start / detach / terminate a child. POSIX side now; Windows side in Phase 7. | 150 |
| `store.py` | Atomic JSON, JSONL append, schema versions, migration runner. | 300 |
| `ledger.py` | Event envelope, `transact()`, fold, snapshot cache. | 300 |
| `machine.py` | The transition table of section 6 as data plus guards. Pure. | 550 |
| `hooks/` | One module per event; dispatch; decision output. | 1,100 |
| `session.py` | Binding, leases, detach, takeover, liveness, actors. | 300 |
| `orders.py` | Tokens, authorisation, release, compile, budgets, recovery. | 500 |
| `cards.py` | Construction within the tool's limits, canonical form, allow records, capture, epochs. | 450 |
| `gitx.py` | Every git call: argv only, timeouts, typed errors, snapshot object directory. | 400 |
| `fetch.py` | Section 13.5: the background fetcher, its result files, the wait points. | 200 |
| `reconcile.py` | Section 11, including in-place rules. | 450 |
| `ship.py` | Section 17: where a change is made, ship prep, commit for me, commit detection, abandon. | 450 |
| `checks.py` | Check runner; the only other caller of `subprocess`. | 300 |
| `pushback.py` | Items, admission, topics, budget, decisions, undo. | 700 |
| `graph/` | Registry, extractors, subset readers, facts, edges, `fresh()`. | 2,600 |
| `knowledge.py` | Cards, citations, staleness. | 300 |
| `compat.py` | Exported surface, prediction, obligations, consumer search. | 850 |
| `meter.py` | Usage, prices, month roll-up, context sensor, profiles. | 600 |
| `render.py` | Eval card, status, digests. | 300 |
| `cli.py` | Read-only verbs and request-verb output. | 300 |
| `doctor.py` | Section 18. | 450 |
| `owners.py` | Section 23.1: the ownership map, the path tree, the delta, conformance, the planner's slice. | 350 |
| `definitions.py`, `imports.py` | Section 23.2: definitions and import edges per language. | 400 |

About 11,600 lines of Python (the TOML reader leaves, D26; fetch, in-place and commit arrive); with agents, skill, workflow, shim and probe kit, about 13k (D17).

Rules that hold across modules:

- Nothing outside `hostos.py` imports `fcntl`, `msvcrt` or `signal`, calls a process-group function, or names a device path; nothing outside `paths.py` builds a path from separators. A test greps for it (D27).
- `subprocess` is called only from `gitx.py` and `checks.py` (through `hostos.py`'s spawn and terminate), always with an argv list, never through a shell. Spawning the detached fetcher (13.5) is a `gitx.py` function. Every child runs with stdin closed, in a new session (no controlling terminal), and with prompting turned off in every form git and ssh know: `GIT_TERMINAL_PROMPT=0`, `GIT_ASKPASS` and `SSH_ASKPASS` removed from the environment (an editor's terminal exports its own helper, which hooks inherit), `SSH_ASKPASS_REQUIRE=never`, `GCM_INTERACTIVE=never`, `-c credential.interactive=false`, and `GIT_SSH_COMMAND='ssh -o BatchMode=yes'` when the repo sets no `core.sshCommand`. Each has a time box. On timeout: a polite stop to the child's group (`SIGTERM` on POSIX), then a hard kill after a grace period (5 s for checks and fetches; 30 s for a commit, 17.4).
- A detached child gets stdin, stdout and stderr on `/dev/null` and `close_fds`, so the hook that started it returns at once instead of holding its pipes open.
- Spawning a role agent and reading an agent's usage each go through one function (`orders.spawn_spec`, `meter.read_usage`). A second agent CLI (answer 1) would replace those two, not the hooks.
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
               "remote_name": "origin", "default_branch": "main",
               "role": "service | library | infra | contract",
               "external_consumers": false,
               "branch_pattern": "feature/{slug}", "test_roots": ["src/test/"],
               "fetch": { "enabled": true } } ],
  "fetch": { "min_interval_s": 600, "max_age_s": 86400, "timeout_s": 30 },
  "conductor": { "model": "opus", "effort": "medium", "enforce": false },
  "budget": { "monthly_usd": 2000, "share": 1.0 } }
```

The base ref is always `refs/remotes/<remote_name>/<default_branch>`; it is derived, not stored. A repo with no remote has `remote_name: null`, `fetch.enabled: false`, and the operator names a local base branch with `set base:`. At registration the default branch is read from `refs/remotes/<remote>/HEAD`; if that is absent, from `git ls-remote --symref` (section 3 point 3); if that fails, the register card asks for `set base:`. The remote is `origin` if present, else the only remote, else `set remote:`.

`workspace.local.json` (never tracked): machine paths per repo. If a recorded path no longer holds a repository whose normalised remote matches, the disk wins: the repo is `missing` and anything touching it parks.

**Registration** is a state before any feature. The first `/janus` on a machine with no workspace scans the session's directory and its parent for repositories and shows a `register` card listing what it found with detected remote, default branch and role guess. Values the scan cannot supply, or gets wrong, are set with the `set` verb (7.5) before the card is approved.

### 5.2 Feature

`features/<slug>/feature.json`:

```json
{ "schema": 1, "id": "f3", "slug": "retry-budget", "size": "S | M | L", "preset": "standard",
  "repos": { "billing-api": { "mode": "worktree | in_place",
                              "worktree": "wt/retry-budget/billing-api", "branch": "feature/retry-budget",
                              "base_commit": "<sha>", "base_fetched_at": "2026-12-06T21:00:00Z",
                              "excluded": [] } },
  "delegation": { "standing": [] } }
```

Created by the intake card's answer: the id is the next integer, the slug is derived from the intake text's first words and made unique. A repo entry is added, and its worktree created, when the first slice that touches the repo enters `build`; not before. In worktree mode `base_commit` is the base ref at that moment, which is what lets a consumer repo start from a base that already contains the provider's release. In in-place mode `worktree` is absent (the path is the main checkout's, from `workspace.local.json`), `branch` is the operator's branch, and `base_commit` is that branch's `HEAD` when the feature started there. `excluded` lists in-place paths the operator declared as theirs (11).

### 5.3 Ledger

`features/<slug>/ledger.jsonl`, one object per line:

```json
{ "seq": 41, "ts": "2026-12-06T21:11:04Z", "ev": "order_released",
  "session": "<session_id>", "actor": "main | <agent_id>", "operator": "local", "code": "2.0.0", "data": { } }
```

**`transact(guard)`** is the only way to append. It takes an exclusive lock on `ledger.lock` through `hostos.py` (`fcntl.flock` on POSIX), folds to the tail, runs `guard(state)`, and if the guard returns events, appends them, `fsync`s, and releases. A guard that fails appends nothing. Slow work (`fresh()`, compiling an order, running checks) happens outside the lock; its result is re-validated by the guard inside it. Two hook processes that both think an order is free therefore cannot both release it.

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
| Build | `base_taken` (repo, mode, commit, fetched_at), `reconciled` (tree, verdict), `check_run` (id, tree, exit, duration, log hash), `tests_locked`, `stop_blocked`, `task_done`, `task_stale`, `rollback_point` (repo, tree), `paths_excluded` (repo, paths), `prepared` (repo) |
| Grants | `grant_issued` (shape), `grant_ended` (reason) |
| Graph | `fresh_verdict` |
| Compat | `obligation_predicted`, `obligation_acknowledged`, `obligation_armed`, `obligation_discharged` |
| Ship | `ship_prepped` (repo, tree, message hash), `commit_requested` (repo), `commit_failed` (repo, excerpt hash), `ship_committed` (repo, commit, by: operator \| janus), `release_confirmed` (repo, how: ancestry \| card) |
| Spend | `usage_recorded` |

### 5.4 Slice and task

> Revision 4: a task also has `owner` and `uses`, `owns` is derived from the owner's paths, and the design draft carries `delta.json` and `acceptance.json`. See 23.3 and 23.5.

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

`$CLAUDE_PLUGIN_DATA/` (deleted when the plugin is uninstalled [docs]; nothing durable lives here): `sessions/<session_id>.json` = `{ workspace, feature, operator: "local", state: active | detached, transferable, plugin_version }`; `heartbeat/<session_id>/<event>`; `agents/<session_id>.json` (open `SubagentStart`s).

State home `local/`: `orders/`, `drafts/<token>/`, `cards/`, `approved/` (copies of approved artifacts), `out/`, `logs/`, `meter/<yyyy-mm>.jsonl`, `profiles/<model>.json`, `torn/`, `env/<repo>.json`, `fetch/<repo>.json` and `fetch/<repo>.lock` (13.5), `ship/<feature>/<repo>.msg` (the drafted commit message). State home `objects/<repo>/`: snapshot object directories (D15).

---

## 6. State machine

A feature has: one **stage**, a **slice cursor**, a **ship record per repo** (`none | prepped | committed | released`), and possibly a **park** wrapping the stage. Transitions fire only inside `transact()` in a hook handler. One row per (stage, cause).

### 6.1 Small path (S)

| Stage | Cause | Guard | Next |
|---|---|---|---|
| — | intake card: `Start` with size S, and `Where` if asked (17.2) | workspace registered; repo resolved; never-on-default holds (17.1) | `setup` if the repo has no approved checks (or, in worktree mode, no approved recipe), else `prepare` |
| `setup` | repo setup card: `Approve` | — | `prepare` |
| `prepare` | `janus prepare` request verb completed (17.3): base taken at a wait point, worktree created, recipe and first check run | each step green | `build` |
| `prepare` | a step failed | — | park `fetch_stale` or `env_blocked` |
| `build` | builder's order completed `done`, checks green | reconciled; diff within S caps | `diff_review` |
| `build` | diff over S caps, or `needs_decision` / `needs_context` twice | — | park `resize` |
| `diff_review` | diff card: `Approve` | no unacknowledged main-checkout change | `ship_prep` (the operator commits) |
| `diff_review` | diff card: `Approve and commit` | as `Approve` | `ship_prep` with `commit_requested`; the commit runs (17.4) |
| `diff_review` | diff card: `Request changes` | — | `build`, attempt n+1, operator's text in the order |
| `ship_prep` | a commit appears on the branch (the operator's, or janus's after `commit_requested`) | committed tree equals evaluated tree, or checks re-run green on it | `done` |
| `ship_prep` | the commit janus ran failed | — | park `commit_failed` |

The S task is synthesised by the hook: `owns: ["."]`, `checks` are the repo's approved defaults, no pointers. Its guard is the cap, not the ownership set. S caps: one repo, at most 5 files, at most 150 changed lines **[assumed]**; tuned in the beta. No planner, reviewer, judge or converge on the S path under the `standard` preset; `strict` adds the judge.

**Touches for S**, repo already set up: `/janus <description>` (1), intake card (2), diff card (3). `Where` is a question on the intake card and `Approve and commit` an option on the diff card, so neither adds a touch. First use on a machine adds the `register` card; first use of a repo adds the setup card. Those are per machine and per repo, and are not counted against plan 4.6's target of three.

### 6.2 Feature path (M, L)

> Revision 4: design happens once per feature, `converge` is replaced by the end-of-feature pass, and sizes M and L are gone. The rows below that lead from `slice_ready` or `converge` to `design`, and the paragraph on M against L, are superseded by 23.3 and 23.6.

| Stage | Cause | Guard | Next |
|---|---|---|---|
| — | intake card: `Start` with size "feature" | workspace registered | `spec` (planner order authorised) |
| `spec` | planner's spec ingested | size caps | `spec` (reviewer challenge authorised, unless preset `prototype`) |
| `spec` | items ingested | — | `spec` (challenge card pending, section 10) |
| `spec` | challenge card answered | all P0/P1 ruled | `spec` (planner delta order if rulings changed text; then spec approval card) |
| `spec` | spec card: `Approve` | epoch current; no open P0/P1 | `design` for slice 1 (planner order) |
| `spec` | spec card: `Request changes` | — | `spec`: next operator prompt is staged as the change text; planner attempt n+1 |
| `design` | design draft ingested | schema; pointers stamp; compat prediction run | `design` (challenge at slice 1, and later only if a topic the spec did not settle appears) |
| `design` | plan card: `Approve and run …` (9.1), with `Where` answered for any repo entering build for the first time | epoch; predicted obligations acknowledged on this card; `fresh()` current; budget and context gates open; never-on-default holds | `build` with the chosen grant, after `janus prepare` (17.3) for each repo entering build for the first time |
| `design` | plan card: `Request changes` | — | `design`, planner attempt n+1 |
| `build` | every task of the slice `task_done` | — | `converge` (reviewer order), or `slice_ready` when preset `prototype` |
| `converge` | verdict: nothing remaining | no armed obligation | `slice_ready` |
| `converge` | verdict: remaining work | — | `design`, delta: the planner turns findings into tasks; the plan card's digest is the delta only. Always a card. |
| `slice_ready` | slice card: `Approve` (or automatic under a one-shot grant with no stop condition) | no unacknowledged main-checkout change | next slice `design`; or `ship_prep(repo)` if this was the repo's last slice |
| `slice_ready` | slice card: `Approve and commit` (offered only on a repo's last slice) | as `Approve` | `ship_prep(repo)` with `commit_requested` (17.4) |
| `slice_ready` | slice card: `Request changes` | — | `design`, delta from the operator's text |
| `ship_prep(repo)` | — (entered under a one-shot grant, where the last slice card was passed automatically) | — | `ship` card: `Commit for me` · `I'll commit` · `Park` (`Park` parks `operator_stop`). One-shot grants never commit. |
| `ship_prep(repo)` | a commit appears on the branch | committed tree equals evaluated tree, or checks re-run green | `awaiting_external(repo)` if a later slice lists this repo in `depends_on_release_of`; else next slice, or `done` when none remain |
| `ship_prep(repo)` | the commit janus ran failed | — | park `commit_failed` |
| `ship_prep(repo)` → `awaiting_external(repo)` | on entry | — | the `release` card is issued at once: `Released` · `Released, no pin change needed` · `Park` |
| `awaiting_external(repo)` | a fetch shows the release landed: the shipped commit reachable from the provider's base ref, or a commit there whose `git cherry` patch-id or tree matches it (squash and rebase merges) | — | `release_confirmed (ancestry)`; the pending card is answered for the operator as `Released` and the pin question alone stays |
| `awaiting_external(repo)` | release card: `Released` · `Released, no pin change needed` | a fetch of the consumer repo that **finished after the answer** (the `Released` wait point, run by `janus prepare`, ignores `min_interval_s`); none within 10 s parks `fetch_stale`, whose `Try again` returns to the wait point | next slice `design`; the consumer's worktree base is taken from that fetch |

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
| `budget_100`, `context_hard`, `permission_mode`, `conductor_drift` | `Re-check` after the operator has acted |
| `resize` | `Re-size to a feature` (diff kept, go to `spec`) · `Raise the cap for this change` |
| `operator_stop`, `denials` | `Resume` |
| `worktree_missing` | `Re-create at the last snapshot` |
| `fetch_stale` (a wait point found no successful fetch younger than `max_age_s`) | `Try again` · `Use the base fetched <age> ago` |
| `default_branch` (a write release or stop found the target on the default branch or detached; 17.1). Takes precedence over `in_place_moved`. | `Re-check` (after the operator switches back) · `Move the work to a worktree` (in place only; `janus recover` makes a work tree on the branch pattern at the in-place base, holding the last snapshot, runs the recipe's setup there, switches the feature to worktree mode, and prints the exact command for the operator to clear the carried-over edits; the checkout is left alone) |
| `head_moved` (worktree `HEAD` moved) | `Adopt the new HEAD` · `Roll back to the base` (snapshot first) |
| `outside_ownership`, `test_edited` (second time for the same order, after the one block) | `Retry with a note` · `Accept the paths into this task` (recorded as an override) |
| `foreign_change` (another feature work tree, or the feature branch's ref or `branch.<feature>.*` config changed) | `Re-check` · `Adopt it` (new snapshot, recorded as an override) |
| `in_place_moved` (the in-place checkout's branch or `HEAD` changed) | `Adopt the new HEAD` (new base and snapshot; only if the branch is the same) · `Re-check` (after the operator puts it back) |
| `in_place_foreign` (second outside-ownership change in an in-place checkout) | `They are mine: leave them out` (paths join `excluded`) · `Roll back those paths` (snapshot first) |
| `commit_failed` | `Try again` · `I'll commit` (excerpt of the hook or git error on the card) |
| `changed_since_evaluation` (the tree to commit is not the evaluated tree) | `Re-run checks on it` · `They are mine: leave them out` (in place; paths join `excluded`) · `Restore the evaluated tree` (snapshot first) |

A card that gets no answer leaves the gate pending. The next action becomes "wait for the operator"; nothing re-asks until the operator sends a prompt. That is what "silence parks" means here: nothing moves, and nothing loops.

---

## 7. Hooks

### 7.1 The shim

`hooks/hooks.json` routes every event to `hooks/shim.sh <event>`, located through `CLAUDE_PLUGIN_ROOT`. POSIX `sh` with no GNU-only or BSD-only flags (it must behave the same with dash, bash and macOS's `sh` and BSD `sed`); its Python half is `python3 -m janus.hook`, so the native Windows shim of Phase 7 is a small file calling the same module:

1. Read stdin once into a variable.
2. Pass to Python if any holds: a lease file exists for the payload's `session_id` (extracted with `sed`); the event is `UserPromptSubmit` and the prompt begins `/janus`; the payload contains `janus ` followed by a request verb; the payload contains the state home's path, `.janus/` or `JANUS_HOME`.
3. Otherwise exit 0.

The check in step 2 is conservative on purpose: a false positive costs one Python start, a false negative loses enforcement. Target under 10 ms median on the exit path; a test reports the figure and fails above 30 ms.

`hooks.json` sets `onFailure: "block"` on `PreToolUse` entries: a hook that crashes, times out, cannot start or prints bad output then denies the call [docs]. It has no effect on `Stop` and `SubagentStop` [docs]; those rely on 7.3. Hook timeouts are set explicitly: 15 s for `PostToolUse` and `UserPromptSubmit`; 15 s for `PreToolUse` except the `Bash` entry, which gets the commit time box plus 60 s because the `janus commit` request verb runs there (17.4); for `SubagentStop`, the largest approved check time box plus 60 s. Janus's own network waits never exceed the 10 s of 13.5, and only happen inside the long `Bash` entry (the `janus prepare` and `janus commit` request verbs); a repository's commit hooks may do their own network work inside the commit time box. `PostToolUse` only records answers and never waits on git beyond a snapshot. The handler's own deadline is `max(hook timeout − 5 s, hook timeout × 0.7)`, because a hook that times out lets the action proceed [docs].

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

What this does **not** cover, stated plainly: a session whose lease was removed by `leave` is unenforced by design; an agent's `Bash` is fenced only by the string rules of D13 and by reconciliation afterwards.

### 7.4 Provenance

`UserPromptSubmit` also fires for a finishing background agent, a scheduled task, a loop iteration and a message from another session, with no origin field in the payload [docs, probed]. A prompt is **operator-origin** only when all hold: no `agent_id`; the text does not begin with a platform wrapper tag; **and the transcript row for this prompt is found at hook time** and carries `origin.kind: human`. A row that is absent or late means "not operator". [probed 2026-12-07, tests/probes/report.md]: on terminal and desktop the row is **never** present at hook time, so no prompt there is operator-origin and the confirm-card path of the next paragraph always applies. Written afterwards, an operator row carries `origin.kind: human` with `promptSource: typed` (terminal) or `sdk` (desktop); a scheduled prompt `promptSource: system`, `isMeta: true` and no `origin`; a cross-session message `origin.kind: peer`. A scheduled prompt's hook payload is bare text, indistinguishable from a typed one.

Until probe 0.3 passes on a surface, typed state-changing verbs on that surface raise a confirm card instead of acting. Read-only verbs and `stop` always act.

### 7.5 Verbs

Whole message, exact grammar, no prefix matching. Read-only verbs block the prompt with `suppressOriginalPrompt` [docs] and show their text; no model turn.

| Verb | Effect | Operator origin needed |
|---|---|---|
| `status`, `why <id>` | Show. | no |
| `stop` | End the grant; park `operator_stop`. | no (fails safe) |
| `go` | Stepwise: authorise the next task. Never crosses a gate. | yes, else confirm card |
| `set <field>: <value>` | Stage an operator-supplied value: repo path, remote, base branch, branch pattern, role, check argv (split with `shlex`, never run through a shell), recipe file, migration note, commit message (`set message: <text>`), discovery list. Shown back on the card that consumes it. A value that changes a pending card's artifact (a commit message on the diff card) bumps its epoch and re-issues the card. | yes, else confirm card |
| `scope: <text>` | Confirm card; on yes: `scope_changed`, grant ended, spec epoch bumped, stage `spec`, planner delta order, tasks whose `requirement_ids` the delta touches marked stale. | the card is the commitment |
| `undo <id>`, `defer <id>` | Confirm card. | the card is the commitment |
| `refresh knowledge` | Confirm card; the cartographer re-derives the knowledge cards before the next design order (13.4). | the card is the commitment |
| `approve <gate>` | Typed fallback, plan 4.7. Off unless the doctor holds a passing provenance self-test for this surface and version. | yes |

The status line the operator sees always ends with the verbs that make sense now, so nobody has to remember them: for example `…  |  scope: <text> to change scope · stop`.

Free text that is not a verb goes to the main session. The skill tells it to answer questions from what `janus status` prints and, for anything that sounds like a change, to reply with the `scope:` line to type. That reply is prose and can be wrong; nothing is recorded from it.

### 7.6 Main-thread allowlist in a bound session

Allowed: `Bash` whose command is exactly one `janus` verb with arguments from `[A-Za-z0-9_.:/=-]`; `Agent` with a janus role and a prompt equal to the authorised token; `Workflow` named `janus:slice` with args equal to the current grant's, carrying no other field: any call with `script`, `scriptPath` or `resumeFromRunId` is denied, including a platform resume of the grant's own run, with `run janus next for fresh args` (a resume arrives as `{scriptPath, resumeFromRunId, args}` with no `name`, and runs an on-disk copy of the script [probed 2026-12-07, tests/probes/report.md]). Janus restarts instead of resuming (16.2); `AskUserQuestion` when a card is pending (its content is replaced, section 9); `Read` under the feature's state directory; the host app's own UI tools, which change nothing in a repository (a list held with the payload fixtures; desktop calls `mcp__ccd_turn__update_plan` and `mcp__ccd_turn__wrap_up` on every turn [probed 2026-12-07, tests/probes/report.md], and denying them would park a bound desktop session on `denials` at once).

Denied, with one line naming the single legal next action: everything else. Plan mode is refused in a bound session, because a hook's allow has no effect there [docs]. Three denials of the same rule in one turn park the feature (`denials`).

Reading code in the bound main session is not allowed; that is how a conductor fills its context. The operator who wants a free conversation opens another session. `/janus leave` raises a confirm card, is refused while an order is released or a workflow is running, and on yes removes the lease.

### 7.7 Permission prompts

For an in-scope call the handler returns `permissionDecision: "allow"`, which skips the prompt [docs] and keeps "don't ask again" from writing a settings file into a repository [docs]. **Except `AskUserQuestion`:** an `allow` there skips the dialog itself and the tool returns no answer [probed 2026-12-07, tests/probes/report.md]; its handler returns `updatedInput` only (9.2). On desktop the `Workflow` confirmation appeared despite an `allow` (in auto mode, not yet re-checked in manual mode), so the grant driver must expect one operator click there. Exceptions the platform always prompts for (recursive deletion of critical paths, explicit ask rules) [docs] surface to the operator; that is acceptable. Builder shell commands that hit the D13 word list are denied, not allowed.

Probe 0.1 showed hook denials hold in bypass, auto, accept-edits and don't-ask modes, in the main thread and in sub-agents [probed 2026-12-07, tests/probes/report.md], so a bound session may run in any of them; janus's guarantees rest on its denials, not on the mode. Plan mode is still refused (7.6). The `permission_mode` park remains for a mode the probe has not covered.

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

> Revision 4: ownership conformance and diff ratchets run between steps 4 and 5; see 23.4.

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
| File-tool writes | real path under its work tree (the worktree, or the main checkout in in-place mode) and inside `owns` or `new` and not in `excluded`, or under its draft directory | under its draft directory only |
| `Bash` | must start with `cd '<work tree>' && `; must not contain a word from the D13 list; in place, also not `checkout`, `restore`, `reset`, `stash`, `clean`, `switch`, `rebase`, `rm`, `mv` (the builder must not undo or move anything in the operator's checkout); otherwise unparsed | exactly one `janus` verb |
| Reads | anywhere under its worktree and the feature's state directory | the worktrees of the feature, read-only, and the feature's state directory |
| Turn cap (hook-counted) | 40 | planner 30, reviewer 25, judge 12, cartographer 30 |

At the cap the handler denies with `write status.json and stop`; the status is recorded as `turn_cap`.

Every role may call `SubagentHandback`, the tool a workflow agent hands back with before `SubagentStop` [probed 2026-12-07, tests/probes/report.md]; it writes nothing.

---

## 9. Cards and approvals

### 9.1 Card

A card is the canonical JSON of one `AskUserQuestion` call. The tool's limits bound every card: at most 4 questions, 2 to 4 options each, a header of at most 12 characters [probed from the tool's schema in a 2.1.332 session]. `render.py` builds within them and a test enforces them.

| Kind | Questions and fixed option labels |
|---|---|
| `register` | `Register these` · `Not now` |
| `intake` | Size: `Small fix` · `Feature`. Preset: `Standard` · `Prototype` · `Strict`. Standing delegation: `Ask me` · `Decide reversible things for me`. Fourth question, whenever the intake text resolved one repo and 17.2 allows in-place there: `Where`: `Here, on <branch>` · `New worktree`. If the answer is `Feature`, the `Where` answer becomes the default on the plan card for that repo. |
| `setup` | Checks, and in worktree mode the recipe, for one repo, shown as argv: `Approve` · `Not now` |
| `challenge` | Up to 3 reviewer questions (each: up to 3 options plus `You decide`, the last only if reversible), and a fourth question when more items remain: `Accept all recommendations` · `Go through them` |
| `approve` (spec) | `Approve` · `Request changes` · `Park` |
| `approve` (diff; slice when it is the repo's last) | `Approve and commit` · `Approve` · `Request changes` · `Park`. The digest shows the drafted commit message's first line and the branch it would land on. |
| `approve` (other slices) | `Approve` · `Request changes` · `Park` |
| `plan` | `Approve and run to ship prep` (M only) · `Approve and run this slice` · `Approve, stepwise` · `Request changes`. The digest lists predicted compatibility obligations and reopened test locks; approving acknowledges them. Up to three more questions, one per repo entering build for the first time where 17.2 allows in-place: header `Where 1`, `Where 2`, `Where 3`, with the repo id in the question text. A fourth such repo gets a worktree and the digest says so. |
| `ship` | `Commit for me` · `I'll commit` · `Park` (only after a one-shot grant) |
| `park` | per reason, 6.3 |
| `recover`, `confirm`, `release`, `takeover`, `abandon` | two or three fixed labels each; `abandon` in in-place mode is `Keep the changes` · `Roll back the change` |

`Here` is listed first on the intake card, because the size is answered on the same card and cannot steer it; the plan card lists `New worktree` first, because a feature's builder works for longer while the operator keeps using the checkout.

Irreversible items always take interactive question slots first and never appear behind `Accept all recommendations`. If there are more than three, further challenge cards follow.

### 9.2 Issue, show, capture

1. The handler that reaches a gate appends `card_issued` (gate, epoch, card hash) and stores the card.
2. The main session's next action is "call `AskUserQuestion`". What it puts in the call does not matter.
3. `PreToolUse(AskUserQuestion)`: if a card is pending, replace the input with the card (`updatedInput` only, **no `permissionDecision`**: with `allow` the dialog is skipped and the answer comes back empty [probed 2026-12-07, tests/probes/report.md]) and append `card_shown` with the `tool_use_id`. If none is pending, deny. Replacement works on terminal and desktop; if probe 0.2 shows it does not on the IDE, the fallback is verify mode there: the main session runs `janus card <feature>` and passes its output; a mismatch is denied.
4. `PostToolUse(AskUserQuestion)`, inside `transact()`: a `card_shown` exists for this `tool_use_id`; the gate's epoch is unchanged; the artifact hashes equal those in the card; the answer is one of the fixed labels. Then `card_answered`. Anything else is discarded with a visible reason: no answer is `card_unanswered`; any other value is free text and is treated as `Request changes`. **No answer** means `answers: {}`, or the value `[No preference]`, which desktop submits when the operator dismisses the dialog; on terminal a dismissed dialog fires no `PostToolUse` at all and the card simply stays pending [probed 2026-12-07, tests/probes/report.md]. Answers arrive as `answers: {"<question text>": "<label or typed text>"}`; a click and free text have the same shape and differ only in whether the value is a label.

**The answer-timeout setting.** If `askUserQuestionTimeout` is set (user or managed settings), a dialog closes itself, submits whatever was selected, and tells the model to proceed on its own judgment [docs]. Cards have no preselected option, but what the tool result looks like in that case is undocumented. No timeout occurred on terminal or desktop with the operator's settings [probed 2026-12-07, tests/probes/report.md]. So: the doctor reads the setting; while it is set and probe 0.2 has not shown a timeout to be distinguishable from a click, `approve`, `plan` and `challenge` cards are not issued and the feature parks with the reason.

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

Recorded at `order_released`: base commit; last snapshot tree; tree hashes of the feature's other work trees; for each repo of the feature, a digest of the feature's own branch refs, of the remote-tracking refs named after them (D21, while the repo's ship record is `none` and the repo is in worktree mode), and of the config keys `branch.<feature branch>.*` and `remote.*`; for each main checkout that is not an in-place work tree, `HEAD`, index tree, and a hash of `status --porcelain --ignored`. Everything else the operator does in their repositories (commits on their own branches, `git stash`, new branches and their config, an editor's config keys, anyone's fetches) is not compared; if it changes the main checkout it shows up as `main_checkout_changed` and is acknowledged, never parked.

Snapshots: with `GIT_INDEX_FILE` pointing at a file under `local/` that starts as a copy of the work tree's own index with its assume-unchanged and skip-worktree bits cleared (so stat data lets `add -A` skip unchanged files instead of re-hashing the repository), or as a fresh file when there is no index to copy, `GIT_OBJECT_DIRECTORY` at `objects/<repo>/` under the state home and `GIT_ALTERNATE_OBJECT_DIRECTORIES` at the repository's own store, `read-tree <base>`, `add -A`, `write-tree`. Nothing is written into the repository; assume-unchanged and skip-worktree files are seen.

At stop:

1. Worktree `HEAD` equals the base commit, else `head_moved`.
2. Take the snapshot. `diff-tree -r --name-status <previous snapshot> <tree>`: every path under `owns`, or under `new` and an addition, else `outside_ownership`.
3. No path in the **feature's** test lock changed, unless this task's plan line reopened it, else `test_edited`.
4. The feature's other work trees are unchanged; the ref digest and config hash of each feature repo are unchanged, else `foreign_change`. A remote-tracking ref for a feature branch that appeared or moved, or `branch.<feature branch>.remote` / `.merge` set in config, parks at once as `irreversible`: something was pushed. This check runs only in worktree mode and only until the repo's ship record leaves `none`, because after ship the operator pushes on purpose (a provider must be pushed to be released), and an in-place branch is the operator's, often already tracking a pull-request branch that colleagues push to. A push that updates no remote-tracking ref (to a URL, or with a refspec naming another branch) is not seen; the word list is what stops it.
5. Main-checkout fingerprints, for checkouts that are not in-place work trees: a difference is recorded as `main_checkout_changed` with the paths `status` shows, appears on the eval card, and must be acknowledged on the next approval card (D9). It catches new untracked and newly ignored top-level paths; it does not see content changes inside directories that were already ignored. The doctor's full inventory check does.

Rollback to a snapshot: `read-tree`, `checkout-index -a -f`, and removal of paths not in the tree, in the worktree only.

**Hand edits.** If the worktree differs from the last snapshot when an order is about to be released, a `confirm` card offers adopt (new snapshot) or exclude (roll back).

**In-place work trees** (17.2). The builder and the operator share the tree, so attribution is weaker and rollback is narrower:

- Step 1 becomes: the checkout is on the recorded branch and its `HEAD` equals the recorded head, else park `in_place_moved`. Checked at release as well as at stop.
- **Ownership in place is what the builder wrote.** A small-path task in place does not own `.`: it owns the paths its builder wrote through file tools, which `PreToolUse` records per order, plus files a builder's shell command created that are named in its `status.json` note under `created:`. Feature tasks keep their planned `owns`, narrowed the same way for directory prefixes. So operator edits elsewhere never count toward S caps, never appear in the diff as the builder's, and are never staged.
- Step 2: a changed path outside that ownership is **never handed to the builder to revert**; the builder cannot know whose it is. The stop records it and, if it is still there at the next release or at the diff card, the `in_place_foreign` card asks the operator.
- Paths in `excluded` are left out of every later diff, staging and check of ownership. They stay in the tree; they are the operator's.
- **Rollback in place touches only the task's own paths**, and is always preceded by a snapshot recorded as `rollback_point`. A `rollback_point` is also taken at **every** in-place release, so the operator's edits made before the order can always be got back. Ignored files are not in any snapshot; rollback never touches them. `janus restore <feature> <point>` is a request verb that raises a confirm card and restores the named paths from a point.
- The builder's shell is denied the commands that undo or move files (8.5), so nothing but janus's own rollback, and the operator, can revert anything in the checkout.
- Hand edits between orders inside owned paths raise the same adopt-or-exclude card; exclude means rollback as above.
- The main-checkout fingerprint (step 5) does not apply to this checkout; it is the work tree.

**Never on the default branch** (17.1) is checked in the release transaction for every order that may write, and again at stop: the target work tree's branch is not the default branch and `HEAD` is not detached. Failure denies the release (or blocks the stop) and parks `default_branch`.

**Test lock.** When the judge approves a task (or at `task_done` where the preset has no judge), the blob shas of files under the repo's `test_roots` that the task added or changed join the feature's lock set.

---

## 12. Checks

> Revision 4: a check may be a ratchet (23.4), and acceptance checks are approved on the plan card (23.5).

A check is `{ id, repo, argv, slots, timeout_s }`, approved on the repo's `setup` card and stored with its hash. An unapproved or changed check does not run.

- **Proposal.** At a repo's first touch the hook proposes checks from its manifests with a small table: `package.json` scripts `test`, `lint`, `typecheck`; Maven wrapper or `mvn` with `test`; Gradle wrapper with `test`; `pytest` when configured in `pyproject.toml` or `pytest.ini`. Nothing found: the card says so and the operator supplies one with `set check: <argv>`.
- `argv` is a list. Slots are filled from the task's `check_args`, one whole argv element each, validated against `[A-Za-z0-9_./:#-]+`.
- Run in the worktree as its own process group, through `hostos.py`; on timeout a polite stop, then a hard kill after 5 s.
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
| TOML (`tomllib`, D26) | `pyproject.toml` (PEP 621, Poetry), Gradle version catalogs | a file `tomllib` rejects |
| Requirements | `requirements*.txt`, includes, VCS and path references | — |
| YAML subset | OpenAPI (`info`, `servers`, `paths` keys, `$ref`), compose (`services`, `image`, `depends_on`, `environment` keys) | anchors, aliases, tags, nested flow style, multi-document |
| HCL subset | Terraform `module` (`source`, `version`), `required_providers` | expressions, `for_each`, heredocs |
| Proto | `package`, `import`, `service`, `rpc`, `message` | — |
| Declared keys | operator-declared strings, by `git grep <commit>` | — |

A reader that meets anything outside its subset stops and emits one `unparsed` fact with the reason. Any `unparsed` manifest makes that repo's fan-out `unknown`. Each reader has a corpus and a property test: expectation reproduced, or `unparsed`; never a wrong fact.

### 13.3 `fresh(scope)`

`fresh()` is local: it reads refs and objects already on disk and never fetches. What keeps the base ref current is the fetcher (13.5), which runs beside it.

```
for repo in scope (feature repos + graph neighbours):
    base = rev-parse <base_ref>                        # any git error -> UNVERIFIED
    age  = now - last successful fetch of repo         # reported in the stamp, never a verdict by itself
    if base != index[repo].commit:
        if index.commit is an ancestor of base:
            re-extract the graph-relevant paths in diff-tree(index.commit, base)
        else:
            re-extract the repo in full
    if repo has a feature work tree (worktree or in place):
        anchor = feature.repos[repo].base_commit        # not the moving base ref
        tree   = snapshot tree of the work tree
        if (anchor, tree) != overlay[repo]:
            overlay = facts at anchor (blob cache) + re-extract graph-relevant paths in diff-tree(anchor, tree)
mark knowledge-card lines stale where the cited path@blob no longer matches
verdict CURRENT, stamp {repo: (commit, overlay tree, fetched_at)}
```

`CURRENT` means "the graph matches what is on disk", and the status line shows the fetch age next to it, so a stale base is visible without being called unverified.

A feature's own repos are seen through their overlay, anchored at the feature's `base_commit` (the worktree's start, or the operator's `HEAD` in place), so an upstream move after the worktree was cut never shows the builder facts its tree does not have. The base layer, following the base ref, serves graph neighbours and the consumer search.

The stamp is re-checked inside the release transaction with one tree hash per work tree. A base ref that the background fetcher moved between `fresh()` and the transaction does **not** refuse the release: the stamp names the base sha it was computed for, the order is valid for that sha, and the next `fresh()` catches up. Only a work-tree change refuses, because that is what the builder will actually read.

**Before the graph exists** (Phases 1–3) `fresh()` has the same interface and a smaller body: scope is the feature's repos, it resolves the base ref and the worktree tree, returns `UNVERIFIED` on any git error, and produces the stamp. Phase 4 replaces the body.

### 13.4 Knowledge cards

> Revision 4: the `reuse` card is replaced by the ownership map, `owners.json`; see 23.1.

`knowledge/<repo>/<kind>.md`, kinds `commands`, `tests`, `style`, `rules`, `reuse`; at most 40 lines; every line ends `[path@blob]`. `commands` and `tests` come from manifests and the approved checks. `style`, `rules`, `reuse` are written by the cartographer, whose order is authorised once per repo when a feature-path slice first touches it, before that slice's design. A line without evidence is rejected at ingest; a line whose citation no longer matches is withheld. Re-derivation is a cartographer order the operator asks for from the status line (the typed verb `refresh knowledge`, confirmed on a card), never automatic; it runs before the next design order, which follows it.

### 13.5 Fetching (D20)

**The command**, exactly, run by `gitx.py` in the repo's main checkout:

```
git -c gc.auto=0 -c maintenance.auto=false -c credential.interactive=false \
    fetch --no-tags --no-prune --no-recurse-submodules --no-write-fetch-head --refmap= \
    <remote> +refs/heads/<default>:refs/remotes/<remote>/<default>
```

The explicit refspec plus `--refmap=` (empty) means the repo's own `remote.<name>.fetch` setting can neither widen nor remap it: without `--refmap=`, git's opportunistic update also moves any other remote-tracking ref the configured refspecs map the same branch to [checked by the reviewer on git 2.55, review.md R9]. One ref moves, and objects arrive. While the fetch runs it holds that ref's lock, so an operator's own `git pull` or an editor's auto-fetch in the same second can fail with "cannot lock ref" and should simply be retried; the fetch is kept short for that reason. Auto-gc and maintenance are off for this call so janus never repacks the operator's repository. The child runs under the rules of section 4 (no terminal, no prompt, time box `fetch.timeout_s`, process group killed). Credentials come from whatever the operator's git already uses non-interactively (an ssh agent, a credential helper); anything that would need to ask fails, and the failure is recorded with its first line of stderr.

**When.** The fetcher is a detached process (`python3 -m janus.fetch <workspace> <repo>`, started through `gitx.py` with the detached-child rules of section 4) started by a hook, never waited for by default. It holds `local/fetch/<repo>.lock` and writes `local/fetch/<repo>.json`: `{ started, finished, exit, old, new, err }`. A hook starts it for a repo when the last start is older than `fetch.min_interval_s`, at these moments: the session binds; an intake or plan card is issued; an order is authorised for a feature that touches the repo or its graph neighbours; ship prep begins; a feature is in `awaiting_external`. Fetch results are machine-local and are not ledger events; the ledger records what was used (`base_taken`, freshness stamps).

**Wait points.** Two moments need a base that is not merely what happens to be on disk: taking a worktree base (17.3) and the `Released` answer. Both run inside the `janus prepare` request verb, in the long `Bash` hook entry, never in `PostToolUse`. A wait point ignores `min_interval_s`, starts a fetch for every repo it needs at once (in parallel, not one after another) unless one is already running, and waits at most 10 s in total. Then:

- `Released`: only a fetch that **finished after the answer** counts.
- Worktree base: a fetch finished successfully within `max_age_s`: use the base ref as it now stands.
- Otherwise: park `fetch_stale`, with the age of the last good fetch on the card. `Use the base fetched <age> ago` proceeds. Being offline costs one card per wait point, never a stop in the middle of a grant.

Ship prep also waits up to 10 s, but never parks: the fetch only feeds the note "your branch is N commits behind `<base>` (fetched <age> ago)". In-place mode has no base to take (it starts from the operator's `HEAD`) and janus rebases nothing.

**What fetching never does:** update the operator's local branches, touch the working tree, fetch tags or other branches, prune, run in an agent, or happen inside `fresh()` or a ledger transaction. `fetch.enabled: false` on a repo turns it off; then the operator's own fetches are what move the base ref, as in revision 2, and wait points use whatever is on disk with its age shown.

---

## 14. Compatibility

> Revision 4: discharge runs in `janus close` at the end of each slice, not at converge; see 23.6.

- **Exported surface** per ecosystem: JVM public and protected signatures by line-level scan (declared low reliability); JS/TS `exports` and exported declarations of entry points; Python `__all__` and top-level names of public modules; OpenAPI paths and schemas; proto messages, fields, services; Terraform variables and outputs; declared keys.
- **Prediction, at design ingest.** A task whose `owns` covers files that carry exported surface, in a repo whose fan-out is known and above zero or unknown, or which is a provider or has external consumers, records `obligation_predicted`. The plan card lists them with the consumers found; approving the card acknowledges them and takes the migration note (`set note:`).
- **Arming, at build.** The task's actual surface diff is computed in the stop pipeline. Removals and signature changes inside what was acknowledged pass. Anything beyond it parks `obligation_armed`.
- **Discharge**, per (repo, slice), at converge: an ecosystem checker the repo already runs as one of its approved checks (recognised by its argv, such as `buf breaking` or `oasdiff breaking`, or named `compat`); otherwise `git grep` of each changed exported name in each consumer at its base commit; otherwise the operator's consumer build, as an approved check whose id starts `consumer`. These discharge checks run only at converge, never on a single task, since an acknowledged breaking change is expected to turn them red until the consumers move. Zero hits discharges. Hits are listed on the slice card against the acknowledged migration note.
- Unknown fan-out or external consumers are never discharged by search; they stay acknowledged-with-note and are named at ship prep.

---

## 15. Meter, context and routing

- **Usage** from transcripts: the agent's at `SubagentStop` step 1, the main thread's at `Stop`. De-duplicated by message id. Cost from `lib/janus/data/prices.json`, keyed by resolved model and token class: input, output, cache read, cache write for the 5-minute and the 1-hour lifetime separately (the API's usage splits writes by lifetime [docs, API]; whether Claude Code's transcript keeps that split is checked by the doctor's transcript-schema test, and if it does not, writes are charged at the 1-hour price), and the prompt-size step where a model has one. "Checked on" date in the file. No price appears in logic.
- **Projected cost** is shown on the plan card: tasks × the role profile's measured mean, per tier, plus the conductor's share from the model below.
- **Month roll-up** in `local/meter/`. Gates at 80% and 100% of `monthly_usd × share`. At 80%, `Switch strong roles to economy` routes the planner and reviewer to the economy model (Haiku) for the rest of that month: `janus next` names the model, `PreToolUse(Agent)` refuses a spawn that names any other model (or, unrouted, any model at all), and the grant's args carry it to converge's reviewer. Strong-tier runs are count-capped per stage (2 challenge rounds at spec, 2 at design, 2 converge per slice); a revision the operator asked for is metered but not counted.
- The meter sees this machine's bound sessions and their agents only, and its 5% accuracy claim covers the direct route only; a gateway's usage shape is unknown until probe 0.12's second part. `status` says both.
- **Context sensor**: `input + cache_read + cache_creation` of the last main-thread assistant row [probed], behind a schema self-test at bind. Fallback: hook-kept byte counters times the profile's factor. Soft threshold warns on the status line. Hard threshold appends `rotation_required`, marks the lease transferable, denies new spawns and workflows, and tells the operator to open a new session and type `/janus`.

**The conductor (D25).** Default Opus 5.5 at medium effort. List prices checked 2026-12-06 from the platform's model table: 4 USD per million input tokens, 20 output, 0.20 cache read, cache writes at 1.25× input (5 USD) for the 5-minute lifetime and 2× (8 USD) for the 1-hour one. No prompt-size step. The weak tier's model (Haiku 5.5) is 0.10 / 0.50 up to a 100k-token prompt and 0.50 / 2.50 above it.

What a main-session turn costs at context `C` [estimate]:

| Turn | Cost | At C = 50k |
|---|---|---|
| Warm (the previous turn started under 5 minutes ago, or under an hour on the 1-hour lifetime) | `C × 0.20/M` plus output, about 1k tokens with medium thinking | about 0.03 USD |
| Cold (the cache expired while the operator was away) | `C × 5/M` or `C × 8/M` plus output | 0.27 – 0.42 USD |

So the conductor's cost is driven by **operator pauses longer than the cache lifetime, times context size**. Cold turns are about ten times warm ones. Two consequences:

- **Rotation is triggered by cache state, not by a fixed size.** A fresh session costs one cold write of the base (about 39k tokens with rehydration, 0.19–0.31 USD), which is what any cold turn above 39k costs anyway; warm turns never justify rotating. What a rotation really costs is one operator action (open a session, type `/janus`). So: at `UserPromptSubmit`, when the gap since the last main-thread turn is longer than the cache lifetime and the context is above 1.5 times the base (about 60k), the status line suggests rotating now, before this prompt's cold write is paid; that is advice, not a park. The hard threshold stays as a quality and runaway guard, default 150k for this model, and refuses new spawns as before. Both live in the conductor's profile, which is created at bind from `conductor` (it is never spawned, so the first-spawn rule does not apply to it). A model with a price step keeps the old rule (both thresholds below the step).
- **Cards are worth batching for money as well as attention.** Each card answered after a pause is one cold turn.

For agents the price-step guard stays: a role agent's order plus its base is far below 100k, and the meter flags any agent row past a model's step, which on the weak tier means a builder that read too much.

**Drift.** At the first `Stop` after binding (the first prompt of a session has no assistant row yet), the hook compares the transcript's `message.model` and the payload's `effort.level` with `conductor` (`effort.level` on hook stdin was probed during planning, but not on the `Stop` event specifically; probe 0.12 confirms it, and without it only the model is compared). A difference is one line on the status channel and on the next card's digest. With `enforce: true` it parks `conductor_drift` until the operator switches.
- **Profiles** `local/profiles/<model>.json`, captured at the first spawn that resolves to the model: price class, step size, thresholds, characters-per-token factor, calibration results.
- A role whose (model, effort) has no passing calibration runs with an "uncalibrated" mark on the eval card.

---

## 16. Drivers

### 16.1 Dialogue driver

The main session, held to 7.6. The skill is at most 4,000 characters: do what `janus next <feature>` prints; when told to ask, call `AskUserQuestion`, expect the dialog to show a janus card instead of what it wrote, and treat the answer as the card's (the desktop model remarked on the mismatch every time otherwise [probed 2026-12-07, tests/probes/report.md]); never write. The `Stop` hook keeps it moving whenever `next` is its job (7.2), so progress outside a grant does not depend on the model remembering to continue.

`janus next` prints exactly one of: ask (a card is pending); start the workflow with these args; spawn this role with this token; run this request verb; wait for the operator; wait for an agent.

**Binding** happens in `UserPromptSubmit` when the prompt begins `/janus` [docs: the hook receives the line as typed; probe 0.15 confirms]. No model turn is needed to bind. Cases:

- No workspace: start registration.
- `/janus <text>` with no open feature, or with `new` as the first word: stage the text as intake and issue the intake card. If the text names exactly one registered repo id, that is the repo; otherwise the card's digest asks for `set repo: <id>`.
- One open feature: bind to it. Several: a choosing card (the four most recent; others by `/janus <slug>`).
- Binding starts background fetches for the feature's repos (13.5) and schedules the conductor drift check for the first `Stop` (15).
- Another session holds the lease: if it is `transferable`, or has no heartbeat for 15 minutes and no live agent, the lease moves without a card. Otherwise a `takeover` card; on yes the old lease becomes `detached`, and its session denies everything.

### 16.2 Grant driver

> Revision 4: the grant's args carry no `converge` token; the slice is closed by `janus close`, and the reviewer's one pass is spawned by the main session after it. See 23.6.

`workflows/slice.js`, run as `janus:slice`. Its `args` are produced by the hook when the grant starts or resumes and printed by `janus next`: the remaining work as issued tokens.

```json
{ "grant": "g7",
  "steps": [ { "b": "f3.s1.t03.b2", "j": "f3.s1.t03.j1", "rb": "f3.s1.t03.b3", "rj": "f3.s1.t03.j2" },
             { "b": "f3.s1.t04.b1", "j": "f3.s1.t04.j1", "rb": "f3.s1.t04.b2", "rj": "f3.s1.t04.j2" } ],
  "converge": "f3.s1.cv.r1" }
```

```
for s in args.steps:
    if s.b:                                              # null when the builder already finished
        r = agent(s.b, {agentType: "janus:builder"})    # prompt = the token, nothing else
        if r.status != "done": return
    if s.j:
        v = agent(s.j, {agentType: "janus:judge"})
        if v.status == "reject":
            agent(s.rb, {agentType: "janus:builder"}); v = agent(s.rj, {agentType: "janus:judge"})
        if v.status == "reject": return
if args.converge: agent(args.converge, {agentType: "janus:reviewer"})
```

`agentType`, `model` and `effort` in `agent()` options are [probed]. `PreToolUse(Workflow)` allows only this name with args equal to the grant's current args; an inline script and every platform resume are denied (7.6).

**Restart, not resume** (operator, 2026-12-07). A grant whose workflow stops early, for whatever reason, is started again as a fresh `janus:slice` run with args rebuilt from the ledger. This wastes no more agent work than a platform resume would: the stop pipeline (8.4) records each agent's result before the script's `agent()` call returns (probe 0.7: the workflow waits on `SubagentStop`), so finished calls are known to the ledger, and the one call in flight is redone either way (a resume's cache holds only finished calls). A fresh run costs one more launch, about 1k main-session tokens, and on desktop possibly a confirmation click. The call in flight goes through orphan recovery (8.2). Rebuilt args drop the finished parts of a step: a step whose builder order is complete is issued with `"b": null`, and the script skips a null token, so a run killed between builder and judge restarts at the judge.

The script's view of a status is model output and is not trusted. If it runs ahead of the ledger its next agent is denied at `janus order` and the script stops; if it stops early, `janus next` simply offers the workflow again with fresh args. Either way the cost is one economy spawn or one main turn. A resumed grant never re-requests a finished task because the args are rebuilt from the ledger.

A one-shot grant (`Approve and run to ship prep`) covers every slice of an S or M feature: all slice designs are produced and approved on the one plan card; at each `slice_ready` the hook passes the slice gate itself unless a stop condition of plan 4.12 fired or a main-checkout change is unacknowledged; the main session starts the next slice's workflow.

Stepwise mode uses one direct `Agent` spawn per task. Both drivers stay (probe 0.17, operator 2026-12-07): the direct path keeps janus usable where workflows are disabled, and the workflow's per-call overhead (its script text, echoed into the main session) is bounded by a size test on `slice.js`.

No parallelism.

---

## 17. Where work happens, shipping, lifecycle

### 17.1 Never on the default branch (D23)

Janus never writes to a work tree whose branch is the repo's default branch or whose `HEAD` is detached. A branch whose upstream is the base ref is allowed (`git switch -c fix origin/main` sets that upstream by default, and janus never pushes); the card digest notes it, because a plain `git push` from that branch would target the default branch. Worktree branches are created from the operator's branch pattern, and a pattern that would produce the default branch's name is rejected at `set`. The rule is checked in every write release (11), not only at setup, because the operator can switch a checkout's branch at any time.

### 17.2 In-place mode (D22)

**When it is offered.** For a repo entering build, in-place is offered only if all hold: the main checkout passes 17.1; the checkout's branch is not checked out by any janus worktree; `git status --porcelain` (without ignored files) is empty; no other open feature is in place in that checkout; the repo's base ref is known. Otherwise the card does not ask; if the only reason was uncommitted changes, its digest says "`<repo>` has uncommitted changes, so a worktree will be used".

**What changes in place:**

| | Worktree mode | In place |
|---|---|---|
| Work tree | `wt/<slug>/<repo>` | the main checkout |
| Branch | new, from the pattern, at the fetched base | the operator's current branch, never created or deleted by janus |
| Base commit | base ref at worktree creation | the branch's `HEAD` at start |
| Provisioning recipe | required | none: it is the operator's own environment |
| Checks | in the worktree | in the checkout; their ignored outputs are the operator's usual build outputs |
| Reconciliation | 11 | 11 plus the in-place rules |
| Rollback | whole tree | owned and new paths only, after a `rollback_point` snapshot |
| Abandon | remove the worktree; delete the branch if it has no commits | `Keep the changes` or `Roll back the change` (owned paths, snapshot first); the branch is untouched |
| Footprint test | section 3 point 1 exactly | point 1 with its in-place exception |

While an order is live in an in-place checkout, the status line says so: `builder editing <path> — don't switch branch here`. That is the only prevention; switching is detected at the next release or stop and parks `in_place_moved`.

The operator's own commits on the branch during a feature are allowed: they move `HEAD`, park `in_place_moved`, and `Adopt the new HEAD` takes the commit as the new base. If that commit contains the builder's work, the evaluated tree still matches at ship time and nothing is lost.

### 17.3 Preparing a repo: `janus prepare`

Card answers are only recorded in `PostToolUse`. Anything slow that follows, for every repo entering build for the first time, runs in the request verb `janus prepare <feature>`, which the main session is told to run next and which `PreToolUse(Bash)` executes under the long timeout (7.1: the largest of the commit and recipe time boxes, plus 60 s). Each step appends its event, so a killed run resumes from the ledger.

1. Worktree mode: take the base at a fetch wait point (13.5), all repos in parallel; `base_taken`.
2. Worktree mode: `git worktree add -b <branch> <state home>/wt/<slug>/<repo> <base commit>`; then the approved provisioning recipe: copy listed ignored files from the main checkout, run the setup argv through `checks.py`. If the repo sets `core.hooksPath`, check it resolves to an existing directory in the new worktree (husky points it at a generated, ignored directory); if not, the recipe must recreate it, else `Approve and commit` is withheld for this repo and the card says why.
3. In place: record `base_taken` with the branch `HEAD`; nothing else.
4. Run the repo's first check once, if `setup` has not.

Failure parks `fetch_stale` or `env_blocked`.

### 17.4 Ship prep and commit for me (D24)

**Ship prep** for a repo, when its last slice is ready, or at `diff_review` on the small path: a short fetch wait that never parks (13.5); `ship.py` drafts a commit message in the repo's convention (subject style and body read from the base's `git log`; no mention of the harness, no trailer) into `local/ship/<feature>/<repo>.msg`; the card digest shows its first line, the branch, check results at the evaluated tree, acknowledged compatibility notes, and how far the branch is behind the base. `janus ship <feature>` prints the full text and the exact commands for the operator who commits by hand.

**Commit for me.** Answering `Approve and commit` (or `Commit for me` on the `ship` card) appends `commit_requested`. The main session's next action is the request verb `janus commit <feature> <repo>`, which `PreToolUse(Bash)` executes:

1. Inside `transact()`: the gate passed at the current epoch; no order is live; the repo has a `commit_requested` and no `ship_committed`; 17.1 holds.
2. Snapshot the work tree. It must equal the evaluated tree (after leaving out `excluded` paths in place), else park `changed_since_evaluation`.
3. Stage. Worktree mode: `git add -A` into the worktree's own index. In place, `Commit for me` is offered only when the checkout holds **nothing but the change**: `excluded` is empty, nothing is staged (`diff --cached --quiet`), and `status --porcelain` lists only the change's paths. Otherwise the card offers `I'll commit` alone and says why. The reason: commit tooling such as the pre-commit framework stashes unstaged changes and checks out the tree before its hooks run, and lint-staged moves `refs/stash`; with operator edits present, a killed or failed commit could leave them only in a tool's cache. When allowed: `git add -- <path list>` with literal pathspecs.
4. Take a `rollback_point`. Then `git commit -F <message file>` in the work tree, under the rules of section 4, `GIT_EDITOR=true`, time box `commit.timeout_s` (default 300, since a first run of pre-commit installs its environments). On timeout: `SIGTERM`, then 30 s, then `SIGKILL`; with step 3's rule nothing but the change can be lost, and the snapshot holds the change. The repository's own hooks run; janus never passes `--no-verify`, never sets signing either way, never amends.
5. Read the result. No new commit: park `commit_failed` with the first 600 characters of output; if a hook rewrote files before failing, the next release sees a hand edit. New commit whose parent is the old `HEAD`: append `ship_committed (by: janus)`; if its tree differs from the evaluated tree (a hook formatted something), the repo's checks re-run on it under the commit-detection rule below.

The commit carries the operator's git identity, because the operator asked for it; the eval card says `committed as <user.name> on <branch>` and prints the push command. Janus never pushes and never opens a pull request. A one-shot grant never commits by itself: the commit is always its own answer on a card.

**Commit detection** (the operator commits by hand). At the next operator prompt the hook compares the branch tip with the evaluated tree. Equal: `ship_committed (by: operator)`, no card. Different (a formatter, a hand edit, a partial commit): the repo's checks re-run on the committed tree; green continues, red parks.

**Base drift.** If the base ref moved since the worktree was created, ship prep says so. Rebasing is the operator's; afterwards the hand-edit card adopts the result and slice-level checks re-run.

### 17.5 Lifecycle

- **Abandon** (card): worktree mode as in the table above; archive `features/<slug>/` under `features/.archive/`; remove `objects/<repo>/` entries for the feature. A branch with operator commits is kept and named.
- **Done** leaves worktrees in place, because a pull request may come back with review comments. While a worktree exists its branch cannot be checked out in the main checkout (git refuses a branch checked out twice); the eval card says so. The status line offers `janus clean <feature>`, a request verb that raises a confirm card and removes the feature's worktrees (branches stay).
- **Deleted worktree directory**: found at the next release; park `worktree_missing`.
- **Leases** are never deleted by time. A stale one is taken over under the rule in 16.1.

---

## 18. Doctor

Runs from a terminal or as a main-thread verb. Writes only machine-local files. Built in stages (D18); the phase is in the last column.

| Check | Fails when | Phase |
|---|---|---|
| Python | below the floor, or not found by the shim; names the interpreter found (macOS's system `python3` is 3.9) | 1 |
| Plugin | hooks not registered; a second enabled plugin named `janus` (one set of hooks is dropped [docs]); code older than state schema | 1 |
| Heartbeats | no handler has run in a bound session; an entry without its exit | 1 |
| Locking | the lock or atomic rename misbehave on the state home | 1 |
| WSL2 drives | on WSL2: the state home is on a Windows drive under `/mnt/` (fails); a registered repo is (warns, because locking, rename and speed differ there) | 1 |
| Git | older than 2.29 (`--no-write-fetch-head`); a registered repo missing or its remote changed | 1 |
| Fetch | per repo: the last fetch failed, with its first stderr line (credentials that need a prompt are the usual cause); fetch disabled is reported, not failed | 1 |
| Conductor | the last bound session's model or effort differs from `conductor` | 2 |
| Commit hooks | a repo's `core.hooksPath` does not resolve inside its worktrees | 1 |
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

Closed with Phase 0 on 2026-12-07. Evidence: [tests/probes/report.md](../../tests/probes/report.md); one row per fork with what became dead and which conditional tasks were struck: [tests/probes/decisions.md](../../tests/probes/decisions.md). Terminal and headless rows were run by the agent, desktop rows by the operator. **The IDE was not probed, and desktop 0.9 ran only in auto mode**: the operator closed the phase without those runs. Where a cell rests on another surface's evidence it says "assumed", and section 21 carries the risk and the check that catches it.

| Probe | Question | Result | Side taken |
|---|---|---|---|
| 0.1 | Hook deny holds in bypass, auto, accept-edits, don't-ask | Holds in all four, main thread and agent | Other side: modes allowed (7.7) |
| 0.2 | `AskUserQuestion` replacement; answer payloads | Terminal, desktop: replacement works with `updatedInput` only; `allow` skips the dialog; dismissal fires nothing (terminal) or `[No preference]` (desktop); no timeout. IDE assumed as terminal. | Default (9.2); verify mode struck |
| 0.3 | Transcript row present at `UserPromptSubmit` | Never present at hook time (terminal, desktop) | Default: typed verbs raise a confirm card; no typed approve (7.4) |
| 0.4 | `systemMessage` operator-only | Terminal: yes. Desktop: shown to nobody. IDE assumed as desktop. | Split: terminal default; elsewhere status only through cards and `janus status` |
| 0.5 | `onFailure: "block"` | Blocks unstartable, timed-out and exit-1 hooks, main and agent | Default |
| 0.7 | `SubagentStop` block continues; hook duration | Continues plain and workflow agents; 240 s hook honoured | Default; detached checks struck for time boxes up to 180 s |
| 0.8 | Workflow args, payloads, wake, resume | Args visible; resume arrives without `name` | Default; every platform resume denied, grants restart (16.2) |
| 0.9 | Hook allow suppresses prompts outside the session directories; no repo writes | Terminal: yes, including the `Workflow` confirmation; nothing written. Desktop: `Workflow` confirmation shown despite `allow` (auto mode); other tools untested. IDE assumed as terminal. | Default: worktrees under the state home; added-directory mode struck |
| 0.10 | Instruction files in `omitClaudeMd` agents | Root file never; a nested file under the session directory loads when the agent reads beside it; an external worktree's never | Default: worktree mode is uniform; in place, orders say the order wins over instruction files |
| 0.11 | Hook environment equals the Bash tool's | Terminal, desktop: identical `PATH` and toolchain. IDE assumed. | Default: checks, fetch and commit inherit; environment capture struck |
| 0.12 | Context sensor; gateway usage | Local: sensor fields present, `Stop` carries `effort.level`, transcript keeps the cache-write split, transcript pricing equals reported cost | Default; gateway half not available |
| 0.13 | Managed policy and distribution | Not available as of 2026-12-07 | Install as a user plugin; blocks P7 |
| 0.14 | Locking and atomic rename on the state-home path | Sound on ext4 under `~`; `/mnt/c` loses concurrent appends | Default; `/mnt/c` refused (P1-01) |
| 0.15 | `/janus` in `UserPromptSubmit` | Arrives verbatim, with or without a skill | Default: bind there |
| 0.16 | Parallel tool calls | Hooks run concurrently | Default: `transact()` |
| 0.17 | One-step workflow vs direct spawn | Workflow about 1.0k more main-session tokens | Default: two drivers (operator) |
| 0.18 | Agent shell directory; caller identity | Starts in the session directory, `cd` not kept; no caller identity | Default: `cd` prefix rule |

Dropped: 0.6 (D2).

---

## 20. Testing

Runner: `python3 -m unittest` through `tests/run.sh`, which takes `PYTHON=` (3.11 or later). Every layer runs on WSL2 in every phase; the same suite runs on each other platform in Phase 7 (D27), with payload fixtures recorded per platform. Fetch is tested against a local bare repository as the remote, never the network.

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
| N4 reading: branch refs, worktree registrations, fetched objects and one remote-tracking ref per repo inside `.git/`; in-place edits and commits by request | decided | Accepted with D15, D20, D22 and D24. The alternative was full clones under the state home. |
| Fetch credentials | platform | Every prompting route git and ssh know is switched off (section 4), so a fetch that needs a person fails instead. A credential helper that ignores all of those could still open a window; the first fetch per repo is run by the doctor at registration so that would happen once, in front of the operator. |
| In-place attribution | detection gap | Operator and builder edits in the same file the builder wrote, during one order, cannot be told apart; the diff card is where the operator sees it. Rollback in place is limited to the task's own paths and always recoverable from a snapshot, but ignored files are in no snapshot. |
| In-place builder shell | reliability | The extra deny list (8.5) may cost a weak builder turns; it is calibrated with the rest in Phase 2. |
| Commit hooks | portability | A repository hook that needs a terminal or a long time fails the commit; the card falls back to `I'll commit`. Signing that needs a pinentry fails the same way. |
| Conductor cost | estimate | Section 15's figures assume about 1k output tokens per turn at medium effort and one cold turn per answered card. To be measured in the Phase 1 live run. |
| Release by patch-id | correctness | A squash merge that combines the provider change with other commits matches neither ancestry, patch-id nor tree; the operator answers the `release` card instead, which was issued at once. |
| Touch counts | estimate | Paper count after D19: S 3; 12-task M under one grant about 8 plus parks; 60-task, 8-slice L about 35 plus parks. To be measured in replay (Phase 5) and in the beta. |
| Bound main session cannot read code | usability | Strict by design; the beta measures how often the operator leaves the session. |
| `cd` prefix and word list on builder shell | reliability | A weak builder may burn turns on denials. Calibrated in Phase 2; relaxed if probe 0.18 shows the platform sets the directory. |
| Main-checkout fingerprint misses writes inside already-ignored directories | detection gap | Covered only by the doctor's inventory, which is not run per task. |
| Answer-timeout setting | platform | Cards are withheld while it is on and unproven. If it is set by managed policy, janus cannot be used until probe 0.2 clears it. |
| Session-ending by hook | platform | The documentation mentions a `continue: false` output that "stops processing"; whether it helps forced rotation is unknown and nothing relies on it. |
| Check environment on GUI surfaces | portability | Fork in section 12. |
| Only WSL2 until Phase 7; no CI | coverage | Phases 1–6 are gated on WSL2 alone (D27). What only a real machine shows (GUI-launched hooks and `PATH`, case-insensitive file systems, line endings, Keychain and Windows credential managers) waits for the Phase 7 platform runs; the seam keeps the fixes local. |
| Subset readers | correctness | Wrong becomes `unknown`, which parks. Expect Gradle to be mostly `unparsed` on real builds. |
| Single operator (Q6) | scope | Two people on one state home break leases and the meter. |
| Nested probe runs (P0-01) | decided | Standing consent given by the operator on 2026-12-06 for nested `claude -p` probe runs from an agent session, Phase 0 onward. Scope: the probe kit under `tests/probes/kit/`, on economy-tier models, in throwaway directories under the session scratchpad; no pushes, no writes to a registered repository's main checkout. On 2026-12-07 the operator extended it to everything on the terminal surface, 0.1 included. |
| Unprobed surfaces | platform | The IDE was never probed and desktop 0.9 ran only in auto mode (operator decision, 2026-12-07). Assumed: the IDE behaves as terminal for 0.2, 0.9 and 0.11, and as desktop for 0.4. What catches a wrong assumption: card capture accepts only an option label, so a different dismissal shape cannot approve; the footprint check (section 3) and the doctor fail on any `.claude/settings.local.json` or other write in a main checkout, so an unsuppressed prompt answered with "don't ask again" is caught; checks, fetch and commit report a missing tool instead of failing silently. P1-T2 (live tracer two) runs on the operator's primary surface and exercises 0.2 there. |
| Documentation facts were read through an extractor | evidence | Every [docs] tag that code depends on is re-confirmed by a probe or the live tracer before the code relies on it. |

---

## 22. Traceability

| Need | Where met | Proved by |
|---|---|---|
| N1 | 8.3, 16, 7.6 | Role start-up budgets; main-session growth per slice (P5 exit) |
| N2 | 10, 9 | Seeded-gap recall, one card per round (P3 exit) |
| N3 | 8.5, 15, 16.1 | Builder 8 of 10 on economy (P2 exit); meter within 5% |
| N4 | 3, 11, 17, D13, D15 | Footprint layer on every scenario, including the badly behaved actor |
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

---

## 23. Gates (revision 4)

Folded in from [docs/design/gates.md](../design/gates.md) on 2026-12-09; that file keeps the argument and the operator's seven decisions (G1 to G7 here). Where this section and an earlier one disagree, this section wins, and the earlier text carries a pointer. Built in the stages of tasks.md, Phase G.

**The model.** Three questions, four checkpoints, no new card.

| Gate | Produces | Checked in code | Judged | Card |
|---|---|---|---|---|
| 1. What | `spec.md`: requirements with ids, at least one acceptance example each, an out-of-scope list | 23.5 | the reviewer's challenge (10) | spec |
| 2. How | `delta.json` (the map delta), then `tasks.jsonl`, each task bound to one owner; `acceptance.json` (the examples as checks) | 23.3 | the reviewer's challenge, on the delta only | plan, with the delta digest |
| 3a. Built, per task | the task's verdict | checks, reconciliation, ownership conformance, diff ratchets (23.4) | the judge, two questions | none unless it parks |
| 3b. Built, per slice, repo and feature | discharge; acceptance and whole-diff ratchets; the traceability table, the updated map | 23.6 (`janus close`) | one `unrequested` pass | the feature's last slice card or its ship card |

### 23.1 The ownership map

`knowledge/<repo>/owners.json` in the state home, never in the repository:

```json
{ "schema": 1, "rows": [
  { "concept": "RetryBudget", "paths": ["src/retry/"],
    "surface": [ { "name": "Budget.allow", "path": "src/retry/Budget.java", "blob": "<sha>" } ],
    "does": "counts attempts, refuses past the limit", "not": "time or config code" } ] }
```

- `concept` matches `[A-Za-z][A-Za-z0-9_.-]{1,39}` and is unique in the file. `paths` are files or directory prefixes (the path rules of 5.4); no path is listed by two rows. `surface` has at most 12 entries, each a top-level name defined in `path`, cited by blob. `does` and `not` are at most 160 characters each.
- **Who owns a file** is the row with the longest path prefix that covers it (`owners.owner_of`), found by walking a tree keyed on path parts: the cost is the path's depth. A file no row covers has no owner.
- **Staleness, as for knowledge cards (13.4).** A row any of whose cited blobs no longer matches the commit an order works from is withheld from that order and named in it. It is never trusted and never deleted by time.
- **It is built lazily and it grows.** The cartographer's order writes `owners.json` in place of `reuse.md`. It is authorised before a design when the repo has no cartographer files yet, when fewer than half of the request's anchor files have an owner in the map, and on `refresh knowledge`: at most 40 rows per order, for the concepts near the spec. Janus computes what "near" means and hands it over: the anchor files (at most 12 source files holding the request's words at the base, tests aside), their definitions, and the files at most two import edges away, capped at 40 files. The cartographer names files and definitions; janus stamps each surface entry with the blob of the file that defines it, and refuses a name the file does not define. The cartographer names the concepts, groups the paths and writes `does` and `not`; rows for concepts the map already has are replaced, the rest are added. `style.md` and `rules.md` are unchanged.
- **The delta lands at ship.** When a repo's ship record becomes `committed`, the approved delta's rows for that repo are written into its map, with surface blobs from the committed tree.
- **Janus's own map** is `docs/v2/modules.md`, read by `tests/unit/test_hygiene.py` into the same row shape.

### 23.2 Definitions and edges

Two extractors, both pure functions of `(path, text)`, cached by blob beside the graph's blob cache, with no build and no dependency. Not SCIP, not a language server, not tree-sitter, not GraphRAG (G7).

**Definitions** (`definitions.py`): the top-level functions, classes and types of a file, each `{name, kind, line, end, signature}`. Python through the standard `ast` module, which is exact. Other languages through one pattern per language family over lines at nesting depth zero (Java and Kotlin: depth one inside the file's top-level type), reliability `approximate`. When `ctags` (universal-ctags) is on `PATH`, files in a work tree are read through it instead of the patterns, reliability `exact`. A file in a language with no pattern yields nothing and is named `unparsed`.

**Import edges** (`imports.py`): file-to-file edges inside one repository, from import lines: Python `import a.b` and `from a.b import c` (relative forms included), Java and Kotlin `import a.b.C`, TypeScript and JavaScript `import … from './z'`, `export … from`, `require('./z')`, Go `import "module/pkg"` resolved through `go.mod`. A target is resolved against the commit's file list; one that names nothing in the repository is an outside dependency and is dropped. A form the pattern does not know (a computed `require`, `importlib`, a star re-export it cannot follow) emits `unparsed` for that file, never a guessed edge. Each language has a corpus and a property test as the manifest readers do (13.2): the expected edges, or `unparsed`.

`git grep -w` fills two gaps, and its edges are `approximate`: Java and Kotlin classes in the same package, which need no import; and the reverse direction ("who imports this file"), where a grep for the module's name finds candidates whose import lines are then read exactly.

**The planner's slice of the map** (`owners.near`): from the anchor files to their owners, then along edges for at most 2 hops, at most 20 rows. Edges between repositories stay the manifest graph's (13.1). The cost depends on the hops and the cap, not on the size of the map or the repository.

### 23.3 Gate 2: the delta, then the tasks

The planner's design draft is now `design.md`, `slices.json`, **`delta.json`**, `tasks.jsonl` and `acceptance.json` (23.5). It is written **once per feature**, for every slice (G1).

`delta.json`, a list:

```json
{ "concept": "RetryBudget", "repo": "billing-api", "change": "new | changed | mapped",
  "paths": ["src/retry/budget.py"], "surface": ["RetryBudget"],
  "does": "counts attempts, refuses past the limit", "not": "time or config code",
  "reason": "no owner counts attempts today" }
```

A task (5.4) gains two keys and loses one obligation:

```json
{ "id": "t04", "slice": 1, "title": "…", "requirement_ids": ["R3"],
  "owner": "RetryBudget", "uses": ["Clock", "Policy"],
  "new": ["src/retry/budget.py", "tests/test_budget.py"], "checks": ["unit"] }
```

- `owner` is one concept: a row of the repo's map (not stale) or of the delta. `uses` lists concepts the task must call instead of writing again.
- `owns` is **derived**: the owner's paths. The planner may still write `owns` to narrow it, and then every path must lie inside the owner's paths. `new` paths lie inside the owner's paths too. **Test files are exempt** from both rules (a path under the repo's `test_roots`, or one that looks like a test where none are declared): a task writes its tests where the repository keeps tests.
- The small path's synthesised task has `owner: "."`, which owns the repository.

Checked at ingest, each failure one line the planner can act on:

1. Every requirement is covered by a task or a slice gate (as before), and **every listed slice has tasks**: no slice is left to be designed later.
2. Every task has exactly one `owner`, found in the map plus the delta; every `uses` entry likewise.
3. No concept has two owners: a `new` or `mapped` row whose concept the map already has, or whose path another row lists, is refused; a `changed` row names a concept the map has. `mapped` is for code that exists and has no row yet (the map grows a feature at a time): its paths are in the base tree.
4. A `new` row has a `reason`.
5. Task paths fall inside the owner's paths (above).
6. Size: a task has at most 8 paths in `owns` plus `new`, and its `uses` surfaces fit their share of the order (below) **[assumed]**; a delta has at most 12 rows.

**Orders.** A builder's order gains `USE, DO NOT RE-IMPLEMENT:` with one line per surface symbol of each `uses` owner: its signature and `path:line`. Signatures only. They are counted inside the 2,500-token code budget and may take at most a fifth of it; over that the design is refused at ingest, not the order at release.

**The plan card** gains the delta digest, at most 8 lines (G4), one per row: `New owner <concept> <first path> <does>`, `Changed <concept> <does>`, and one `Uses` line naming the owners the tasks call. More rows than lines end with `+N more in delta.json`.

**The reviewer's design challenge** reads the delta and the map rows near it, and asks one thing: is this concept already owned somewhere. It runs once, on the first design.

**The planner sees the map** in its design order: the rows near the feature in its repo (23.2), and up to 8 rows of every other mapped repo. The cartographer maps the feature's first repo only; owners in the feature's other repos come in as `mapped` rows of the delta.

**An order's reason reaches the planner.** A planner delta order carries the text it was authorised with (a park's text, the 3b findings, the slice it must add tasks to) in its `DO` line. Before revision 4 that text was recorded on the event and never read, so a redesign after converge was written blind.

**What is cut** (G1, and the M/L split):

- The per-slice design loop. `slice_ready` no longer leads to `design`: approving a slice card opens the next slice's build directly (through `janus prepare` when its repo is new to the feature), under a new grant of the kind chosen on the plan card. After a `Released` answer the same `janus prepare` call that waits for the consumer's fetch goes on to take its base. The plan card's `Where` questions cover every repo entering build, not only the first; an answer is kept until that repo's slice opens. The plan card is issued once per feature, and again only for a delta (a `Replan`, converge findings at 3b, `Request changes`, a scope change).
- Slices order repositories (provider before consumer, `awaiting_external`); a single-repo feature normally has one.
- Sizes M and L. A feature is `S` or `feature`. `Approve and run to ship prep` is offered when the design has at most 15 tasks **[assumed]**, whatever the number of repos.
- `Replan` joins the park options of `outside_ownership` and a second `judge_reject`: the task goes back to the planner with the park's text and returns behind the plan card. `needs_context` (`Add pointers`) and `turn_cap` (`Split the task`) already do this.

### 23.4 Gate 3a: per task, automatic

Added to the stop pipeline (8.4), between reconcile and checks, and to re-evaluation:

**Ownership conformance.** The definitions the task's diff adds (present in the stopped tree, absent from the task's base tree) are listed per file. Each must be in a file whose owner (23.1, the map plus the approved delta) is the task's `owner`, or in a test file. Anything else is the verdict `outside_ownership` with the names: one block for the builder to move it, then the park, whose `Accept the paths into this task` takes the named files into the task. The small path, with owner `.`, always conforms. A source file in a language no extractor reads is not checked, and the card that shows the task's findings says so. The path fence (11) already keeps a task inside its owner's prefixes, so this check decides the case the fence cannot: an owner nested inside another's prefix (`src/retry/` inside `src/`). An edit there that defines nothing passes; a new function or class does not.

**Diff ratchets.** A check may be approved as a ratchet (`"ratchet": true` in its record): the repo's own linter, copy-paste detector or dead-code finder, proposed as such from the manifests (`lint` scripts, `ruff`, `eslint`, `jscpd`, `vulture`, `pmd cpd`, by argv) and shown as such on the setup card. A ratchet's exit code is not its verdict. Its output lines, with line and column numbers removed, are a multiset of findings; the baseline is the run on the pristine work tree during `janus prepare`. Numbers that are not part of a rule code (line and column numbers, counts in a summary line) are replaced before comparing, so a finding that only moved is the same finding. At a task's stop the ratchet passes when the tree has no finding beyond the baseline (G2: this diff adds no new findings). New findings block once, at most 600 characters, then park `check_failed`. A clean run lowers the baseline to what is left, so a finding that went away may not come back. In place the checkout is clean when the feature starts (17.2), so the baseline is taken at `janus prepare` there too. A ratchet with no baseline (approved after the feature was prepared) is run and not judged. A ratchet is never the check `prepare` must see pass, and its exit code is never evidence for a judge's reject.

**The built-in scan (`hygiene.py`) is the fallback** for a repo with no approved ratchet of that kind, and every line it puts on a card or in an order starts `built-in scan:`.

**The judge** gets the task's map rows (its owner, and each `uses` owner with its surface) and is asked two things: does the diff meet its requirement ids, and does it call its `uses` owners instead of copying them. The evidence rules (8.3, 11) gain one kind for the second question: `{"uses": "<owner>", "file": …, "line": n}`, which stands when the owner is one of the task's `uses` and the line is a changed line.

### 23.5 Gate 1: acceptance examples

A spec line `R<n>: …` is followed by one or more example lines, each starting `Observe:` (new behaviour a command or a running instance can show), `Keep:` (behaviour that exists and must still hold: no regression; operator, 2026-12-09) or `By eye:` (a judgement no command can make). `## Out of scope` is required, with `- none` allowed, and nothing listed under it is a requirement, whatever it is numbered. Checked at spec ingest: every requirement has an id and at least one example; the caps of P3-02.

**Translation (G3)** happens at gate 2. `acceptance.json`, a list, one entry per `Observe:` line:

```json
{ "requirement": "R2", "example": 1, "repo": "billing-api",
  "argv": ["mytool", "export", "--format", "csv", "fixtures/two.json"],
  "expect": { "exit": 0, "stdout_contains": "id,name" },
  "start": ["npm", "run", "serve"], "ready_s": 30, "timeout_s": 120 }
```

or `{ "requirement": "R5", "example": 1, "prose": "why no command can show this" }`.

- `argv` is a list, run without a shell in the repo's work tree, under the rules of 12. `expect` is an exit code and optionally a literal the output must contain. `start`, optional, is a long-running command (the running instance): janus starts it as its own process group, runs `argv` once a second until it meets `expect` or `ready_s` passes, and stops the group. A Playwright or other end-to-end test the planner binds to a task is an `argv` like any other.
- Every `Observe:` and `Keep:` line has an entry, counted per requirement from 1; a `Keep:` entry says `"keep": true` and an `Observe:` entry does not; a spec with no `Observe:` line needs no file. The translated checks are listed on the plan card under `Done when:` (six lines, then a count) and approved with it: `acceptance.json` is one of the plan gate's artifacts (9.3), and a file that no longer hashes to what was approved does not run.
- **The guard: an `Observe:` check must fail on the base, and a `Keep:` check must pass there.** A `Keep:` check that fails on the base keeps nothing and is sent back the same way; red at close, it is a regression. `janus prepare` runs each one on the pristine work tree after the recipe and the ratchet baselines, once per approved `acceptance.json` and repo. One that already meets its `expect` tests nothing: the grant ends, the feature goes back to `design` with a planner delta order naming it, and the plan card is issued again; approving it leads through `janus prepare` once more, so the rewritten checks are guarded before anything is built. In place the checkout is clean at that point (17.2), so the guard is the same. A check added or changed by a later delta, after work is built, is not guarded: there is no pristine tree left to run it on.
- `By eye:` lines and `prose` entries go to the feature's last card as "check by eye", with what to look at.

### 23.6 Gate 3b: per feature

A slice whose last task is accepted is **closed in code** before its card (or, under a one-shot grant, before the gate is passed for the operator). The main session's next action is the request verb `janus close <feature>`; nothing is authorised while it is due.

Every slice:

1. **Discharge** of the slice's armed obligations (14), which converge used to trigger.

A repo's last slice, also:

2. **Acceptance.** Every translated check of that repo runs on the built tree and must meet its `expect`.
3. **Ratchets, whole diff.** Each ratchet runs once more against the pristine tree's findings.

The feature's last slice, also:

4. **Traceability.** Each requirement is `met` (all its acceptance checks are green; or a done task that names it locked a test file, which D14 does only for a task that was accepted; or a slice gate carries it), `by eye` (it has only `By eye:` examples or `prose` entries, and no test), `failed` (an acceptance check is red) or `untested` (it has a translated check that did not run). The table is written to `features/<slug>/trace.json` at every close; a requirement with tasks still to build is `pending` there. The last slice card shows it in one line, then up to four "check by eye" lines.
5. **Unrequested.** After a clean close, on presets with `unrequested`, one reviewer order reads the feature's diff against the spec and lists only what was built that no requirement asked for. It is the reviewer's only class of finding now.

Red acceptance checks, new ratchet findings, `untested` requirements and unrequested findings go to the planner as a delta (new tasks behind the plan card), at most twice for a slice (the strong-tier cap of 15); after that they are on the slice card as still open, and the operator approves or asks for changes. A delta task that edits a file an earlier task created names that task in `depends_on`, as any task does.

The per-slice `converge` stage and its three other classes (`missing`, `partial`, `contradicts`) are cut: steps 2 and 4 decide them. The grant's workflow no longer carries a reviewer token.

**The delta lands in the map** when a repo's commit is recorded (`ship_committed`): its rows join `knowledge/<repo>/owners.json`, each surface name cited by the blob of the file that defines it in the committed tree. A name the tree does not define is left out of the row.

### 23.7 Decisions

| id | Decision (operator, 2026-12-09) |
|---|---|
| G1 | Design once per feature, not per slice. The 3b pass and `Replan` cover what later tasks learn. |
| G2 | A ratchet on a repository janus did not build means: this diff adds no new findings. |
| G3 | Acceptance examples are translated into executable checks that must fail on the base; what cannot be translated is prose the operator reviews. |
| G4 | The delta digest is on the plan card, at most 8 lines. |
| G5 | All of this lands before the beta. |
| G6 | Both drivers stay. |
| G7 | The map is a path tree, manifest edges between repos, import-pattern edges inside one with `git grep -w` for the gaps; definitions from ctags, patterns or Python `ast`. |
