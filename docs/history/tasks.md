> Historical. Describes the build, not the current behavior.

# Janus v2 — task decomposition

Status: revision 3, 2026-12-06. The operator's answers are folded in: new tasks P1-08b (fetcher), P2-12 (in-place mode), P2-13 (conductor), P5-10 (plan-card `Where`); changed P1-09, P1-10, P1-17, P1-20, P1-21, P2-09, P4-06, P6-05; then revised for the review of revision 3; the Python 3.9 run is gone. Nothing started.

**Progress, 2026-12-07: Phase 0 closed.** P0-01 to P0-05 done. P0-06: terminal (agent) and desktop (operator; step 12 by the agent); the IDE run and a manual-mode desktop 0.9 run were not done, by the operator's decision. 0.1 done by the agent. P0-07: not available yet (does not block Phase 1). P0-09 closed: every fork has a side (spec 19), with the IDE assumed from the other surfaces and the risk in spec 21; the operator decided 0.17 (two drivers) and 0.8 (grants restart, platform resumes denied). All five P1-23 conditional tasks are struck, so P1-23 is empty.

**Progress, 2026-12-07: Phase 1 started on the operator's word.** P1-01 (`2b7a143`), P1-02 (`03cc19b`), P1-03 (`332a44f`), P1-04 (`8721ec4`), P1-05 (`b4b344c`), P1-06 (`a479f52`), P1-07 (`eccaab7`), P1-08 (`419bdfa`), P1-08b (`ca1156b`), P1-09 (`5495932`), P1-10 (`778addc`), P1-11 (`f4e5560`), **P1-T1 live tracer one PASSED** (`65b5179`, run by the agent on terminal; notes in `tests/live/results/p1-t1.md`: plugin `bin/` is on the agent's PATH; leases collided across janus roots, fixed) done; P1-12 (`f8e7f33`), P1-13 (`7f09ebc`), **P1-T2 live card round-trip PASSED** (`2e15b5d`, terminal, driven by the agent; the platform returns the tool input with `answers` and `annotations` added, which broke capture until fixed) done; P1-14 (`f646e33`), P1-15 (`b65f84a`), P1-16 (`8207e17`), P1-17 (`e9dfa75`), P1-18 (`7822493`; live smoke re-run PASS through it), P1-19 (`a05fb06`; live smoke PASS with the allowlist on), P1-20 (`8a02304`; live smoke PASS) done; P1-21 (`ae80f2f`, 2026-12-08, two fresh review rounds, live smoke PASS) done; 340 tests green on WSL2 under 3.14 and 3.11. P1-21 choices: the message is drafted just before the diff card is shown and bound to it by hash; `set message:` only at `diff_review`; detection on a prompt runs no checks (the next `janus commit` does, on the committed tree); a commit counts only if it is not contained in the base ref and touches the change's paths; abandon records the answer and `janus clean` does the work; the "no unacknowledged main-checkout change" guard is a second `Checkout` question on the diff card; new events `commit_detected`, `cleaned`, `clean_failed`, `artifact_changed`, `checkout_acknowledged`. P1-22 (`181b05f`, one fresh review round, 377 tests on 3.14 and 3.11, smoke PASS) done: skill 2.6k chars carrying the `janus next` loop; eval card; doctor git, permission mode, footprint (baseline recorded at registration), fixtures, fetch, commit hooks; one strict command-line parser for every `janus` line; 2.1.339 fixtures with recorded drift. **P1-24 PASSED, PHASE 1 CLOSED (2026-12-08):** live run on a locally isolated clone of a small public library: three touches on a set-up repo, main-checkout inventory unchanged apart from the feature refs spec 3 allows, commit tree equals the evaluated tree, nothing pushed, abandon and clean back to baseline, doctor all ok; the first run found two defects, fixed in `ab2024e` (results: `tests/live/results/p1-24.md`). Owed small: the setup card renders `{slot}` literally. Progress log for this continuation: [progress.md](progress.md). P1-20 choices inside the spec's latitude: `janus prepare` with no feature is the registration step that runs `ls-remote` for default branches the local refs lack (no new verb); a staged `set` value is never acted on by itself, and the card that consumes it, re-issued at a new epoch with the value shown, is the confirmation 7.5 asks for (no prompt is operator-origin on terminal or desktop, 7.4); with one registered repo the intake text needs no repo name; `Feature` on the intake card re-issues it with a note until Phase 2; the `resize` card offers `Raise the cap for this change` (the over-cap diff is kept as evaluated) and gains `Re-size to a feature` in Phase 2; a `Request changes` click waits for the operator's next prompt as the change text, typed text is used at once; `Where` is not asked until in-place mode (P2-12). Not yet: the diff card's commit-message line (P1-21), the "no unacknowledged main-checkout change" guard on `Approve`. The card hash is recorded at `card_shown`, not `card_issued` (content is built when shown); the `fetch_stale` options are in. Carried to P1-20: `workspace.resolve_defaults()` (the `ls-remote` step) must run inside a request verb, not at bind. Choices made inside the spec's latitude: `JANUS_HOME` relocates the janus root (workspaces sit under it); lock files live in `local/locks/` so a git-tracked state home never tracks them; the snapshot cache is per feature (`local/snapshots/<slug>.json`); one `PreToolUse` entry at the 360 s Bash timeout serves every tool (splitting needs an unprobed negative matcher), with per-tool handler deadlines; a second consecutive `Stop` after a crashing handler is let through so it cannot loop the session; the CLI finds plugin data under `~/.claude/plugins/data/janus-*` because the Bash tool has no `CLAUDE_PLUGIN_DATA` (probe 0.11).

