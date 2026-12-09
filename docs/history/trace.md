> Historical. Describes the build, not the current behavior.

# Janus v2: requirements traceability

Every requirement of [spec.md](spec.md), sections 3 to 20, mapped to the code that meets it and the tests that prove it. Written 2026-12-09 against `janus-v2` after the 16 audit gaps were closed. Module names are under `lib/janus/`; tests under `tests/`.

Status:
- **Built**: code and a test exist.
- **Partial**: built, but a stated part is missing or untested; the note says what.
- **Gap**: not built. Each gap is listed again at the end for the operator to build or cut.
- **Cut**: removed by an operator decision (date given).

## Sections

| § | Requirement | Code | Tests | Status |
|---|---|---|---|---|
| 3 | Zero footprint in a main checkout; only the feature refs and config spec 3 allows | `footprint`, `reconcile`, `gitx` | replay footprint layer in every scenario (`support/replay.inventory`), `replay/test_in_place`, `replay/test_doctor` | Built |
| 4 | Standard library only; seams: paths, platform, subprocess | `paths`, `hostos`, `gitx`, `checks` | `unit/test_seam`, `unit/test_hygiene` | Built |
| 4 | Module budgets (machine 550 lines, ...) | `machine` is 1,543 lines (its pure state readers are in `reading`), `ship` 867, `stop` 655 | `unit/test_hygiene` size caps (machine 1,545, others 700) | Partial: caps enforced, budgets of spec 4 not met |
| 4 | Agent usage read through one function | `transcript` (2026-12-09) | `unit/test_transcript` | Built |
| 4 | Nothing outside `paths` joins a path under the state home | `paths` (2026-12-09: all joins moved) | `unit/test_hygiene` `state_paths_only_in_paths` | Built |
| 5.1 | Workspace record, local paths, registration | `workspace`, `intake` | `replay/test_workspace`, `unit/test_workspace12` | Built |
| 5.2 | `feature.json` and its repo entries | `intake.record_repo` | `replay/test_multirepo`, `unit/test_machine` | Built |
| 5.3 | Ledger envelope, `transact`, snapshot cache, torn tail | `ledger`, `fold` | `unit/test_ledger` | Built |
| 5.3 | Event catalogue names | `fold` | — | Partial: names differ from the spec's catalogue in places |
| 5.4 | Slices and tasks: schema, validation, pointer stamping | `slices`, `tasks`, `ingest` | `unit/test_slices`, `replay/test_slices` | Built |
| 5.5 | Machine-local files (leases, heartbeats, agents) | `session`, `paths.PluginData` | `replay/test_binding`, `unit/test_hook_entry` | Built |
| 6.1 | Small path: intake, setup, prepare, build, diff, ship | `machine`, `intake`, `prepare` | `replay/test_small_path`, `unit/test_machine` (state table) | Built |
| 6.2 | Feature path: spec, challenge, design (once per feature, 23.3), slices, grants, close, ship, release | `machine`, `planning`, `ship` | `unit/test_machine`, `replay/test_slices`, `replay/test_multirepo` | Built |
| 6.2 | `Released` waits for a consumer fetch finished after the answer | `machine.release_fetched`, `prepare._release_wait` | `replay/test_multirepo` | Built (2026-12-09) |
| 6.2 | The pin question alone stays after an automatic release confirmation | — | — | Gap |
| 6.3 | Parks: each reason's card (rows below) | `parks`, `machine._on_park`, `recover.park_option` | `replay/test_parks`, `unit/test_machine` | Built, one gap below |
| 7.1 | The shim: POSIX sh, fail-closed exit path | `hooks/shim.sh`, `hook/__init__` | `unit/test_hook_entry` | Built |
| 7.2 | Handlers per event | `hook/handlers` | `replay/test_binding`, `replay/test_rotation`, `replay/test_continue` | Built |
| 7.3 | Fail closed | `hook/decision.failure` | `unit/test_hook_entry`, `replay/test_cli` | Built |
| 7.4 | Provenance: only cards approve; platform-wrapped prompts raise nothing | `verbs`, `cards` | `replay/test_verbs` (NonOperatorPrompts) | Built |
| 7.5 | Typed verbs (rows below) | `verbs`, `intake` | `replay/test_verbs`, `unit/test_machine` | Built |
| 7.6 | Main-thread allowlist in a bound session | `mainguard` | `replay/test_recover_and_guard`, `unit/test_scaffold` | Built |
| 7.7 | Permission prompts; `permission_mode` park for an unprobed mode | `mainguard._uncleared_mode` | `replay/test_small_path` (PermissionModeParkTest) | Built (2026-12-09) |
| 8.1 | Order tokens | `tokens` | `replay/test_orders` | Built |
| 8.2 | Authorisation, release, orphan recovery | `orders.request`, `recover` | `replay/test_recover_and_guard`, `replay/test_parks` | Built |
| 8.3 | Order compilation | `compiler`, `orders`, `planning`, `judge` | `unit/test_compiler`, `replay/test_roles` | Built |
| 8.4 | Stop pipeline | `stop` | `replay/test_stop`, `unit/test_transcript` | Built |
| 8.5 | Role files and fences; turn caps | `agents/*.md`, `fences` | `replay/test_fences`, `replay/test_roles` | Built |
| 9.1 | Card kinds and labels (rows below) | `cards`, `render` | `replay/test_cards`, `unit/test_render` (golden) | Built |
| 9.2 | Issue, show, capture inside `transact` | `cards.show`, `cards.capture` | `replay/test_cards` | Built |
| 9.3 | Epochs; approved artifacts re-hashed at release | `machine.bump_card`, `orders.release_parks` | `replay/test_parks` (artifact_edited), `replay/test_cards` | Built |
| 9.4 | What cannot approve: free text, a voided card, a non-operator prompt | `machine.answer_card` | `replay/test_cards` (ProofTest), `replay/test_verbs` | Built |
| 10 | Pushback: items, admission, forcing, challenge card, rulings, undo, defer | `pushback`, `decisions`, `machine` | `unit/test_pushback`, `replay/test_planning`, `unit/test_machine` | Built |
| 11 | Reconciliation, stop and re-evaluation alike | `reconcile`, `stop.verdicts_for` | `unit/test_reconcile`, `replay/test_stop`, `replay/test_parks` | Built (re-evaluation now enforces ownership, 2026-12-09) |
| 12 | Checks: proposal, approval by hash, slots, run, logs | `checks` | `unit/test_checks`, `replay/test_small_path` | Built |
| 12 | Environment capture for hooks without the toolchain | — | — | Cut by probe 0.11 (hooks inherit the toolchain; P1-23(a) struck) |
| 12 | Assertion-presence tripwire | `judge.weak_tests` | `replay/test_judge` | Built |
| 13.1 | Graph facts | `graph` | `unit/test_graph` | Built |
| 13.2 | Readers | `readers/` | `unit/test_readers` | Built |
| 13.3 | `fresh(scope)` and the stamp re-check at release | `fresh` | `replay/test_fresh`, `replay/test_fresh_graph` | Built |
| 13.4 | Knowledge cards (`reuse` replaced by the ownership map, 23.1); re-derivation on request | `knowledge`, `machine.request_knowledge_refresh` | `replay/test_knowledge`, `unit/test_machine`, `replay/test_verbs` | Built |
| 13.5 | Fetching: command, when, wait points | `fetch`, `prepare` | `unit/test_fetch`, `replay/test_multirepo`, `replay/test_small_path` | Built |
| 14 | Exported surface per ecosystem | `surface` | `unit/test_surface` | Built |
| 14 | Prediction, arming, discharge (checker, search, consumer build) | `compat`, `checks.discharge_checks` | `replay/test_obligations` | Built |
| 15 | Usage, prices, month roll-up, 80% and 100% gates | `meter`, `transcript` | `unit/test_meter`, `replay/test_parks` (Budget) | Built |
| 15 | Projection on the plan card incl. the conductor's share | `meter.projected`, `conductor.share` | `unit/test_conductor` | Built |
| 15 | Strong-tier runs count-capped per stage (2 challenge rounds at spec, 2 at design, 2 closing deltas per slice) | `machine` (closing only: `MAX_CLOSE_ROUNDS`) | `unit/test_machine` | Partial: no cap on challenge rounds |
| 15 | Economy routing at 80% | `machine.routed_model`, `mainguard` | `replay/test_parks`, `replay/test_verbs` | Built |
| 15 | Context sensor and its fallback; rotation; drift | `conductor` | `unit/test_conductor`, `replay/test_rotation` | Built |
| 15 | `context_hard` as a park with `Re-check` | `conductor.rotation` + `mainguard` deny spawns instead | `replay/test_rotation` | Gap: implemented as a spawn refusal, not a park (see list) |
| 16.1 | Dialogue driver: skill size, binding, choosing card, takeover | `skills/`, `session` | `unit/test_scaffold`, `replay/test_binding` | Built |
| 16.2 | Grant driver: slice.js, restart not resume, one-shot covers every slice | `workflows/slice.js`, `machine.grant_args` | `unit/test_slice_js`, `unit/test_machine` | Built |
| 17.1 | Never on the default branch; `Move the work to a worktree` | `orders.branch_problem`, `reconcile`, `recover._move` | `replay/test_orders`, `replay/test_in_place` | Built |
| 17.2 | In-place mode incl. the status line while a builder edits | `inplace`, `provision`, `hook/handlers` | `replay/test_in_place` | Built |
| 17.3 | `janus prepare`: base at a wait point, recipe, first check, hooksPath | `prepare`, `provision` | `replay/test_provision`, `replay/test_small_path` | Built |
| 17.4 | Ship prep, commit for me, commit detection | `ship` | `replay/test_ship`, `unit/test_ship` | Built |
| 17.4 | Compatibility notes in the drafted commit message | `ship` shows them on the card only | — | Partial |
| 17.5 | Lifecycle: abandon, clean, archive | `ship` | `replay/test_ship` | Built |
| 18 | Doctor (rows below) | `doctor` | `replay/test_doctor`, `unit/test_hook_entry`, `unit/test_meter` | Built |
| 19 | Platform forks | `hostos`, `decisions.md` | WSL2 only | Partial: macOS, Linux, Windows are Phase 7 |
| 20 | Test layers: unit, replay, calibration, live | `tests/` | — | Partial: no live run since the 2026-12-09 cleanup |

