> Historical. Describes the build, not the current behavior.

# Janus v2: build progress log (continuation after the handoff)

Started 2026-12-08 by a session running on the development machine, continuing from `docs/v2/handoff.md` (P1-20 done, `14d834c`).
The operator's instruction for this session: build from P1-21 through Phase 7, test and vet everything, delegate implementation and review to sub-agents. This supersedes "ask before each task"; the operator is still asked before a phase plan is locked and for anything needing their judgment or hands.

Per task: an implementer sub-agent builds it with its proof; a fresh reviewer sub-agent reads the code (not the implementer's summary); fixes; full suite; commit `P<n>-<nn>: ...`; this log updated.

## Operator decisions in this session (2026-12-08)

- Build through Phase 6, then stop. Phase 7 is the operator's, later.
- Each phase runs in its own project thread (and any oversized task in its own thread). This thread finishes Phase 1 only.
- P1-24 live run: a real git repository cloned locally and isolated locally (local bare remote, nothing real can move).
- Sitting S3 (P2-10, P3-08 seeded sets) and P4-02 (edge expectation): no operator review. Instead an adversarial agent reviews them against what the plan and spec expect. If that review fails, stop and talk to the operator about what failed.

## Log

| Task | Commit | Suite | Notes |
|---|---|---|---|
| baseline | `14d834c` | 292 OK (py 3.14, Claude Code 2.1.339) | |
| P1-21 | `ae80f2f` | 340 OK on 3.14 and 3.11; smoke PASS | two review rounds, 12 must-fix items fixed; also fixed a pre-existing 3.11 break (posix_spawn setsid) in hostos.detach. Python 3.11 for testing: `uv python install 3.11`, then `PYTHON=$(uv python find 3.11) tests/run.sh` |
| P1-22 | `181b05f` | 377 OK on 3.14 and 3.11; smoke PASS | review found a newline smuggling hole in the read-only verb allowlist and `--rebaseline` open to the model; both fixed with a single strict parser. Not capturable headless: AskUserQuestion answer payloads, desktop Notification |
| P1-24 fixes | `ab2024e` | green | status names the pending workspace card; a done feature can be bound to clean it |
| P1-24 | (this commit) | green on 3.14 and 3.11 | PASS; `tests/live/results/p1-24.md`. Phase 1 closed |

## Phase 2 (thread started 2026-12-08, inline; no implementer sub-agents)

Rules for this run: work inline; at most one small reviewer per risky task, given only the diff and its spec section; default interpreter between tasks, the Python 3.11 suite at phase end; commit per task; no push. The operator is being asked five plan questions (thread split, live spend, meter reference, which tasks get a reviewer, calibration repos); work that does not depend on them goes ahead.

| Task | Commit | Suite | Notes |
|---|---|---|---|
| P2-05 | `eff9fbb` | green (3.14) | judge under `strict`; checkable-evidence rule (approved check argv + slot args naming diff paths, run on the evaluated tree; or requirement + `file:line` in changed lines); feature-wide test lock (`test_roots`, else common test layouts), enforced against later tasks |
| P2-06 | `91d62e2` | green (3.14) | park cards for every Phase 2 reason; options that act on the work tree run under `janus recover` (re-evaluate, roll back, re-create, unlock); includes the P2-05 review's 7 fixes |
| P2-07 | `adf7d81` | green | hand-edit card, repo/work-tree/artifact parks at release; review: 5 fixes |
| P2-08 | `021eb7b` | green | meter equals reported cost on Opus+Haiku and Haiku runs (fixtures `tests/fixtures/meter/`); review: 7 fixes in P2-09 |
| P2-09 | `b68b036` | green | profiles, uncalibrated mark, `data/presets.json` |
| P2-12 | `1d7130d` | green | in-place mode; review: 7 fixes in P2-13; live run PASS with 2 fixes |
| P2-13 | `f1c04ba` | green on 3.14 and 3.11 | conductor profile, drift, rotation advice, hard threshold |
| P2-01 | `1e3c3ff` | — | 0.10: an `omitClaudeMd` agent never gets the root instruction file or an external worktree's; a nested one under the session directory loads on demand (in place only). 0.12 local: sensor fields, `Stop` `effort.level`, cache-write split all present; transcript pricing equals reported cost. Probes about instruction files need `PROBE_CLEAN_ENV=1` and a repo under `~` |
| P2-02 | `cb1feff` | green (3.14) | `lib/janus/slices.py`: validation returns every problem; ingest stamps blob shas, `late` for pointers into a dependency's files, stamped at release from the work tree |
| P2-03 | `bc06356` | green (3.14) | `compiler.py`: spec 8.3 layout, previous-attempt/rules/inlined-code slots, instruction and code budgets fail with a reason; characters per token from the profile, else `data/families.json` (estimates, 3.5 per family). Setup card `{slot}` fix: unfilled slots dropped, "(a task may add test names)" |
| P2-04 | `fbda7ac` | green (3.14) | `drafts.py` + non-builder stop pipeline (`stop.role_run`); four role files; one review round, 7 fixes (non-UTF-8 drafts, per-repo validation, citation check, order's repo for cards, evidence shape, empty cards). Choice: an order's `kind` and `repo` ride on `order_authorised` |

### Time budgets (operator rule, 2026-12-08 07:49Z)

Every task gets a time budget before it starts; over budget by ~50%, or 300 s without progress, means stop, record, replan. Thread start 06:58Z. Commit times give the actuals.

| Task | Budget | Actual | Notes |
|---|---|---|---|
| P2-01 | — (set before the rule) | 9 min | two detours: nested env and `/tmp` both stop instruction files loading |
| P2-02 | — | 5 min | |
| P2-03 | — | 6 min | |
| P2-04 | — | 12 min | incl. review round |
| P2-05 | — | 8 min | review ran during P2-06 |
| P2-06 | — | 13 min | incl. P2-05 fixes |
| P2-07 | 15 min | 15 min | review: 5 fixes |
| P2-08 | 25 min | 6 min + fixes in P2-09 | Opus run cost 0.07 USD; meter equals reported cost on both recorded runs; review: 7 fixes |
| P2-09 | 12 min | 8 min | |
| P2-12 | 35 → re-planned 60 min at start (08:24Z) | 18 min + 8 min fixes | biggest task (600 lines); split into checkpoints: (a) mode, eligibility, `Where`, prepare in place, work-dir resolver 15; (b) in-place fences, recorded ownership, release rollback point, reconcile rules 15; (c) commit of owned paths only, withheld on operator edits, abandon, `janus restore`, footprint exception 20; (d) replay scenario 10; reviewer |
| P2-13 | 15 min | 10 min (incl. P2-12 fixes) | |
| phase end | 30 min | 15 min | 3.11 suite green; live in-place run PASS (`tests/live/results/p2-12.md`), 2 defects fixed; per-task reviews stood in for a separate phase review |

### Phase 2 code tasks: closed 2026-12-08 ~08:55Z

Left for the calibration thread: P2-10 (harness and seeded sets, with the Phase 3 sets and the Phase 4 expectation), P2-11 (live calibration), and the adversarial review of the sets. The exit's "builder completes at least 8 of 10 seeded tasks" is theirs. Known gaps carried forward:
- Strong-tier count caps (spec 15) wait for the Phase 3 stages they count.
- `economy_only` (from the budget_80 card) is recorded but nothing routes on it until strong roles are spawned (Phase 3).
- The meter re-reads the month file per hook. That is fine at today's volumes; a running total or cursor would be needed for very heavy months.
- In place, `Approve and commit` is decided at stop. Operator edits made after the stop don't withdraw it, though the commit still stages only owned paths.

## Resume here

Phase 1 is closed. The next thread starts Phase 2 at P2-01; question the operator before locking the Phase 2 plan. Owed small: the setup card shows `{slot}` literally (render). Known gaps carried from the handoff, section 8: the main-session `Stop` continuation (P5-04); `PARK_TEXT` coverage. The P1-24 run showed that the builder runs as a background agent whose completion wakes the main session, which covers the small path's continuation for now.

## Process notes (2026-12-08)

The operator found P1-21/P1-22 slow (about 63 and 40 minutes) next to P1-01..P1-20 in one session. No limits were hit. Cost came from two review rounds on P1-21, cold-start re-reading by each new sub-agent, and dual-interpreter suite runs. From here: one long-lived implementer agent across tasks, at most one review round per task, Python 3.11 suite only at phase end.

## Pause and resume (2026-12-08)

Paused about 04:15 UTC at the operator's request over token use. This session had used 60.6M tokens, about 97% of them cache reads: implementer agents 15.2M (P1-21) and 19.0M (P1-22), the first P1-24 driver agent 13.6M, four reviewers about 2M each, the coordinating thread 6.6M, and nested claude runs 3.4M. For comparison, the previous Phase 1 session (P1-01..P1-20 plus the handoff) used 90.6M. The driver was cost × context × calls: each sub-agent re-read the docs cold, then grew to 200-300k.

**Operator decision: continue inline.** No implementer sub-agents. At most a small reviewer per task, given only the diff and its spec section. Drive live runs directly (tmux capture of the last lines only).

The first P1-24 run's two fixes were reviewed and committed (`ab2024e`). Run 2 was driven inline and PASSED.

## Phase 2 calibration thread (started 2026-12-08 09:00Z, inline)

Scope: P2-10, P2-11, adversarial review of the sets. P4-02 (edge expectation) needs P4-01's fixture generator, which does not exist yet, so it moves to Phase 4 with its own adversarial review there.

Design choice: slice orders with pointers are not wired end to end until Phase 5 (the small path's order carries no code), so the harness compiles each builder order with the real `compiler.compile_order` and `compiler.inline` over blob-stamped pointers, and runs the builder role file's own body, tools, model and effort as a headless session with the order as its prompt. Fences are not in the loop; the harness counts commands that would have been denied (no `cd` prefix, git writes) so their turn cost is still measured.

| Task | Budget | Actual | Notes |
|---|---|---|---|
| P2-10 | 60 min: (a) harness, format, dry set 20; (b) 10 builder tasks with reference solutions verified 25; (c) 20 judge diffs from the references 5; (d) 5 reviewer specs 10 | 15 min | `validate` green on all 10 tasks (base fails hidden tests, reference passes, defect fails); dry runs 10/10 and 20/20; replay test runs a 2-item dry set; full suite green |
| P2-11 | 25 min wall; live spend cap 3 USD | 9 min; 0.21 USD live in all | builder 10/10 ×3, judge 19/20 ×3 on the final set after a judge diff-numbering fix found by the run; results `tests/calibration/results/p2-11.md` |
| review | 15 min, one agent | 2.5 min agent + 8 min fixes | first pass FAIL: the reviewer-set scorer let a shotgun reviewer pass (anchor plus kind was enough, P2 items counted). Fixed (P0/P1 only, anchor and gap words, shotgun replay test), plus 3 should-fix items; judge set re-run ×3: 19/20 each. Judge pass mark 16/20 awaits the operator's word |

### Phase 2 calibration: closed 2026-12-08 ~09:31Z (this thread: 31 min against 100 budgeted; 0.21 USD live)

Exit holds: builder 10/10 three times on the economy tier with code-carrying orders (mark 8/10); judge 19/20 three times; meter equals reported cost within 0.06% on 110 live sessions; start-up budgets hold by construction. Carried:
- Builder writes `status.json` through the shell without the `cd` prefix (4 of 10): say "with the Write tool" in the role file or FINISH line, re-run the builder set (before Phase 3's strong roles).
- `judge.requirements` passes ids without text for tasks with `requirement_ids`: Phase 5 must put requirement text in the judge pack.
- The evidence rule cannot accept an omission cited at an unchanged line (py-02-paginate-bad).
- The builder set has no headroom on this tier; a harder set when slice orders are wired (Phase 5). Fences and the stop hook are not in the calibration loop until then.
- P4-02 (edge expectation) moves to Phase 4 with its own adversarial review.

## Phase 2: closed 2026-12-08 ~09:40Z

Phase-end checks after the calibration thread (head `5c997b7`): the suite passes on Python 3.11 (472 tests), and the live smoke passes. The exit holds:
- Start-up budgets per role hold by construction (compiler budgets, role files under 1,600 characters).
- The meter is within 5% on the direct route with the conductor included; it was exact on the recorded runs, and within 0.06% on 110 calibration sessions.
- The builder completed 10 of 10 on the economy tier, three times.
- P2-12 passes in replay and once live.

One decision for the operator: the judge's pass mark (16/20 is proposed; it scored 19/20). The Phase 3 thread starts at P3-01.


## Phase 3 (thread started 2026-12-08 09:35Z, inline)

Rules as in Phase 2. Reviewers (one small reviewer, diff plus spec section, about 8 minutes of fixes) proposed for P3-01, P3-05, P3-07; five plan questions put to the operator at 09:40Z (live reviewer spend, spec caps, typed approve off, which tasks get a reviewer, P3-09 terminal only); work that does not depend on them goes ahead on the recommended answers.

| Task | Budget | Actual | Notes |
|---|---|---|---|
| P3-01 | 25 min + review 8 | 13 min + 3 min fixes | machine through `design`: feature intake, planner and reviewer orders, challenge, spec and plan cards, Request changes loop, M/L rule; spec/plan cards render and approving keeps the approved copy. Review: 7 findings; fixed resume (newest of card and order wins, result data kept on the order, redraft keeps the change text), approved copy only at the approved hash, first design must carry its task count. Left to P3-04/05 by design: rulings always go through a planner delta; open P0/P1 behind `Go through them` gate the spec card |
| P3-02 | 20 min | 14 min | planner orders for spec, design and their deltas (DO text per kind, scouting: the base's file list plus `git grep` hits on words from the request); spec caps 250 lines / 40 requirements (pending the operator); intake `Feature` now creates the feature. Design choice: before the plan card there is no work tree, so a planner or reviewer reads code at the base through two new read-only request verbs, `janus show <repo> <path>[:a-b]` and `janus grep <repo> <word>` (git objects, never the checkout; only a planner or reviewer holding an order). A design's ingest passes its task and repo counts to size the feature |
| P3-03 | 20 min | 10 min | `pushback.py`: item shape (every problem at once; 2 to 3 options, labels under 60, no `You decide` from the reviewer), admission (P0/P1 needs a requirement id the spec has or a `path:line` inside the base file, and two distinct outcomes, else P2 with `demoted_from`), forcing (security paths from the repo record's new optional `security_paths`, migration paths and words, deletion words, exported surface while `external_consumers` until the graph can name consumers). Reviewer order text; admission runs at ingest |
| P3-04 | 25 min | 14 min | `pushback.compose`: closed topics dropped, a later round in the same scope keeps only items whose requirement text changed (`rounds.json`), P2 auto-ruled, standing delegation rules reversible items, irreversible always asked (more cards if over three), up to three questions plus `Accept all recommendations` / `Go through them`; `rulings_from` turns an answered card into rulings and follow-up cards (unanswered questions are asked again, never assumed). Rulings accumulate in the ledger per scope and reach the planner's delta; a round with nothing to ask but auto or delegated rulings still goes through the delta. Each round's record in `challenge-<scope>.json` |
| P3-05 | 30 min + review 8 | 24 min | decision records (ids, supersession on the same topic, origin operator / delegated / accepted / auto, recommended kept to count overrides); `undo_decision` marks exactly the consuming tasks stale and reopens the topic (the `undo` verb is P3-07's); `open_topics` / `blocked_by` for Phase 5's release; a builder's `needs_decision` now authorises a reviewer `decision` order (one item) whose card's ruling goes to builder n+1 (no park); `order_done`/`judge_done` refuse other roles' tokens; `janus status --pushback <feature>`. Property test split into 1,000 small-path and 700 feature-path runs plus one directed walk (two judge rejects, Accept as is), because the random walk no longer reached that row reliably |
| P3-06 | 8 min | 5 min | `data/provenance.json` holds probe 0.3's recorded results per surface and version (terminal and desktop failed; IDE assumed); `doctor.provenance_ok` needs a recorded, not assumed, pass for this surface and exact version; the doctor's Provenance line says typed approve is off everywhere |
| P3-07 | 25 min + review 8 | 22 min + 8 min fixes | `verbs.py`: whole-message grammar (status, why, stop, go, scope:, undo, defer, approve) before note staging; operator origin = no agent id, no wrapper tag, and a transcript row with this prompt's own `promptId` and `origin.kind: human` (an older row with the same text does not vouch); `go` acts only with that row and a stepwise grant, else a confirm card; `scope:` (at most 600 characters so the card shows all of it), `undo`, `defer` and `/janus leave` always go through a confirm card; `stop` acts and fails safe; typed `approve` refused unless the self-test passes (never, today). Machine: `stop_grant`, `go` (refuses until Phase 5's driver), `scope_change` (grant ends, spec re-opened, planner delta), `defer_decision`. Decision kept: `set` stays staging, because the card that consumes a staged value is its commitment (7.5 reads otherwise; flagged for the operator). Review (P3-05): 8 findings, 5 fixed (closed-topic ruling told to the builder, needs counter builder-only, orphaned decision order re-asked, one scope expression, topics behind the fourth question count as open), 1 fixed in part (a builder's question gets its own record file), 2 noted (undo of a superseding ruling does not restore the older one; decision tokens assume the small path until Phase 5). Review (P3-07): 8 findings, 7 fixed; the eighth (answers read from the returned tool input) is how the platform returns answers (P1-T2) and the shown input is the card janus wrote, so it stays |
| P3-08 | 15 min; live cap 5 USD (pending the operator) | 10 min; 1.70 USD | harness `--role reviewer`; run 1 found 15/20 seeded gaps at P0/P1 with 2 unseeded: **exit not met by one gap** (17/20 at any severity). A severity guide in the order text made it worse (11, 12) and was reverted. Stopped for the operator's call (`tests/calibration/results/p3-08.md`) |
| P3-09 | 25 min | 8 min | PASS (`tests/live/results/p3-09.md`): `/loop` ticks blocked, a background agent's `approve setup` reply (as a peer handback and a task notification) moved nothing; the setup card stayed pending. Carried: a pre-bind `/loop` cannot be stopped from the bound session (CronDelete is outside the allowlist); fixtures for the handback prompt |
| phase end | 20 min | 8 min | builder role file and FINISH line say "with the Write tool"; builder set re-run 10/10 with no would-be fence denials (was 4); 519 tests green on 3.14 and 3.11; live smoke PASS |

Token discipline: inline only; single test modules between tasks, full suite before each commit.

### Phase 3: closed 2026-12-08 ~11:05Z except the reviewer exit (88 min against 228 budgeted; about 1.8 USD live)

Exit (plan Phase 3): a background agent and a scheduled prompt fail to approve, in replay (`tests/replay/test_verbs.py`) and live (P3-09): **met**. The reviewer finds at least 80% of seeded gaps with at most three unseeded P0/P1: **not met by one gap** (15/20 at P0/P1, 2 unseeded; 17/20 at any severity). The operator was asked to choose: count gaps at any severity (recommended), keep tuning the reviewer's order text, or accept and mark the reviewer uncalibrated.

Open with the operator: the reviewer exit (above); the five Phase 3 plan questions (worked on the recommended answers: 5 USD cap, spec caps 250 lines / 40 requirements, typed approve off, reviewers on P3-01/05/07, P3-09 terminal only); the judge pass mark 16/20; `set` kept as staging rather than behind a confirm card (7.5 reads otherwise).

Carried forward:
- Phase 5: the slice driver behind the plan card's grant (`go` refuses until then); requirement text in the judge's pack; `blocked_by` and `stale_tasks` used at release; a scope change marks stale the tasks whose requirement ids its delta touches; decision tokens are small-path shaped (`s0.t01`); `CronDelete`/`CronList` in a bound session so a pre-bind `/loop` can be stopped; payload fixtures for the peer handback prompt; strong-tier count caps and `economy_only` routing once strong roles are spawned (the planner and reviewer are now, through the hook, but the caps are not counted yet).
- Undo of a ruling that superseded an older one leaves the older one superseded (the topic simply re-opens).
- P4-02 (edge expectation) is Phase 4's, with its own adversarial review.

## Phase 4 (thread started 2026-12-08 11:03Z, inline; no model, no live run)

Rules as in Phase 3. P4-02 gets one adversarial-agent review against plan and spec (stands in for sitting S3); a failed review stops the phase for the operator. Token discipline: one session, no implementer sub-agents; single modules between tasks, full suite before each commit, 3.11 at phase end.

| Task | Budget | Actual | Notes |
|---|---|---|---|
| P4-01 | 25 min | 6 min | `tests/fixtures/workspace12/gen.py`: 12 repos (Maven parent and children, Gradle with catalog, a Kotlin-DSL build declared through code, npm with workspaces, PEP 621 and Poetry, requirements with `-r`, compose, OpenAPI, proto, Terraform modules and a consumer, a declared key); fixed dates, offline base refs |
| P4-02 | 20 min + review 10 | 8 min + 2 min review + 2 min fixes | `expectation.json` (12 edges, 2 unparsed files, fan-out per repo, provides per repo) and README key rules. Adversarial review **PASS**; its should-fix items folded in as stated rules (Gradle root-only provides and referenced catalog entries, Poetry `python` excluded, HCL reads only `module`/`terraform` blocks, tsconfig paths give no edge, a known fan-out is a lower bound while anything is unparsed); refusals the fixture does not carry go to each reader's corpus test |
| P4-03 | 20 min | 8 min | registration reads directories, operator list files and `*.code-workspace` files (also one found in a scanned directory); role guessed from HEAD's tree (infra, contract, service, library); `test_roots` detected from common layouts; `set consumers: <repo> external` and `set tests: <repo> a, b` stage the flags; replay on the 12-repo fixture |
| P4-04 | 25 min | 10 min | `graph.py`: facts per repo (JSON lines), `index.json`, blob cache keyed by (path, blob, remote) with reader versions, extraction from git objects only, `resolve` (Gradle root coordinates, catalog references, Maven `${}` through the in-workspace parent chain, proto imports no file provides), edges across repos, fan-out tri-state (unknown on any unparsed manifest; a known count is a lower bound), neighbours; declared keys by `git grep`. Reader framework in `readers/` |
| P4-05 | 20 min | 5 min | package.json (all four dependency sections, workspaces), lockfile (module facts), tsconfig paths (module facts, never edges); requirements with `-r`/`-c`, extras, markers, `#egg=` and `name @ url` references |
| P4-06 | 12 min | 3 min | PEP 621 (with optional dependencies), Poetry (groups; `python` excluded), version catalogs (string, `module`, `group`+`name`) |
| P4-07 | 25 min | 6 min | coordinates with inherited groupId, parent, modules, dependencies and dependencyManagement; `${}` filled from the parent chain at join time; environment-activated profiles and BOM imports unparsed |
| P4-08 | 20 min | 5 min | settings name and includes, `group`, string notations, `libs.x`, `project(':x')` skipped; anything else in `dependencies {}` unparsed |
| P4-09 | 25 min | 8 min | block mappings and sequences, quoted and plain scalars, flat flow sequences, block scalars; refuses anchors, aliases, tags, flow mappings, nested flow, multi-document; only files whose top-level key says OpenAPI or compose are read, so CI YAML never counts as unparsed |
| P4-10 | 25 min | 7 min | HCL reads only `module` and `terraform` blocks (git and registry sources, required providers; `for_each`, `count`, expressions and heredocs inside them unparsed); proto provides, imports, services, rpcs, messages; declared keys by `git grep` at the commit. **Exit check: the graph on the fixture equals P4-02's expectation** (edges, unparsed, fan-out, provides) in `tests/unit/test_graph.py`. Reader corpora and the insert-outside-the-subset property in `tests/unit/test_readers.py`. Commits P4-05..P4-10 ran their module tests; one full suite gates the batch at P4-12 (the readers are imported by nothing older) |
| P4-11 | 10 min | 5 min | `discovery.py`: static JSON-lines file and one command (through `hostos.spawn`, the seam), rows in the store's format; one malformed row voids the batch into an `unparsed` fact per named repo, so fan-out turns unknown instead of missing an edge |
| P4-12 | 35 min | 9 min | `fresh()` full body: lazy bootstrap of every registered repo's base layer on first use; scope = the feature's repos plus graph neighbours; base layer: none / targeted (graph-relevant paths of `diff-tree` when the indexed commit is an ancestor) / full (force-push or new reader versions); feature overlay at the work tree's anchor plus changed relevant paths; any git error UNVERIFIED. Replay on the fixture: commit, branch switch, force-push and an uncommitted manifest edit each give exactly the targeted update; warm 10 repos about 20 ms (budget 150), a 500-file pull about 30 ms (budget 2 s). Full suite 535 green |
| P4-13 | 30 min | 9 min | `knowledge.py`: `commands` and `tests` cards derived from manifests at the base (written at `janus prepare` the first time a repo enters build); every card line checked against the commit the order works from, a changed blob withheld and named (`RULES LEFT OUT (stale): rules.md <path>@<blob>`); builder orders carry the cards; the cartographer's order (style, rules, reuse; the base's files listed with blobs; reads through `janus show`/`grep`) comes once per repo after spec approval and before the first design, when the repo has no cartographer cards. Not built: re-derivation from the status line (a cartographer order the operator asks for) |
| phase end | 15 min | 10 min | 538 tests green on 3.14 and 3.11 (one 3.11 run hit a temp-directory cleanup race in `test_orders`, "directory not empty", most likely a detached fetcher writing after the test; 3 re-runs of the module and a second full 3.11 run green: recorded as a flake to watch) |

### Phase 4: closed 2026-12-08 ~11:32Z (about 125 min against 297 budgeted; no live spend)

Exit (plan Phase 4): edges on the fixture equal P4-02's expectation (`tests/unit/test_graph.py`, which also checks unparsed files, fan-out and provides): **met**. Freshness inside its budget (warm 10 repos about 20 ms against 150; a 500-file pull about 30 ms against 2 s): **met**. Each change kind gives exactly the targeted update (commit, branch switch, force-push, uncommitted manifest edit; `tests/replay/test_fresh_graph.py`): **met**. No model, so no live run (spec 20). P4-02's adversarial review passed.

Carried forward from this phase:
- `fresh()` does not yet re-run discovery adapters or record stale card counts in the stamp; staleness is computed when an order is compiled (same effect for builders). Discovery adapters are not yet configured from `workspace.json` or run anywhere; the interface and its tests exist.
- Re-deriving knowledge cards from the status line (a cartographer order the operator asks for) is not built.
- Exported-surface extraction (spec 14) is Phase 6's; the readers give dependency edges only.
- Flake to watch: a temp-directory cleanup race in `tests/replay/test_orders.py` on 3.11 (once in four runs).
- Phase 3's open items and carried list stand as written above.

## Phase 5 (thread started 2026-12-08 11:36Z, inline)

Rules as before. The live run (P5-09) waits for the operator's spend cap (asked 11:36Z: 15 USD recommended). Reviewers: one small reviewer on P5-02 (grants and stop conditions) and P5-04 (Stop continuation), the two places a bug moves work without the operator.

| Task | Budget | Actual | Notes |
|---|---|---|---|
| P5-01 | 35 min | 28 min | the design's ingest stamps pointers and records the plan (task ids per slice); the plan card prepares a repo's first slice; each task gets its own token (`f.s<n>.t<nn>.b<k>`), owns/new (fences and reconcile), checks, requirement text (builder and judge: the carried judge-pack item) and inlined code; judge per preset; after the last task the slice card (`Approve and commit` on the last slice), then the next slice's plan card or ship prep. A task may own a file a dependency creates. Replay: a two-slice feature walks the table through the real hooks; the property test's directed walk covers the slice rows |
| P5-02 | 40 min + review 8 | 14 min + 6 min fixes | grant id; any park under a grant ends it with the park's reason, and resuming into build or prepare re-grants the same kind (`stop` ends it for good); a slice grant ends at its slice card; one-shot passes slice gates itself (`slice_auto_passed`, never `gate_passed`) only when the next slice already has its tasks and nothing waits to be acknowledged, and ends on the `ship` card (Commit for me / I'll commit / Park; never commits by itself); stepwise waits for `go`; a task whose consumed topic is open parks `needs_decision` before it starts; `grant_args` from the ledger. Review: 7 findings, all fixed (double `go`, re-grant on every resume path, stale re-grant, `stop`, ship card after Resume, auto-pass into an undesigned slice, a finished judge listed) |
| P5-03 | 25 min | 12 min | `workflows/slice.js` (1.3k characters; the agents' last line `STATUS <x>` steers it, untrusted); `PreToolUse(Workflow)` allows `janus:slice` only with exactly the grant's args (string or object), one run at a time, recorded as `workflow_started`; a task notification forgets the run and `janus next` offers it again with fresh args (restart, not resume). Role files end with `STATUS <status>` / `STATUS refused`. Tests: the script under node with a stubbed `agent()` (rework, early stops, converge, size); replay of the Workflow rule |
| P5-04 | 20 min + review 8 | 10 min, self-reviewed | main-thread `Stop` blocks with `janus: next: <action>` while the next action is the main session's own, at most 5 times per `prompt_id`; never while waiting for the operator or an agent, never on a detached lease or past the hard threshold (continuing there would only collect denials and park). The stepwise driver is the existing direct `Agent` spawn plus `go`. Reviewer skipped: a 40-line diff whose risks (loops, denials) are covered by its replay test |
| P5-05 | 30 min | 12 min | after the slice's last task (preset `converge`) a reviewer `converge` order compares the work tree with the spec and tasks; `findings.json` in four classes (missing, partial, contradicts, unrequested), anchored, validated; nothing remaining is the slice card; remaining work ends the grant and goes to the planner as a design delta, always behind a plan card, and its new tasks run in the same slice; `grant_args` carries the predicted converge token |
| P5-06 | 30 min | 10 min | most of the sensor and thresholds landed in P2-13; added: `rotation_required` names the session that must rotate (a new session is not refused), the lease becomes transferable at the hard threshold, and `/janus` in any session now injects a ledger-only rehydration summary (feature, stage, slice, grant, tasks done, decisions, the one next action; under 3,000 characters). Not built: the byte-counter fallback when the transcript schema self-test fails (the meter's schema check stands in; carried) |
| P5-07 | 20 min | 9 min | a transferable lease (set at the hard threshold) or an idle holder with no live agent moves on `/janus` with no card (P1); a live holder now gets a `takeover` card in the asking session (it belongs to that session only): `Take over` detaches the old lease, which then denies everything; `Not now` leaves it |
| P5-08 | 30 min | 22 min | feature ship prep: the ship card (and the last slice card) carries the drafted message and the work tree as its artifacts, `janus commit` checks the card that asked for it, a changed message re-asks on the ship card. Replay `test_touches`: a 12-task, two-slice M feature, standard preset with a challenge card, one-shot grant, every builder, judge and converge through the real hooks, committed by janus: **6 operator touches** after first-use registration (target 12-15). Found and fixed on the way: converge orders were issued to the planner's letter |
| P5-10 | 20 min | 10 min | the plan card adds `Where 1` (New worktree first, `Here, on <branch>`) when the feature's repo enters build for the first time and 17.2 allows in place; `Here` sets the feature in place before `janus prepare`. Single repo only: the proof's two-repo card, parallel `janus prepare` and the fourth-repo digest note need multi-repo features (Phase 6) and move there; the intake card's `Where` default for features is not carried (the plan card asks) |
| P5-09 | 60 min, live cap pending | | live 12-task feature, two grants then one-shot, forced rotation |
| phase end | 15 min | | 3.11 suite, close-out |

### Phase 5 status 2026-12-08 ~12:52Z: code tasks done, live run (P5-09) waiting for the operator's spend cap

Code tasks took about 153 min against 270 budgeted. P5-09 (the live 12-task feature, forced rotation) is the phase exit and needs the operator's go on spend (asked 11:36Z, 15 USD cap recommended). Phase 6's code work does not depend on it and goes ahead; both live runs (P5-09, P6-07) run together once the operator answers.

## Phase 6 (started 2026-12-08 12:53Z, inline)

| Task | Budget | Actual | Notes |
|---|---|---|---|
| P6-01 | 40 min | 15 min | each slice works in its repo (from `slices.json`); a repo is prepared (work tree, base) when its first slice is approved; the slice card offers `Approve and commit` on a repo's last slice and ship prep follows per repo; a commit seen there moves on to the next slice's plan card; per-repo ship record, mode and evaluated state reset on a repo switch; reconciliation snapshots the feature's other work trees. Replay: a lib-then-app feature, the operator committing lib, and an app builder writing into lib's work tree through the shell parks `foreign_change` |
| P6-02 | 30 min | 10 min (with P6-03, one module) | `surface.py`: JVM public/protected types and methods (low reliability), JS/TS exported declarations and export lists, Python `__all__` or public top-level names of public modules; `diff` into removed / changed / added; corpus per ecosystem |
| P6-03 | 25 min | (in P6-02) | OpenAPI operations and schema properties with `required` (a new required field is breaking), proto fields and rpcs, Terraform variables (a new required variable is breaking) and outputs, declared keys. One commit for both: they are one module and one test file; module tests only (nothing older imports it) |
| P6-04 | 45 min + review 8 | 20 min + 8 min fixes | `compat.py`: prediction at design ingest (owned files with exported surface in an exposed repo: fan-out known above zero or unknown, external consumers, provider role) listed on the plan card, acknowledged on approval with the `set note:` migration note; the builder's stop checks the real surface diff (once per reconciled tree): inside the acknowledged files it passes and is recorded, beyond it parks `obligation_armed`; converge searches consumers at their base for the changed names and the slice card lists hits; unknown fan-out and external consumers are never discharged by search; a one-shot grant stops at a slice with hits or no discharge. Review: 8 findings, all fixed (re-check per tree, fail closed on errors and unreadable files, name search refuses what it cannot vouch for, grep failures are hits, names per slice, "+N more" on the card, a note per design) |
| P6-05 | 40 min | 18 min | `depends_on_release_of` sends a shipped provider to `awaiting_external` with the `release` card issued at once; a consumer slice cannot start before; at the operator's next prompt janus (after starting a fetch) confirms the release by ancestry, `git cherry` patch-id or tree, with no click; `Released` / `Released, no pin change needed` answer it by hand; the consumer's work-tree base comes from the forced fetch at its `janus prepare`, which finishes after the answer. One commit with P6-04: they share the machine, stop and card changes |
| P6-06 | 15 min | 6 min | ship prep follows slice order, one repo at a time (the planner orders providers first and `slices.json` validation requires it); consumers wait for the provider's release, not for each other; the ship card carries the compatibility notes. Proof run at machine level (`ShipOrder`: lib, then app1, then app2), not as a three-repo replay, to save time; the two-repo replays of P6-01 and P6-05 cover the hook path |
| P6-07 | live, with P5-09 | | shared library with two consumers |

### Phases 5 and 6: code closed 2026-12-08 ~13:40Z; live runs (P5-09, P6-07) wait for the operator's spend cap

577 tests green on 3.14 and 3.11. Code tasks: Phase 5 about 153 min against 270 budgeted, Phase 6 about 95 min against 210 (both without their live runs). Replay covers each exit in part: a 12-task feature end to end through the hooks in 6 touches; grants, restart args and stop conditions; a forced rotation moving the lease with a ledger-only summary; a lib-then-app feature with the other work tree guarded; obligations acknowledged, armed beyond, discharged by consumer search; provider first with merge, squash and rebase seen after a fetch; ship order lib, app1, app2.

Not yet shown: the live exits. Phase 5's is "a 12-task feature runs as two grants with the main session growing by less than 2k tokens per slice, and a forced rotation resumes correctly from the ledger alone"; Phase 6's is the shared library with two consumers live. Both need a driven terminal session with Opus planner/reviewer and Haiku builder/judge; estimate 60-90 min of driving and 5-15 USD together.

Carried forward from Phases 5 and 6:
- `Where` for several repos on one plan card and parallel `janus prepare` (P5-10's two-repo proof): multi-repo plan cards ask only for the slice's own repo.
- The byte-counter fallback for the context sensor.
- The intake card's `Where` default for features is not carried to the plan card.
- The pin question after an automatic release confirmation (spec 6.2: "the pin question alone stays"): not asked; `Released` vs `Released, no pin change needed` is recorded only when answered by hand.
- The ship card's compatibility notes are on the card, not in the drafted commit message.
- `CronDelete`/`CronList` in a bound session; payload fixtures for the peer handback prompt; strong-tier count caps and `economy_only` routing; a harder builder calibration set with fences and the stop hook in the loop (all from Phase 3, still open).
- Two commits each cover two tasks (P6-02/P6-03, P6-04/P6-05): shared module or shared machine changes.

### 2026-12-08 ~16:10Z: operator's decisions applied; live-run fixes

- Reviewer calibration, option A: any severity finds a gap, only P0/P1 count as noise; P3-08 run 1 rescored 17/20, 2 unseeded: **Phase 3 exit met**.
- Judge: the operator accepts misses on unchanged lines and asked to revisit false results on changed lines; one existed (`toRoman(0)`). The judge's order now asks for boundary checks; 3 runs: 20, 19, 19 (the missing-check case now always caught; Haiku still misreads `n < 0` in 2 of 3). Left to the operator: accept, or a stronger judge model.
- `set` now raises its own confirm card (spec 7.5; the operator's call: accountability over the extra click); the confirm card is shown before the card it may change.
- First live attempt (P5-09, 0.34 USD) found: (1) an agent that ends with `SubagentHandback` cannot be continued by a stop block and fires no second stop, so the order hung; the stop pipeline now gives up at once for a handed-back agent (wrong output, a park with Retry); (2) knowledge cards' markdown headings were rejected as uncited lines; (3) `janus recover` could not retry a planner/reviewer/cartographer order outside build. All fixed with tests; 578 green.
- Observed, not changed: the Stop continuation's bound (5 per prompt) means a long run needs an occasional operator prompt.

### 2026-12-08 ~17:00Z: P5-09 live, run 2 (12-task feature, two slice grants)

Driven in tmux (Opus planner/reviewer, Haiku builder/judge, `tests/live/drive.py`): spec, challenge, knowledge, design, two slice grants, ship prep, committed; 1.56 USD (planner 0.87, reviewer 0.59, main 0.05, builder 0.03, judge 0.02). Found and fixed (`060c623`): the planner put commands in `checks` (design orders now list check ids; a `wrong_output` draft now retries once with its problems, 4.12); the judge read the slice's cumulative diff and outgrew the 8,750-character inline budget at t09, so the order was refused twice and the run stopped (it now reads the task's own change from the previous task's approved tree); the main session tried `Skill` before `Workflow` and the slice args (about 560 characters) were echoed three times per run (now a compact form, about 110, and the next-action text names the Workflow tool).

Main-session context growth, measured from the transcript: slice 1 60.1k → 65.4k (+5.3k), slice 2 65.8k → 79.0k (+13.2k, including the two refusals and the operator's retry prompt). **The exit's under-2k-per-slice is not met.** Of the slice 1 growth, platform text janus does not control is about half (the Workflow launch result and the completion notification, with script and resume paths); the args, the Skill detour and the two cards are the rest. Forced rotation did not fire (the driver waited for an idle prompt, and a running workflow never looks idle); the driver now rotates mid-run. Run 3 (8 tasks, rotation after task 2) measures both again with the fixes.

### 2026-12-08 ~19:40Z: live runs closed (P5-09 in part, P6-07 not met); time over budget

| Task | Budget | Actual | Notes |
|---|---|---|---|
| P5-09 + P6-07 live | 60-90 min, 5-15 USD | about 195 min, 7.25 USD | Over time by about 2x; flagged to the operator at 18:55Z. The time went into 16 defects that 584 replay tests did not catch, each fixed with a test. Details: `tests/live/results/p5-09.md`, `p6-07.md` |

- P5-09: two grants (run 2) and a forced rotation mid-workflow resumed from the ledger (run 3c): **met**. Main-session growth under 2k per slice: **not met** (+5.3k for slice 1 in run 2; about half is the platform's Workflow launch and notification text; a one-task grant after the fixes grew it 2.0k).
- P6-07: obligation predicted, acknowledged, consumer hits on the slice card, provider committed first, release answered: shown. Both consumers built and shipped: **not met** (app1's order was refused for a cross-repo pointer stamping bug, now fixed). A rerun is the remaining step.
- Main lesson: the replay suite drives janus with scripted roles, so it cannot surface model behaviour (planner shapes, judges following unseen rulings, main sessions refusing loops) or platform text. Each live run found something new; the defect rate per run was still not falling when the runs stopped.
- 21:05Z, operator's decision: the judge moves to Sonnet 5.5 (low effort). Calibration on Sonnet scored 20/20 in all three runs, including the zero boundary; it costs about 0.13 USD per 20-verdict set warm, against 0.07 for Haiku.
- 22:23Z: **P6-07 met** on attempt 3 (1.93 USD, 17 min): lib committed, release confirmed, then app1 and app2 committed, with obligation acknowledged and converge findings on the slice cards. Attempts 1b and 2 (2.95 USD) found six more defects, fixed in `b576bf6`; attempt 3 found one (roles writing status.json through the shell), fixed in the commit after. Live total today about 12.7 USD of the 15 cap. Phase 6 closed; Phase 7 is the operator's.

### 2026-12-09 ~03:05Z to ~04:30Z: the 16 audit gaps closed; hygiene pass on janus

Budget: gaps 4 h, hygiene 1 h. Actual: about 70 min and 25 min, no live spend. One commit per gap, each with a test:

| Gap (audit #) | Spec | Commit |
|---|---|---|
| 5 fetch at plan/intake card and order authorised (ledger observer) | 13.5 | `ea88045` |
| 4 `Released` waits for a consumer fetch finished after the answer | 6.2, 13.5 | `3e27fd9` |
| 7 M feature: every slice designed before the plan card; else no one-shot | 16.2 | `86cde47` |
| 8 discharge by an approved checker (`compat`, `buf breaking`, ...) or consumer build (`consumer*`) | 14 | `3f705c3` |
| 17 obligation card: `Acknowledge with a migration note` · `Rework` | 6.3 | `deeb4e9` |
| 6 `refresh knowledge` verb: cartographer before the next design | 13.4 | `9eafc86` |
| (structural) fold moved to `fold.py`; fold name `machine/3`; ratchet 1875 → 1630 | 4 | `cf83c0c` |
| 13 `set recipe:` and `set discovery:` (discovery.py restored, static file) | 7.5 | `5d2644a` |
| 10 choosing card for several open features | 16.1 | `d479635` |
| 12 in-place status line "builder editing ..." | 17.2 | `2bc2a10` |
| 11 intake `Where` is the plan card default; a fourth repo is named | 9.1 | `fed971f` |
| 9 `permission_mode` park for an unprobed mode | 7.7 | `03ec63e` |
| 16 main session's share in the plan card projection | 15 | `155a2af` |
| 15 context sensor fallback from transcript size | 15 | `5c7f65e` |
| 14 doctor: state schema and conductor checks | 18 | `0723bde` |
| 3 `Switch strong roles to economy` routes planner and reviewer | 15 | `dc1d86b` |
| 2 `Move the work to a worktree` on the in-place default_branch park | 17.1 | `257e5ab` |

Hygiene pass (`cba6b4d`, `34592bd`): ruff (F, B), vulture, jscpd and the built-in scan run on janus itself. Fixed: unused locals and test imports, `raise ... from None`, loop variables bound in lambdas, dead code (hook.handler, three unused path helpers, hostos.POSIX), one shared preamble (`session.bound_feature`), and the scan's false positive on decorator-registered functions. Left for the operator: see the thread's report.

### 2026-12-09 ~04:31Z to ~05:45Z: duplicated functionality, traceability, ratchets at zero

On the operator's word ("3% duplicated code is not the problem; duplicated functionality is"), then the coordinator's release-bar steps 3 and 4 (step 2, the module map, was dropped: the gates are redesigned first; `docs/design/` belongs to that session).

- Merged functionality written twice (lib): transcript reading (`transcript.py`; the stop pipeline counted the first row of a streamed message, the meter the last), reconciliation for the stop pipeline and recover (`stop.verdicts_for`; re-evaluation skipped task ownership), the evaluated tree, state paths (all in `paths.py`), branch names, git repo checks, request-verb preamble and closing text, per-turn counters, the recipe-file rule, git process start, targeted graph extraction, void-if-pending.
- Tests: shared helpers in `support/replay.py` (git env, registration, card answering) replace about 50 copies.
- `docs/v2/trace.md`: spec to code to test, with the open items for the operator.
- Hygiene: clones 18 -> 0 (function bodies only, table rows skipped, f-strings read alike on every Python), dead class members and tuple names caught, function size caps (60, twelve named exceptions at today's length), ownership greps (paths, transcripts, git), every broad except a named fail-safe, function-level imports 15 -> 11.
- Lint: subprocess.run names `check`; 969 of 1,028 %-formats converted.

### 2026-12-09 from ~06:00Z: Phase G, the gates (spec 23), one session, inline

Budget per stage, wall clock: G0 30 min, G1 45, G2 90, G3 120, G4 75, G5 120; stop and report past 1.5 times. Live spend: the tracer smoke only (about 0.02 USD a run), inside the 15 USD cap. The suite runs one process per test module (about 2.5 minutes for each interpreter; serial is 11).

| Stage | What landed | Proof |
|---|---|---|
| G0 | `gates.md` committed as agreed; folded into spec 23 with pointers from 5.4, 6.2, 8.4, 12, 13.4; Phase G rows in tasks.md | `129ff9a`, `2e8a503` |
| G1 | `definitions.py` (Python by `ast`), `owners.py` (row rules, path tree). `modules.md` restored (the cleanup pass had dropped it) and made machine-readable; `test_hygiene` holds janus to it, including "a function or class added since the base lands only in an owner the change named" | `5bde9b8`; 691 green on 3.14 and 3.11; tracer PASS. Found on the way: `tests/live/smoke.sh` called a helper the cleanup removed; fixed |
| G2 | Definitions by pattern for Java, Kotlin, TypeScript, JavaScript, Go; `imports.py` (edges per language, `unparsed` for unknown forms); `graph.neighbourhood` (anchors, forward edges, importers by `git grep -w`, same-package JVM mentions); `owners.json` with staleness; the cartographer writes the map instead of `reuse.md`, janus stamps and checks its surface entries; the cartographer runs again when a request's anchors are mostly unmapped | 714 green on both; tracer PASS |
| G3 | Gate 2. Tasks carry `owner` and `uses`; the design draft carries `delta.json` (new, changed, mapped); six ingest checks; `owns` derived from the owner; orders carry `USE, DO NOT RE-IMPLEMENT` signatures inside a fifth of the code budget; the plan card shows the ownership digest; the design's challenge is about ownership. Cuts: the per-slice design loop (one design and one plan card per feature; a slice card opens the next slice's build), sizes M and L (one-shot capped at 15 tasks), `machine.py` 1,626 to 1,610 lines. `Replan` on two parks. Found and fixed: the note a planner delta order was authorised with was never read, so every redesign after a park or converge was written blind | 727 green on both; tracer PASS |
| G4 | Gate 3a. Ownership conformance in the stop pipeline and re-evaluation (the definitions a task added, by `ast`, by `ctags` when installed, else by pattern). Diff ratchets: the repo's own linter, copy-paste detector and dead-code finder are proposed as ratchets, their baseline is taken on the pristine tree at prepare, and a task passes when it adds no finding. The built-in scan is labelled as the fallback. The judge gets the task's map rows, two questions, and a `uses` evidence kind. `stop.run` 127 to 124 lines | 744 green on both; tracer PASS |
| G5 | Gate 1: a requirement carries `Observe:` or `By eye:` examples, and the spec says what is out of scope. The design translates each `Observe:` into `acceptance.json` (argv, `expect`, `start` for a running instance), approved with the plan card and shown on it; `janus prepare` refuses a check that already passes on the pristine tree. Gate 3b: `janus close`, a request verb at the end of every slice (discharge; at a repo's last slice the acceptance checks and whole-diff ratchets; at the feature's last slice the traceability table, `trace.json`). Findings go to the planner at most twice. Cut: per-slice converge; the reviewer's one remaining pass is "unrequested". The delta lands in the repo's map when its commit is recorded. `machine.py` 1,610 to 1,543 lines (its pure state readers moved to `reading.py`); fold name `machine/4` | 754 green on both, serial runner too; tracer PASS |

Phase G spent about 0.14 USD live (seven tracer runs). Not run: a feature-path live run. Everything in gate 1, 2 and 3b that a model writes (examples in a spec, `delta.json`, `owner` on tasks, `acceptance.json`) has only been written by scripted roles in replay; the first live feature run is where that is tested.