**Progress, 2026-12-08: Phase 2 code tasks done** (P2-01..P2-09, P2-12, P2-13; commits `1e3c3ff`..`f1c04ba` plus the live-run fix): 466 tests green on 3.14 and 3.11; P2-12 live run PASS (`tests/live/results/p2-12.md`). Calibration (P2-10, P2-11, and the adversarial review of the seeded sets) runs in its own thread.

**Phase 2 CLOSED 2026-12-08** (calibration `f6b3ec5`, `5c997b7`; 472 tests on 3.14 and 3.11; smoke PASS). **Next session starts here:** Phase 3 (P3-01); question the operator before locking the Phase 3 plan. See [progress.md](progress.md).
Read [spec.md](spec.md) first; section numbers refer to it unless they say "plan".

**Conventions**

- A task is one sitting: one deliverable, one proof. "Lines" is new code excluding tests, and is rough.
- **Proof** is what must be green for the task to count. "replay" is the no-model scenario layer of spec 20, driven through `hooks/shim.sh`; "live" is a recorded run through a real session.
- **Who**: `A` an agent session alone; `O` the operator's hands (a GUI surface, a managed machine, another platform's machine, a decision); `A+O` the agent prepares, the operator runs or consents. Any task that starts a nested `claude -p` run is `A+O`: it spends tokens and one such run was refused during planning.
- Tasks are listed in build order. `Deps` lists only dependencies that are not the task before.
- Size tests count characters (the standard library has no tokeniser); budgets are in spec 8.3, 8.5, 16.1.

**Critical path.** P0 → P1 → P2 → P3 → P5. Phases 4 and 6 hang off P2. A single-repo feature can reach `done` at the end of P5 without either.

**Totals.** About 13.3k lines: P1 3.8k, P2 2.9k, P3 1.5k, P4 2.8k, P5 1.8k, P6 1.5k, plus the probe kit, and about 300 more for the Windows side of the seam in Phase 7.

**Operator sittings.** Operator work is batched into four sittings so the operator is not a serial bottleneck:

| Sitting | When | What |
|---|---|---|
| S1 | before anything is built | P0-01 decisions; consent for nested runs |
| S2 | once the probe kit exists | all interactive probes on terminal, desktop, IDE (P0-06); the managed-machine probe (P0-07) |
| S3 | start of Phase 2 | review of every seeded set and hand-written expectation, authored up front (P2-10, P3-08, P4-02) |
| S4 | end of each phase | the live run for that phase |

Not possible on the development machine at all: the macOS, raw Linux and Windows runs (Phase 7, P7-01 to P7-03), probe 0.13, the gateway half of 0.12, CI, and retiring v1 on `main` (needs a push).

---

## Phase 0 — Decisions, probe kit, probes

| id | Task | Deps | Proof | Who |
|---|---|---|---|---|
| P0-01 | Operator gives standing consent for nested probe runs. Everything else is decided (plan section 9, spec section 2). | — | Recorded in spec 21 | O |
| P0-02 | Remove the v1 tree (D10). Scaffold: `plugin.json` at `2.0.0-dev`, `bin/janus`, `lib/janus/`, `tests/run.sh` with `PYTHON=` and a 3.11 floor check, empty `hooks/hooks.json`. | P0-01 | `tests/run.sh` exits 0; `janus --version` prints | A |
| P0-03 | Probe kit under `tests/probes/kit/`: a dump-hook plugin recording every payload and the transcript tail at hook time; a `/probe` stub skill; one lean agent; a two-step workflow; a headless runner; a sanitiser. | P0-02 | Kit run on a trivial prompt yields a sanitised payload set | A+O |
| P0-04 | Capture the baseline fixture set with the kit into `tests/fixtures/payloads/<claude --version>/`: main-thread tools, a plugin agent's start, tool calls and stop, a workflow agent's same events, parallel tool calls, a `/probe` prompt. Add the planning payloads from the `janus-v2` worktree's `scratch/v2-recon/` as a second, labelled set while they exist. | P0-03 | A checklist of required event kinds is all present; loader test green | A+O |
| P0-05 | Headless probes 0.5, 0.7 (three answers: block continues a plain agent, a workflow agent, and the longest hook run), 0.8, 0.14, 0.15, 0.16, 0.17, 0.18. Each result into `tests/probes/report.md` with its fixture. | P0-04 | Every listed question has an answer and a fixture | A+O |
| P0-06 | Operator probe sheet and its run: 0.1, 0.2, 0.3, 0.4, 0.9, 0.11 on terminal, desktop and IDE, in one sitting. Named outputs: the three `AskUserQuestion` answer payloads (click, free text, timeout). 0.1 is the operator's alone. | P0-03 | Report rows filled per surface; the three payloads are fixtures | A prepares, O runs |
| P0-07 | Probe 0.13 on a managed machine, and the gateway half of 0.12. | P0-03 | Report rows filled, or "not available yet" recorded with a date | O |
| P0-09 | Decision record per fork (`tests/probes/decisions.md`). For each row of spec 19: which side applies, the spec lines that become dead, and which conditional task below is activated or struck. Update spec 19 in place. | P0-05, P0-06 | Every P1-blocking row resolved; every conditional task marked live or dead | A+O |

**Exit:** fixtures exist for the installed version; every P1-blocking fork decided. P0-07 does not block Phase 1 but its result is due before Phase 2.

Later probes: 0.10 and the local half of 0.12 run at the start of Phase 2 (P2-01). 0.3's result is consumed in Phase 3 but is gathered in P0-06.

---

## Phase 1 — Walking skeleton (about 3,800 lines)

One small change, one repo, end to end. The order is thin-slice-first: two live tracers run before most of the machinery exists, so platform assumptions meet a real session early.