## 6.3 park reasons

| Reason | Raised in | Options handled in | Tests | Status |
|---|---|---|---|---|
| `check_failed` | `stop`, `ship` | `machine._on_park` | `replay/test_parks`, `replay/test_ship` | Built |
| `check_hung` | `stop` | `machine._on_park` | `replay/test_parks` | Built |
| `env_blocked` | `provision`, `prepare` | `machine._on_park` | `replay/test_provision`, `replay/test_parks` | Built |
| `test_defect` | builder status | `recover.park_option` | `replay/test_parks` | Built |
| `needs_decision` | builder status | `machine._decision_order` | `replay/test_parks` | Built |
| `needs_context` | builder status | `machine._on_park` (Add pointers) | `replay/test_parks` | Built |
| `judge_reject` | `machine.judge_done` | `machine._on_park` (Accept as is) | `replay/test_judge` | Built |
| `turn_cap` | `stop` | `machine._on_park` (Split the task) | `replay/test_recover_and_guard` | Built |
| `obligation_armed` | `stop.obligation_check` | `machine._on_park` (Acknowledge with a migration note, Rework) | `replay/test_obligations` | Built |
| `irreversible` | `reconcile` (push) | `recover.park_option` | `replay/test_parks` | Built |
| `fresh_unverified`, `repo_missing` | `orders.release_parks` | Re-check | `replay/test_fresh`, `replay/test_parks` | Built |
| `artifact_edited` | `orders.release_parks` | `machine._on_park`, `recover` | `replay/test_parks` | Built |
| `scope_changed` | `machine.scope_change` | goes to `spec` | `replay/test_verbs`, `unit/test_live_fixes` | Built |
| `budget_80` | `orders.release_parks` | Continue, Switch strong roles to economy | `replay/test_parks` | Built |
| `budget_100` | `orders.release_parks` | Re-check | `replay/test_parks` | Built |
| `context_hard` | — | — | — | Gap |
| `permission_mode` | `mainguard` | Re-check | `replay/test_small_path` | Built |
| `conductor_drift` | `hook/handlers._drift_once` (enforce) | Re-check | `replay/test_parks`, `replay/test_doctor` | Built |
| `resize` | `machine._task_done` | Raise the cap, Re-size to a feature | `replay/test_small_path`, `unit/test_machine` | Built |
| `operator_stop`, `denials` | `machine.stop_grant`, `mainguard.count_denial` | Resume | `replay/test_verbs`, `replay/test_recover_and_guard` | Built |
| `worktree_missing` | `orders.release_parks`, `reconcile` | Re-create at the last snapshot | `replay/test_parks` | Built |
| `fetch_stale` | `prepare` | Try again, Use the base fetched | `replay/test_small_path`, `replay/test_multirepo` | Built |
| `default_branch` | `orders`, `reconcile` | Re-check, Move the work to a worktree | `replay/test_orders`, `replay/test_in_place` | Built |
| `head_moved` | `reconcile` | Adopt, Roll back | `replay/test_parks` | Built |
| `outside_ownership`, `test_edited` | `reconcile` | Retry, Accept the paths | `unit/test_reconcile`, `replay/test_parks` | Built |
| `foreign_change` | `reconcile` | Re-check, Adopt it | `replay/test_multirepo`, `replay/test_parks` | Built |
| `in_place_moved` | `reconcile` | Adopt the new HEAD, Re-check | `replay/test_in_place` | Built |
| `in_place_foreign` | `orders.release_parks` | They are mine, Roll back those paths | `replay/test_in_place` | Built |
| `commit_failed` | `ship` | Try again, I'll commit | `replay/test_ship` | Built |
| `changed_since_evaluation` | `ship` | Re-run checks, They are mine, Restore | `replay/test_in_place`, `replay/test_ship` | Built |