| id | Task | Deps | Proof | Lines | Who |
|---|---|---|---|---|---|
| P1-01 | `paths.py`, `hostos.py` (POSIX side), `store.py`: resolver with git-style path comparison, the platform seam (lock, atomic replace, null device, spawn / detach / terminate), atomic JSON, JSONL append, schema refusal, migration runner, state-home `.gitignore` (spec 4, D27). | P0-02 | Unit: older code refuses newer data; a no-op migration runs under the lock; a grep test finds no `fcntl`, `signal`, process-group call or device path outside `hostos.py`; on WSL2 a state home under `/mnt/c` is refused | 450 | A |
| P1-02 | `ledger.py`: envelope, `transact(guard)`, fold, snapshot cache, torn tail handled by appenders only (5.3). | — | Unit, multi-process: 8 writers racing to release the same order, exactly one succeeds; 4,000 appends lose none; a reader during an append never quarantines | 300 | A |
| P1-03 | Shim and hook entry: `shim.sh` pass-through rules, dispatch, decision output, per-session heartbeats, top-level deny on exception, `hooks.json` with timeouts and `onFailure` (7.1–7.3). Doctor checks for Python, plugin, heartbeats, locking. | P1-01 | Contract: every baseline fixture yields a well-formed decision; a raising handler denies; shim exit-path median reported, fails above 30 ms | 300 | A |
| P1-04 | Replay harness: temp workspace of real repos, payload builder, fake actor with good and bad behaviours, full footprint inventory. Conformance test of builder output against fixtures (spec 20). | P0-04, P1-03 | A do-nothing scenario leaves the inventory equal; a scenario that writes into a main checkout fails it; a deliberately drifted payload fails conformance | 400 (test code) | A |
| P1-05 | `machine.py` for the small path: table 6.1 as data, park record, the `park` card with `Resume` and `Abandon` only. | P1-02 | Property: no stage without a legal next action; no gate passes without `card_shown` and `card_answered`; never two released orders | 350 | A |
| P1-06 | Binding in `UserPromptSubmit` on `/janus`; lease `active`/`detached`; unbound rule; `SessionStart` rehydration stub (7.2, 16.1). | P1-03, P1-05 | Replay: first-ever `/janus` binds with nothing bound before; a resumed session id is still bound; an unbound session cannot write the state home | 200 | A |
| P1-07 | CLI skeleton: `status`, `next <feature>`, `card <feature>`, request-verb plumbing, heartbeat refusal with the `doctor` exemption (7.3). | P1-06 | Replay: dead hooks give exit 3; `doctor` still runs | 200 | A |
| P1-08 | `gitx.py`: argv-only git, the child-process rules of spec 4 (no terminal, no prompt, process group), timeouts, typed errors, snapshot with the state-home object directory, worktree add and remove, ref digest keyed on feature branches (D21). | P1-01 | Unit on temp repos: assume-unchanged and skip-worktree files are seen; the repository's object store gains nothing from a snapshot; rollback restores a tree exactly; a child that reads stdin or `/dev/tty` fails instead of hanging | 400 | A |
| P1-08b | `fetch.py`: the fixed fetch command with `--refmap=`, the prompt-free environment, detached fetcher through `gitx.py`, per-repo lock and result file, rate limit, start moments, parallel wait points with the 10 s cap, the `fetch_stale` park and its two options (13.5, spec 4). | P1-08 | Unit against a local bare remote: exactly one ref moves and no other ref, tag, `FETCH_HEAD` or config changes, including with a configured refspec that remaps the default branch to a second remote-tracking ref; a remote needing a password fails within the time box with `GIT_ASKPASS` and `SSH_ASKPASS` set in the parent; two starters run one fetch. Through the shim: the hook that starts a fetch against a remote that stalls 30 s returns in under 200 ms | 250 | A |
| P1-09 | Minimal workspace: repository scan, remote and default-branch detection (`refs/remotes/<r>/HEAD`, then `ls-remote --symref`), `workspace.json` and local file, staging of `set` values for path, remote, base, branch pattern; a pattern that yields the default branch's name is rejected (5.1, 7.5, 17.1). The `register` card itself lands with P1-20. | P1-06, P1-08b | Replay: a scan of a temp directory yields the expected draft; a `set` value overrides a detected one; a moved path marks the repo missing; a repo with no remote needs `set base:` | 250 | A |
| P1-10 | Orders, minimal: token issue, single authorised order, release inside `transact()`, refusal by deny, the never-on-default check for writing orders, compile with task text and the `cd` line (8.1–8.3, 17.1). | P1-07, P1-08 | Replay: wrong token denied; a second agent on the same token denied; no hook, no order file; a work tree switched to the default branch refuses the release and parks `default_branch` | 300 | A |
| P1-11 | Agent fences, part one: no-held-order rule, write scope, `cd` prefix and word list, permission allow (7.7, 8.5). `agents/builder.md`. | P1-10 | Contract and replay: out-of-scope write denied; in-scope allowed without a prompt; a bare `npm test` denied with the prefix in the message; `git push` denied | 250 | A |
| **P1-T1** | **Live tracer one.** A real session: `/janus` binds, the main session spawns the builder with a hard-wired token, the builder gets a fixed order through `janus order`, edits one file in a hand-made worktree, writes `status.json`. No cards, checks or reconcile. Becomes `tests/live/smoke.sh`. | P1-11 | Recorded ledger shows `bound`, `order_released`, `order_completed`; notes on what the platform did that the spec did not expect | — | A+O |
| P1-12 | `render.py` minimal: card digests within the tool's limits, status text, the status line with its verbs. | — | Golden files; limit test (4 questions, 2–4 options, 12-character header) | 200 | A |
| P1-13 | Cards: canonical form, issue, replace-and-record at `PreToolUse`, capture at `PostToolUse` inside `transact()`, epochs, void on change, unanswered handling, the answer-timeout doctor check (9). Kinds: `register`, `intake`, `setup`, `approve`, `park`, `confirm`. | P1-05, P1-12, P0-06 | Replay: an answer with no `card_shown` is discarded; an answer after an artifact edit is discarded; free text never approves; no answer leaves the gate pending and nothing re-asks | 400 | A |
| **P1-T2** | **Live tracer two.** One card round-trip on the operator's primary surface: issued, replaced by the hook, answered, captured. Added to the smoke script. | P1-13 | Recorded `card_issued`, `card_shown`, `card_answered` | — | A+O |
| P1-14 | `checks.py`: definition, proposal table from manifests, `set check:`, hash-bound approval on the `setup` card, argv slots, process group, timeout, caps, evidence with tree hash (12). | P1-13 | Unit: a slot with a shell metacharacter rejected; a hung child killed and reported; a changed check does not run | 300 | A |
| P1-15 | Worktree creation and provisioning recipe, run through `checks.py`; `setup` stage (17, 6.1). | P1-08, P1-14 | Replay: worktree under the state home; footprint holds; failing setup parks `env_blocked` | 150 | A |
| P1-16 | `fresh()` interface with the graph-less body; stamp with fetch age; re-check in the release transaction (13.3). | P1-08b, P1-10 | Replay: a deleted base ref refuses the order with `UNVERIFIED`; a moved base changes the stamp; `fresh()` makes no network call | 100 | A |
| P1-17 | `reconcile.py` as pure functions: snapshot diff verdicts (with the index-seeded snapshot), digests of the feature's refs and `branch.<feature>.*` / `remote.*` config, main-checkout fingerprint, every verdict mapped to a 6.3 park reason (11). | P1-08 | Unit on temp repos, one per violation kind: a remote-tracking ref for the feature branch parks as irreversible before ship and not after; upstream config for it parks; the operator committing on another branch, stashing, creating a branch, an editor's config key, and anyone's fetch do not park; a snapshot of an unchanged 5,000-file tree re-hashes nothing | 300 | A |
| P1-18 | Stop pipeline for the builder: spend stub, status, reconcile, checks in the handler with its own deadline, re-snapshot, advance; resumable from the ledger (8.4). | P1-11, P1-14, P1-17 | Replay: failing check blocks once with at most 600 characters then parks; missing `status.json` blocks once; a handler killed after `check_run` is finished by the next run without re-running the builder | 300 | A |
| P1-19 | Orphans and `recover` card; turn counter; main-thread allowlist; mode refusal; three-denial park (7.6, 8.2, 8.5). | P1-18 | Replay: `recover` refused while the holder is live; `Finish the stop pipeline` keeps the work; stock agent type denied; three denials park | 250 | A |
| P1-20 | Small path end to end: the `register` card, intake staging from `/janus <text>`, feature creation, S-task synthesis, the `prepare` stage and `janus prepare` request verb (17.3, including the `core.hooksPath` check), S caps and `resize` park, `diff_review`, `Request changes` loop (6.1, 16.1). | P1-09, P1-15, P1-16, P1-19 | Replay "one-file fix": three touches on a set-up repo; first use adds exactly the `register` and `setup` cards; footprint holds; a 200-line diff parks `resize` | 300 | A |
| P1-21 | Ship prep, commit for me and abandon, single repo, worktree mode: message drafting from `git log`, `set message:`, `janus ship`, `Approve and commit`, the `janus commit` request verb with its five steps, commit detection, re-run on a differing tree, `commit_failed` and `changed_since_evaluation` parks, abandon, `janus clean` (17.4, 17.5). | P1-20 | Replay: `Approve and commit` yields one commit whose tree is the evaluated tree, no trailer, no push, the repo's `pre-commit` hook ran; a hook that reformats forces a check re-run; a failing hook parks with its excerpt; an edit after evaluation refuses the commit; abandon returns the inventory to baseline | 400 | A |
| P1-22 | Skill file; remaining render (eval card); remaining Phase 1 doctor checks: git, permission mode, footprint, fixtures (16.1, 18). | P1-20 | Size test on the skill; one broken fixture per doctor check | 250 | A |
| P1-23 | **Struck by P0-09 (2026-12-07): none activated**, since 0.11, 0.2, 0.7, 0.9 and 0.15 all took the default side (spec 19). Was: conditional tasks activated by P0-09, each with its own proof: (a) environment capture order, if 0.11 is "no"; (b) verify mode for cards, if 0.2 replacement fails on a surface; (c) detached checks and `janus wait`, if 0.7's hook limit is below the largest check; (d) added-directory mode, if 0.9 is "no"; (e) bind by request verb, if 0.15 is "no". | P0-09 | Per item: its replay scenario | 0–500 | A |
| P1-24 | Live run of the one-file fix on a real repository, economy builder, conductor on the default (Opus 5.5 medium); record touches, tokens, wall-clock, and the conductor's warm and cold turns against spec 15's estimate. Commit it with `Approve and commit` on a branch that is never pushed. Then abandon a second trial feature and check the repository by hand, including that exactly one remote-tracking ref moved. | P1-22, P1-23 | Recorded run meets the exit | — | A+O |