## 7.5 verbs

| Verb | Code | Tests | Status |
|---|---|---|---|
| `status`, `why <id>` | `verbs` | `replay/test_verbs` | Built |
| `stop` | `machine.stop_grant` | `replay/test_verbs` | Built |
| `go` | `machine.go` | `replay/test_verbs`, `unit/test_machine` | Built |
| `scope: <text>` | `machine.scope_change` | `replay/test_verbs` | Built |
| `undo <id>`, `defer <id>` | `machine.undo_decision`, `defer_decision` | `unit/test_machine`, `replay/test_verbs` (UndoAndDefer) | Built |
| `refresh knowledge` | `machine.request_knowledge_refresh` | `replay/test_verbs`, `unit/test_machine` | Built |
| `set` repo path, remote, base, branch pattern, role | `workspace.stage_set` | `replay/test_workspace` | Built |
| `set check:` | `checks.stage_set` | `replay/test_small_path` | Built |
| `set recipe:` | `checks.stage_recipe` | `replay/test_small_path` | Built |
| `set note:` | `intake.apply_set` | `replay/test_obligations` | Built |
| `set message:` | `ship.set_message` | `replay/test_ship` | Built |
| `set discovery:` | `discovery.add_static` | `unit/test_discovery`, `replay/test_small_path` | Built |
| `approve <gate>` | refused | `replay/test_verbs` | Cut (operator, 2026-12-08: only a card approves) |
| `/janus leave` | `verbs.leave_request` | `replay/test_cards` | Built |

## 9.1 cards

| Card | Built in `cards` | Tests | Status |
|---|---|---|---|
| `register` | `_register_card` | `replay/test_workspace`, `replay/test_small_path` | Built |
| `intake` (with `Where`) | `_intake_card` | `replay/test_small_path`, `replay/test_slices` | Built |
| `setup` | `_setup_card` | `replay/test_small_path` | Built |
| `diff` (with Checkout) | `_diff_card` | `replay/test_ship`, `unit/test_render` | Built |
| `park` | `_park_card` | `replay/test_parks` | Built |
| `spec`, `challenge` | `_spec_card`, `_challenge_card` | `replay/test_planning` | Built |
| `plan` (Where 1-3, fourth named, intake default) | `_plan_card` | `replay/test_slices`, `unit/test_render` | Built |
| `slice` | `_slice_card` | `replay/test_slices`, `replay/test_obligations` | Built |
| `ship`, `release` | `_ship_card`, `_release_card` | `replay/test_ship`, `replay/test_multirepo` | Built |
| `confirm` (verbs, takeover, choosing) | `_confirm_card` | `replay/test_verbs`, `replay/test_binding` | Built |

## 18 doctor

| Check | Function | Tests | Status |
|---|---|---|---|
| Python | `check_python` | `unit/test_hook_entry` | Built |
| Plugin | `check_plugin` | `unit/test_hook_entry` | Built |
| State schema (code older than state) | `check_state_schema` | `replay/test_doctor` | Built |
| Heartbeats | `check_heartbeats` | `unit/test_hook_entry` | Built |
| Locking, WSL2 drives | `check_locking`, `check_wsl_drive` | `unit/test_hook_entry` | Built |
| Git, Fetch | `check_git`, `check_fetch` | `replay/test_doctor` | Built |
| Conductor | `check_conductor` | `replay/test_doctor` | Built |
| Commit hooks | `check_commit_hooks` | `replay/test_doctor` | Built |
| Permission mode | `check_permission_mode` | `replay/test_doctor` | Built |
| Answer timeout | `check_answer_timeout` | `replay/test_cards` | Built |
| Footprint | `check_footprint` | `replay/test_doctor` | Built |
| Fixtures | `check_fixtures` | `replay/test_doctor` | Built |
| Transcript schema, Prices | `check_transcript_schema`, `check_prices` | `unit/test_meter` | Built |
| Profiles | `check_profiles` | `unit/test_profiles` | Built |
| Hook errors | `check_errors` | `replay/test_doctor` (HookErrorsTest) | Built |
| Provenance self-test | — | — | Cut (operator, 2026-12-08, with typed approval) |
| Managed policy | — | — | Gap (Phase 7) |