**Exit (plan Phase 1):** a real one-file fix reaches an approved diff in at most three operator touches on a set-up repo, with the main checkout's full inventory unchanged, and the suite green on WSL2.

---

## Phase 2 — Orders, roles, meter, in-place (about 2,900 lines)

| id | Task | Deps | Proof | Lines | Who |
|---|---|---|---|---|---|
| P2-01 | Probes 0.10 and local 0.12; record. | P0-03 | Report rows | — | A+O |
| P2-02 | `tasks.jsonl` and `slices.json` schema and validation; pointer stamping at ingest; `late` pointers (5.4). | P1 | Unit: missing path, glob in `owns`, pointer into a dependency's file marked late | 200 | A |
| P2-03 | Order compiler in full: layout, previous-attempt slot, knowledge slot, inlined code, per-family factor, fail-not-truncate (8.3). | P2-02 | Unit: over-budget fails with a reason; golden orders | 250 | A |
| P2-04 | Draft schemas for planner (spec, design, slices, tasks), judge verdict, cartographer cards; role files; non-builder fences; ingest step (8.3–8.5, D12). | P1-18 | Size test per role file; invalid draft blocks once then `wrong_output`; a reviewer's non-`janus` shell command denied | 300 | A |
| P2-05 | Judge: pack (diff, requirement ids, out-of-scope list with owning tasks), checkable-evidence rule, concern roll-up; test lock at judge approval, feature-wide (plan 4.10, 11). | P2-04 | Replay: a reject without a failing command or a `file:line` inside the diff becomes a concern; a later task editing a locked test is caught | 300 | A |
| P2-06 | Failure typing and park cards for every reason in 6.3 that exists by now; `Retry with a note` staging. | P2-04 | Replay: one scenario per status and per park option | 250 | A |
| P2-07 | Hand-edit card; missing-repo and missing-worktree parks; approved-artifact hash check at release with `artifact_edited` (8.2, 9.3, 11). | P2-06 | Replay: an edit between orders raises adopt-or-exclude; an edited approved artifact parks | 200 | A |
| P2-08 | Meter: usage ingestion at stop step 1 and at main `Stop`, de-duplication, price table as data with its source noted, month roll-up, role ceiling, count caps, 80% and 100% parks, projected cost. Doctor: transcript schema, prices (15, 18). | P2-01, P1-24 | Unit on the transcript recorded in P1-24; within 5% of that session's reported cost (direct route) | 400 | A |
| P2-09 | Profiles captured at first spawn (the conductor's at bind, P2-13); uncalibrated mark; presets `prototype`, `standard`, `strict` wired into the tables. | P2-08 | Replay: unknown model gives a profile stub and a doctor warning; `prototype` skips challenge and judge | 200 | A |
| P2-10 | Calibration harness (set format, runner, scoring, cost cap) and the seeded sets: builder 10 tasks, judge 20 diffs, conductor 200 turns of "do what `next` says". Sets for Phase 3 and the Phase 4 expectation are authored now too, for one operator review. | P2-09 | Harness runs a 2-item dry set in replay; operator has reviewed the sets | 300 + data | A+O |
| P2-11 | Live calibration on the economy tier; start-up size per role; smoke script. | P2-10 | Results in `tests/calibration/` | — | A+O |
| P2-12 | In-place mode for the small path (17.2, 11): eligibility test, the `Where` question on the intake card, `mode` in `feature.json`, ownership by recorded writes, in-place fences with the extra deny list, in-place reconciliation (`in_place_moved`, `in_place_foreign`, `excluded`, `default_branch` precedence), a `rollback_point` at every release, owned-paths-only rollback, `janus restore`, the nothing-but-the-change rule for `janus commit`, in-place abandon, footprint exception in the inventory test. The plan-card side is P5-10. | P2-07, P1-21 | Replay with a fake operator who edits elsewhere, runs `npm install` and switches branch: a dirty or default-branch checkout is never offered; operator edits never count toward S caps, never reach the diff as the builder's and are never staged; a builder `git checkout --` or `git clean` is denied; the branch switch parks; every operator edit is recoverable from a `rollback_point`; `Commit for me` is withheld while an operator edit is present | 600 | A |
| P2-13 | Conductor: profile created at bind, drift check at first `Stop`, `enforce`, `conductor_drift` park, cost model of spec 15 in the projected cost, the cold-gap rotation suggestion and the hard threshold, cache writes priced per lifetime. | P2-08, P2-09 | Replay: a Sonnet session warns once and does not refuse; with `enforce` it parks; a prompt after a gap longer than the cache lifetime at 70k context gets the rotation suggestion and one at 40k does not; projected cost on a plan card includes the conductor | 200 | A |

P2-10's conductor set ("do what `next` says", 200 turns) runs only for a conductor model other than the default; the default is measured in P1-24 and P5-09.

**Exit (plan Phase 2):** start-up budgets hold per role; meter within 5% on the direct route, conductor included; builder completes at least 8 of 10 seeded tasks on the economy tier with code-carrying orders; P2-12's in-place scenario passes in replay and once live.

---

## Phase 3 — Pushback and approvals (about 1,500 lines)

| id | Task | Deps | Proof | Lines | Who |
|---|---|---|---|---|---|
| P3-01 | Machine extended to table 6.2 through `design`; medium-against-large rule; `changes_requested` loop for every approve card. | P2 | Property tests over the full table, one row per (stage, option) | 250 | A |
| P3-02 | Planner orders for spec and for design; spec size caps (defined here: lines and requirement count per size); scouting by `git grep` rendered into the order. | P3-01, P2-03 | Replay: spec ingested; over-cap spec rejected | 200 | A |
| P3-03 | Reviewer challenge order; item schema and shape rule; admission; irreversible forcing (10). | P3-02 | Unit: P1 without anchor demoted; four options rejected; an item on a declared security path loses `You decide` | 250 | A |
| P3-04 | Topics, delta-only second round, budget, the one-card `challenge` round, `Go through them` follow-ups. | P3-03 | Replay: 9 items give one card with 3 questions and the fourth question; an irreversible item is never behind `Accept all` | 250 | A |
| P3-05 | Decision records, supersession, blocking by `consumes_topics`, `undo`, standing delegation from the intake card, `needs_decision` routed through a reviewer item, metrics. | P3-04 | Replay: an open question blocks only its consumers; `undo` marks exactly the consuming tasks stale | 300 | A |
| P3-06 | Doctor: provenance self-test per surface, from P0-06's 0.3 results. | P0-06 | Unit with passing and failing recorded results | 80 | A |
| P3-07 | Verb router with provenance gating (absent row means not operator); `scope:` with `scope_changed`; typed `approve` behind the self-test; `leave` card (7.4, 7.5, 7.6). | P3-06 | Replay: a task-notification, a scheduled prompt, a cross-session message and a late-row prompt all fail to approve and fail to `go`; `scope:` ends the grant and re-opens the spec | 250 | A |
| P3-08 | Live reviewer calibration on the 5 seeded specs. | P3-04, P2-10 | Results recorded | — | A+O |
| P3-09 | Live: a real background agent completion and a real scheduled prompt against a pending gate; smoke script. | P3-07 | Gate did not move, recorded | — | A+O |

**Exit (plan Phase 3):** on five recorded specs the reviewer finds at least 80% of seeded gaps with at most three unseeded P0/P1 items; a background agent and a scheduled prompt both fail to approve, in replay and live.

---

## Phase 4 — Workspace, graph, freshness (about 2,800 lines)

Can start any time after Phase 1. No model is involved, so no live run. The readers are independent of each other.

| id | Task | Deps | Proof | Lines | Who |
|---|---|---|---|---|---|
| P4-01 | Fixture workspace generator: 12 repos across the four ecosystems, as a script. | P1-04 | Generator is deterministic | test code | A |
| P4-02 | Hand-written edge expectation for the fixture. Red until the readers land. | P4-01 | Reviewed by the operator in sitting S3 | data | A+O |
| P4-03 | Registry in full: scan, operator list, editor workspace file, remote normalisation, roles and flags, `test_roots`. | P1-09 | Replay on the 12-repo fixture | 200 | A |
| P4-04 | Fact store, blob cache, edge join, fan-out tri-state (13.1). | P1-08 | Unit: any `unparsed` manifest makes fan-out `unknown` | 250 | A |
| P4-05 | Readers: JSON, requirements. | P4-04 | Corpus property test | 250 | A |
| P4-06 | Reader: `pyproject` (PEP 621, Poetry) and Gradle version catalogs over `tomllib`. | P4-04 | Corpus property test | 100 | A |
| P4-07 | Reader: Maven with in-workspace parent resolution. | P4-04 | Corpus property test | 250 | A |
| P4-08 | Reader: Gradle forms and version catalogs. | P4-06 | Corpus property test; code-declared dependencies give `unparsed` | 300 | A |
| P4-09 | Reader: YAML subset (OpenAPI, compose). | P4-04 | Corpus property test | 250 | A |
| P4-10 | Readers: HCL subset, proto, declared keys. | P4-04 | Corpus property test | 300 | A |
| P4-11 | Discovery adapters: static list, one command; interface fixed for later. | P4-04 | Unit on a malformed row | 100 | A |
| P4-12 | `fresh()` full body behind the Phase 1 interface: base layer, overlay, non-ancestor full re-extract (13.3). | P4-04, P1-16 | Replay: commit, pull, branch switch, force-push of the base, uncommitted manifest edit, each giving exactly the targeted update; time budget on 10 repos and a 500-file pull | 350 | A |
| P4-13 | Knowledge cards: derived `commands` and `tests`; cartographer order, trigger, ingest with the evidence rule; staleness and withholding (13.4). | P2-04, P4-12 | Replay: a line whose blob changed is withheld and the order names the card | 300 | A |

**Exit (plan Phase 4):** edges on the fixture equal P4-02's expectation; freshness inside its time budget; each change kind gives exactly the targeted update.

---

## Phase 5 — Slices, grants, the workflow driver (about 1,800 lines)

| id | Task | Deps | Proof | Lines | Who |
|---|---|---|---|---|---|
| P5-01 | Slices: rest of table 6.2, slice cursor, later-slice challenge only on a new topic, delta designs always carded. | P3 | Replay: a two-slice feature walks the table | 250 | A |
| P5-02 | Grants: the `plan` card with its grant options, grant record, args built from the ledger, every stop condition of plan 4.12 ending the grant, one-shot auto-pass of slice gates (16.2). | P5-01 | Replay: each stop condition ends the grant with its reason; a resumed grant's args contain no finished task; a one-shot M feature needs no slice cards | 300 | A |
| P5-03 | `workflows/slice.js`; `PreToolUse(Workflow)` rule; script test under `node`. | P0-05, P5-02 | Script test with a stubbed `agent()`: reject-then-rework path, early stop, converge; replay: inline script denied, wrong args denied | 150 | A |
| P5-04 | `Stop` continuation whenever `next` is the main session's job, counter per operator prompt; stepwise driver, or its deletion per probe 0.17. | P5-03 | Replay: bound holds; never continues on a wait | 150 | A |
| P5-05 | Converge: order, four gap classes, findings to delta tasks through the planner, slice card. | P5-01 | Replay: a "partial" finding becomes a task behind a delta plan card | 250 | A |
| P5-06 | Context sensor with self-test and byte-counter fallback; thresholds; `rotation_required`; rehydration summary (15, 7.2). | P2-09 | Replay: past the hard threshold a spawn is denied; a new session gets a summary within its size and the same next action | 250 | A |
| P5-07 | Lease transfer and takeover: transferable leases, idle rule, `takeover` card, detached deny-all (16.1). | P1-06 | Replay: rotation moves the lease with no card; a takeover leaves the old session denying everything | 150 | A |
| P5-08 | Feature-path ship prep (single repo) and touch counting in replay: the scenarios of spec 21 are scripted and their touches asserted. | P1-21, P5-05 | Replay: 12-task M under one grant within 15 touches on the happy path | 200 | A |
| P5-10 | `Where` on the plan card: per-repo questions with `Where N` headers, the default carried from the intake card, `janus prepare` for several repos in parallel. | P5-02, P2-12 | Replay: a plan card with two eligible repos asks twice and creates one worktree and one in-place repo; a fourth eligible repo gets a worktree and the digest says so | 100 | A |
| P5-09 | Live: a 12-task feature as two slice grants, then again one-shot; measure main-session growth; force a rotation mid-slice; smoke script. | all above | Recorded run | — | A+O |

**Exit (plan Phase 5):** a 12-task feature runs as two grants with the main session growing by less than 2k tokens per slice, and a forced rotation resumes correctly from the ledger alone.

---

## Phase 6 — Multi-repo features and compatibility (about 1,500 lines)

| id | Task | Deps | Proof | Lines | Who |
|---|---|---|---|---|---|
| P6-01 | Multi-repo features: slices per repo, lazy worktree per repo, per-repo ship record, reconciliation across the feature's worktrees. | P5, P4-12 | Replay: a builder touching the feature's other worktree is caught | 250 | A |
| P6-02 | Exported surface: JVM, JS/TS, Python. | P4-05 to P4-08 | Corpus per ecosystem: removal, signature change, pure addition | 300 | A |
| P6-03 | Exported surface: OpenAPI, proto, Terraform, declared keys. | P4-09, P4-10 | Corpus: including a new required field | 250 | A |
| P6-04 | Obligations: prediction at design ingest, acknowledgement on the plan card with `set note:`, arming beyond the acknowledged, discharge per (repo, slice) by consumer search or an approved check (14). | P6-02, P6-03 | Replay: an acknowledged change does not stop the grant; an unacknowledged one parks; unknown fan-out is never discharged by search | 400 | A |
| P6-05 | Provider-first: `depends_on_release_of`, `awaiting_external`, release detected by ancestry after a fetch or answered on the `release` card, consumer base taken after a fetch that follows the answer (6.2, 5.2, 13.5). | P6-01 | Replay: the `release` card is issued on entering `awaiting_external`; a consumer slice cannot build before release; a provider merge, a squash merge and a rebase merge seen by fetch each confirm release without a click; the operator pushing the shipped provider branch does not park; after `Released` the consumer's worktree base is from a fetch that finished after the answer, even with a fetch 5 minutes earlier on record | 250 | A |
| P6-06 | Ship prep across repos in order; compatibility notes on the ship text. | P6-05, P5-08 | Replay: two-consumer scenario ships provider first | 100 | A |
| P6-07 | Live: shared library with two consumers on the fixture workspace; smoke script. | P6-06 | Recorded run | — | A+O |

**Exit (plan Phase 6):** a change to a shared library with two consumers is blocked until the obligation is acknowledged or discharged, and ships provider first.

---

## Phase G — Gates (spec 23; about 1,600 lines, less what the cuts remove)

From [docs/design/gates.md](../design/gates.md). Each stage is one sitting, ends with the suite green on 3.14 and 3.11, a live smoke run and a commit. It comes before Phase 7 (G5).

| id | Task | Deps | Proof | Lines | Who |
|---|---|---|---|---|---|
| G0-01 | Fold gates.md into spec.md as section 23, with pointers from the sections it changes; these rows. | cleanup pass | This commit | — | A |
| G1-01 | `definitions.py`: Python definitions through `ast` (name, kind, line, end, signature). | G0-01 | Unit: functions, classes, async, decorated, nested not listed; a syntax error is `unparsed` | 80 | A |
| G1-02 | `owners.py`: row validation and the path tree (`owner_of`, longest prefix); `conformance` (definitions added, per file, against one owner). | G1-01 | Unit: nested prefixes; a file no row covers; a definition added outside the owner is named | 150 | A |
| G1-03 | Dogfood: `docs/v2/modules.md` restored and made machine-readable; `test_hygiene` holds janus to it: every file under `lib/`, `hooks/`, `bin/`, `workflows/` has exactly one owner, every surface name is defined in its owner, a new owner row has a reason. | G1-02 | The hygiene test fails on a module with no row and on a surface name that moved | 120 | A |
| G2-01 | `owners.json`: schema, read, write, merge, citation staleness against a commit. | G1-02 | Unit: a row whose cited blob changed is withheld and named; merge replaces a concept and keeps the rest | 120 | A |
| G2-02 | Definitions for other languages: patterns for Java, Kotlin, TypeScript, JavaScript, Go. (`ctags` reads files in a work tree, so it is built with its first caller, G4-01.) | G1-01 | Corpus per language | 120 | A |
| G2-03 | `imports.py`: import edges for Python, Java, Kotlin, TypeScript, JavaScript, Go; `unparsed` for unknown forms; `git grep -w` for same-package and reverse edges. | G2-02 | Corpus and property test per language: the expected edges or `unparsed`, never another edge | 250 | A |
| G2-04 | The planner's slice (`owners.near`): anchors to owners, two hops, 20 rows; blob cache. | G2-01, G2-03 | Unit: a three-owner chain returns the first two hops; the cap holds on a wide fan | 100 | A |
| G2-05 | The cartographer writes `owners.json` in place of `reuse.md`: order text with the near files and their definitions, draft validation, ingest by merge. | G2-04 | Replay: a cartographer draft with a wrong blob is blocked once; a valid one lands in `knowledge/<repo>/owners.json`; no `reuse.md` is asked for | 150 | A |
| G3-01 | Task schema `owner` and `uses`; `delta.json`; the six ingest checks of 23.3; `owns` derived. | G2-05 | Unit and replay: each check's failure is one line; a task outside its owner's paths is refused; tests are exempt | 200 | A |
| G3-02 | Orders inline the `uses` surfaces as signatures inside a fifth of the code budget. | G3-01 | Golden order; a design whose `uses` overflow the share is refused at ingest | 80 | A |
| G3-03 | Plan card delta digest (8 lines); the reviewer's design challenge reads the delta and the map. | G3-01 | Golden card; replay | 80 | A |
| G3-04 | Cut the per-slice design loop: one design and one plan card per feature; a slice card opens the next slice's build under a grant of the chosen kind. | G3-01 | Replay: a three-slice, two-repo feature shows one plan card; the touch count drops | −150 | A |
| G3-05 | Cut M and L: one feature size; the one-shot grant is capped by task count. | G3-04 | Unit: 16 tasks withhold the one-shot label; two repos do not | −40 | A |
| G3-06 | `Replan` on `outside_ownership` and a second `judge_reject` (`needs_context` and `turn_cap` already send the task back to the planner). | G3-04 | Replay: `Replan` leads to a planner delta order and the plan card | 40 | A |
| G4-01 | Conformance in the stop pipeline and in re-evaluation: block once, then park `outside_ownership`. `ctags`, when installed, reads the changed files that are not Python. | G3-01 | Replay: a builder that adds a function in another owner's file under its own prefix is sent back, then parked; with a fake `ctags` on `PATH` its output is used | 120 | A |
| G4-02 | Diff ratchets: `ratchet` on a check, proposal by argv, baseline at prepare, comparison at stop, baseline lowered on accept. | G4-01 | Replay: a repo whose linter already fails passes a clean task and blocks a task that adds a finding | 180 | A |
| G4-03 | The built-in scan is labelled as the fallback; the judge's order carries the map rows and the two questions. | G4-01 | Golden judge order | 50 | A |
| G5-01 | Gate 1: `Observe:` and `By eye:` lines, `## Out of scope`, the ingest checks. | G3-01 | Unit: a requirement without an example is refused | 60 | A |
| G5-02 | `acceptance.json`: validation, approval by hash on the plan card, the runner with `expect` and `start`. | G5-01 | Unit: `expect` met and not met; a `start` process is stopped; a changed entry does not run | 180 | A |
| G5-03 | The fail-on-base guard in `janus prepare`. | G5-02 | Replay: a check that passes on the base sends the design back with its name | 80 | A |
| G5-04 | Gate 3b: acceptance on the evaluated tree, `trace.json`, whole-diff ratchets, the `unrequested` order, findings to a planner delta (twice at most), the summary and "check by eye" on the last card. | G5-03, G4-02 | Replay: an untested requirement becomes a delta task; a green feature shows a closed table | 250 | A |
| G5-05 | Cut per-slice converge; compatibility discharge moves to the end of a slice's last task; the delta lands in the map at ship. | G5-04 | Replay: `test_obligations` green without a converge order; after a commit the map has the new owner | −120 | A |
| G6-01 | Fresh-user acceptance on two or three repositories janus was not built against. | G5-05 | Recorded runs | — | O, A assisting |

**Exit:** a feature whose design would have put one idea in two owners is refused at the plan card; a task that defines something outside its owner is sent back; a requirement with no passing test cannot reach the ship card unremarked.

**Progress, 2026-12-09:** G0 (`129ff9a`, `2e8a503`), G1 (`5bde9b8`), G2 (`ba3ee58`), G3 (`3d38f15`), G4 (`32dcadf`) and G5 done, each with the suite green on 3.14 and 3.11 and the tracer smoke passing; the exit holds in replay (`tests/replay/test_gates.py`). G6 has not started: no feature-path live run was made in this phase.

---

## Phase 7 — Beta and retirement

| id | Task | Who |
|---|---|---|
| P7-01 | macOS run on the working implementation: probes that differ by platform (0.9, 0.11, 0.14 at least), payload fixtures, `tests/run.sh`, the smoke script, and the doctor's interpreter check against the system `python3`. Fixes land behind `hostos.py` and `paths.py`; each becomes a replay scenario first. | O runs, A fixes |
| P7-02 | Raw Linux run, as P7-01, when a machine is available. | O runs, A fixes |
| P7-03 | Native Windows port and run when a machine is available: the Windows side of `hostos.py` (lock, process groups, terminate), drive-letter paths in `paths.py`, a native shim calling `python3 -m janus.hook`, then as P7-01. | A, then O |
| P7-04 | Doctor: managed-policy checks, from P0-07's result. Install on the real workspace by the route that result dictates. | A, then O |
| P7-05 | One small, one medium, one multi-repo feature. Record touches, questions, parks, spend, wall-clock against plan 4.6 and plan section 3. | O, A assisting |
| P7-06 | Fix what the beta finds; each defect becomes a replay scenario first. | A |
| P7-07 | Documentation in the house style: README gateway, INSTRUCTIONS, DESIGN. No mermaid. | A |
| P7-08 | Retire v1 on `main` (needs a push); decide plan section 8's deferred list. | O |

---

## Not in any task

Everything in plan section 8, plus: pushes and pull requests, fetching anything but a repo's default branch, a second operator, a Codex backend, session-title status (it is a nice-to-have behind probe 0.4), automatic re-derivation of knowledge cards. Each would be a new task, not a stretch of an existing one.