## 23 gates

Built in the stages of tasks.md, Phase G (G0 to G5, 2026-12-09). G6, the fresh-user runs, is the operator's.

| § | Requirement | Code | Tests | Status |
|---|---|---|---|---|
| 23.1 | Map rows and their rules; who owns a file is the longest path prefix | `owners.validate`, `owners.Tree` | `unit/test_owners` | Built (G1) |
| 23.1 | Janus's own map is `modules.md`, and the code is held to it | `docs/v2/modules.md` | `unit/test_hygiene` (Ownership) | Built (G1) |
| 23.1 | `owners.json` per repo in the state home; a row with a changed cited blob is stale | `knowledge.map_rows`, `owners.mark_stale` | `unit/test_map` | Built (G2) |
| 23.1 | The cartographer writes the map in place of `reuse.md`; rows merge; janus stamps and checks surface entries | `planning.cartographer_spec`, `drafts.validate_knowledge`, `owners.stamped`, `owners.merge` | `replay/test_roles` (OwnershipMap) | Built (G2) |
| 23.1 | The cartographer runs again when a request's anchors are mostly unmapped | `intake._unmapped`, `knowledge.map_misses` | `unit/test_map` | Built (G2); the trigger itself has no replay scenario |
| 23.2 | Definitions: Python by `ast`; Java, Kotlin, TypeScript, JavaScript, Go by pattern | `definitions` | `unit/test_owners`, `unit/test_map` (PatternDefinitions) | Built (G1, G2) |
| 23.2 | Import edges per language; `unparsed`, never a wrong edge | `imports` | `unit/test_imports` (corpus and property) | Built (G2) |
| 23.2 | `git grep -w` for importers and same-package JVM mentions; the files near a feature | `graph.neighbourhood` | `unit/test_map` (Neighbourhood) | Built (G2) |
| 23.2 | The planner's slice of the map: two hops, 20 rows | `owners.near`, `planning.map_block` | `unit/test_map`, `replay/test_gates` | Built (G2, G3) |
| 23.3 | `delta.json`: new, changed, mapped; one concept one owner; a new owner needs a reason | `owners.validate_delta`, `drafts._ownership` | `unit/test_map` (Delta), `replay/test_gates`, `replay/test_planning` | Built (G3) |
| 23.3 | A task has one `owner` and its `uses`; its paths fall inside the owner; tests are exempt; `owns` is derived | `owners.task_problems`, `owners.derived_owns`, `tasks.stamp_file` | `unit/test_map` (TaskOwners), `replay/test_gates`, `replay/test_slices` | Built (G3) |
| 23.3 | Every slice has tasks; the design is written once | `drafts._coverage` | `unit/test_live_fixes` | Built (G3) |
| 23.3 | Size: 8 paths a task, 12 delta rows, `uses` within a fifth of the code budget (refused at ingest) | `owners`, `ingest._ownership_context`, `compiler.uses_budget` | `unit/test_map`, `unit/test_compiler` | Built (G3); the ingest refusal for `uses` has no replay scenario |
| 23.3 | Orders carry the `uses` surfaces as signatures | `orders._uses`, `owners.surface_lines`, `compiler` | `unit/test_compiler` (golden `builder_uses`), `replay/test_gates` | Built (G3) |
| 23.3 | Plan card: the delta digest, at most 8 lines | `owners.digest`, `cards._plan_detail` | `unit/test_map`, `replay/test_gates`, `replay/test_multirepo` | Built (G3) |
| 23.3 | The design's challenge is about ownership, with the map | `planning.reviewer_spec` | `replay/test_gates` | Built (G3) |
| 23.3 | Cut: the per-slice design loop; a slice card opens the next slice's build under the plan card's grant kind | `machine._open_next_slice` | `unit/test_machine` (Grants, ShipOrder, PropertyTest), `replay/test_slices`, `replay/test_multirepo` | Built (G3) |
| 23.3 | Cut: sizes M and L; the one-shot grant is capped at 15 tasks | `machine.task_count`, `machine._approval_card` | `unit/test_machine` (FeaturePath) | Built (G3) |
| 23.3 | `Replan` on `outside_ownership` and a second `judge_reject` | `parks`, `machine._on_park` | `unit/test_machine` (Replan), `replay/test_gates` | Built (G3) |
| 23.3 | `Where` on the plan card for every repo entering build | `cards._plan_detail`, `machine._on_plan` | `replay/test_slices` (WherePlan: one repo) | Partial: a second repo's `Where` answer has no replay scenario |
| 23.4 | Ownership conformance in the stop pipeline and in re-evaluation: block once, then park `outside_ownership`; `Accept the paths` takes them in | `stop.conformance`, `stop.added_definitions`, `owners.conformance`, `recover._accepted_paths` | `unit/test_gate3a`, `replay/test_gates` (Gate3a) | Built (G4) |
| 23.4, 23.2 | `ctags` reads the changed files that are not Python, when installed | `checks.ctags`, `definitions.from_ctags` | `unit/test_gate3a` (Ctags), `replay/test_gates` (a fake `ctags` on `PATH`) | Built (G4); never run against the real universal-ctags (not installed here) |
| 23.4 | A source file nothing reads is not checked and the card says so | `hygiene.summary` (`unread`) | `replay/test_gates` | Built (G4) |
| 23.4 | Diff ratchets: `ratchet` on a check, proposed for the repo's own tools, baseline at prepare, new findings block then park, the baseline lowers | `checks.findings`, `checks.take_baselines`, `checks.ratchet_new`, `checks.run_all` | `unit/test_gate3a` (Findings), `replay/test_gates` (Ratchet) | Built (G4) |
| 23.4 | The built-in scan is the labelled fallback | `hygiene.LABEL`, `stop.hygiene_scan` | `replay/test_stop` (HygieneTest) | Built (G4) |
| 23.4 | The judge: the task's map rows, two questions, `uses` evidence | `judge.pack`, `judge.checkable`, `orders._judge_spec` | `unit/test_gate3a` (JudgeUses) | Built (G4); no live judge has been asked the second question |
| 23.5 | A requirement has at least one example (`Observe:` or `By eye:`); `## Out of scope` is required and ends the requirements | `drafts.examples`, `drafts.validate_spec` | `unit/test_gate1`, `replay/test_roles` (DraftUnits) | Built (G5) |
| 23.5 | `acceptance.json`: one entry per `Observe:` example, a check or `prose`; approved with the plan card and shown on it | `drafts._acceptance`, `checks.acceptance_problem`, `cards._acceptance_lines` | `unit/test_gate1`, `replay/test_gates` (Gate1And3b) | Built (G5) |
| 23.5 | The runner: `expect` (exit code, text), `start` for a running instance, `ready_s` | `checks.run_acceptance`, `hostos.start` | `unit/test_gate1` (Runner) | Built (G5); no browser-driven check has been run |
| 23.5 | The guard: a check that passes on the pristine tree sends the design back; the rewritten ones are guarded | `closing.guard`, `machine.acceptance_vacuous`, `provision._prepared` | `replay/test_gates` (Gate1And3b) | Built (G5); a check changed after work is built is not guarded (stated in 23.5) |
| 23.4 | Checks fit the hook: a check's box is cut to the time left; one cut short resumes at the agent's next stop (not the retry block), or at the next `janus recover` | `checks.run_all`, `stop.checks_on`, `stop._deferred`, `recover` | `unit/test_checks`, `unit/test_gate3a` (StopDeferral) | Built (validation). `janus prepare` runs its slow steps (setup, first check, each baseline, each acceptance check) timed: one that does not fit, or any after 90 s, ends the call with a progress line and an estimate from the last run, and the next call goes on (`provision.Steps`; `replay/test_provision` ProgressTest) |
| 23.6 | `janus close` at the end of every slice: discharge; a repo's last slice: acceptance and whole-diff ratchets | `closing.close_request`, `machine.closing_due`, `machine.closed` | `unit/test_machine` (Grants, PropertyTest), `replay/test_gates`, `replay/test_obligations`, `replay/test_slices` | Built (G5); the whole-diff ratchet at close has no replay scenario. Time: each step checks the hook's time left; a close that does not fit records what ran and resumes on the next `janus close` (`replay/test_gates`) |
| 23.6 | Traceability: `met`, `by eye`, `failed`, `untested`; `trace.json`; the last card's summary | `closing.trace`, `closing.summary`, `cards._slice_detail` | `replay/test_gates` (Gate1And3b), `replay/test_slices` | Built (G5) |
| 23.6 | Findings go to the planner as a delta, at most twice for a slice | `machine.closed`, `machine._close_verdict` | `unit/test_machine` (Grants) | Built (G5) |
| 23.6 | The reviewer's one pass: unrequested only | `planning.reviewer_spec`, `drafts.validate_unrequested` | `unit/test_unrequested`, `unit/test_machine`, `replay/test_slices` (Resize) | Built (G5) |
| 23.6 | Cut: per-slice converge; no reviewer token in the grant's workflow | `reading.grant_args`, `workflows/slice.js` | `unit/test_slice_js`, `unit/test_machine` | Built (G5) |
| 23.1 | The delta lands in the map when a repo's commit is recorded | `closing.land_delta`, `closing.on_appended` | `replay/test_gates` (Gate1And3b) | Built (G5) |

## Open: build or cut (for the operator)

| # | Spec | Item | Recommendation |
|---|---|---|---|
| 1 | 6.2 | Ask the pin question after an automatic release confirmation | Build: one card when the fetch confirms the release |
| 2 | 6.3, 15 | `context_hard` as a park with `Re-check` (code refuses spawns and marks `rotation_required` instead) | Cut: change the spec to what the code does; the refusal already stops the work and says why |
| 3 | 15 | Cap strong-tier challenge rounds at 2 per stage | Build: a counter like the close rounds |
| 4 | 17.4 | Compatibility notes in the drafted commit message | Build: one line per acknowledged obligation |
| 5 | 18 | Managed policy check | Defer to Phase 7, as planned |
| 6 | 4 | Module line budgets of spec 4 (machine 550) | Cut the budgets from the spec; keep the enforced caps |
| 7 | 5.3 | Event names that differ from the spec's catalogue | Update the spec's catalogue to the code's names |
| 8 | 19, 20 | macOS/Linux/Windows; a live run since the cleanup | Phase 7; a live smoke run now |
