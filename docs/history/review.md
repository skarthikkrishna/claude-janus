> Historical. Describes the build, not the current behavior.

# Janus v2 — adversarial review of the spec and task list

Date: 2026-12-06. Reviewed: revision 1 of [spec.md](spec.md) and [tasks.md](tasks.md). Both files are now at revision 2, which is what this record produced.

The amendment ids this record cites (once `AM<n>`) are now the decision ids `D<n>` of spec section 2, same numbers; all were accepted by the operator on 2026-12-06.

## How it was run

Four fresh agents, in parallel, each given the files and a lens, none given the author's reasoning:

| Reviewer | Lens | Findings |
|---|---|---|
| E | Enforcement and state integrity: fail-closed, approvals, the ledger, orders, reconciliation, zero footprint | 15 |
| O | The operator and the weak model, walked end to end on three runs (one-file fix on first use; 12 tasks with a scope change, a hand edit and a walk-away; 60 tasks across four repos) | 15, plus a needs table |
| B | Buildability and coverage of the task list | 18 |
| D | Platform claims checked against the Claude Code documentation | 13 topics |

Reviewer D read the documentation through a page extractor, so its quotes are close to the pages, not guaranteed verbatim, and several long pages were read only in part. Its results are tagged [docs] in the spec and anything code depends on is re-confirmed by a probe or a live tracer.

No reviewer ran janus, a nested session, or any command that changes a repository.

## Verdict on revision 1

It would not have worked. The four reviews agree on the shape of the failure:

- **It could not start.** The shim's fast path exited before the handler that creates the first lease could run (E1, O1).
- **Four of five roles could not follow the protocol.** They were given read-only tools and told to run a command and write a file (O4).
- **"Fail closed by construction" was false in three places:** a gate could pass on a question the hook never verified (E5); a resumed session was silently unenforced because its lease had been released at session end (E7); the model could unbind itself (E6).
- **Guards raced.** The lock covered the append, not the decision before it (E2).
- **Ordinary builder behaviour broke zero footprint.** A shell command with no `cd` ran in the main checkout, and the design reported the result as the operator's doing (E3). A push was auto-approved and undetectable (E13).
- **The state table had dead ends:** no diff gate on the small path (O5, E10, B1), `awaiting_external` with no exit (O3), a converge loop with no legal edge (E10), a grant that could not resume (E9, O8).
- **Touch counts were 1.5 to 3 times the plan's targets** (O11): 9 to an approved diff on first use against 3; about 26 on the 12-task run against 12–15; about 61 on the 60-task run against 35–40.
- **The task list was not buildable in the order given**, was not a walking skeleton, and under-counted Phase 1 by more than half (B4, B5, B11).

What held: the card channel against sub-agents and task notifications; append atomicity; worktree creation and provisioning by copy; context isolation between builder, judge and converge; the meter and budget design; the readers' "expectation or `unparsed`" rule.

## What was done with each finding

"Accepted" means revision 2 contains the fix. Section numbers are revision 2's.

### Enforcement (E)

| # | Finding | Disposition |
|---|---|---|
| E1 | Shim fast path makes binding impossible; unbound rule dropped when nothing is bound | Accepted. Shim always reads stdin and passes `/janus`, request verbs and state-home mentions (7.1). Binding moved to `UserPromptSubmit` (16.1). |
| E2 | Lock covers the append, not the decision | Accepted. `transact(guard)` is the only way to append (5.3); release and card capture run inside it. |
| E3 | Agent shell directory unset; main-checkout writes waved through | Accepted with a different fix. Builder shell must start with `cd '<worktree>' && ` (D13). Main-checkout fingerprint now includes ignored paths and a change must be acknowledged on the next card. The reviewer's "full inventory per task" was not adopted: hashing every ignored file per task is too slow; the residual gap is stated in 11 and 21. |
| E4 | CLI cannot identify its caller; refusal output goes to the wrong agent | Accepted. Refusal is a `PreToolUse` deny, so the CLI is reached only by the holder; verbs carry the feature (8.2, 16.1). Probe 0.18 added. |
| E5 | A gate can pass on an unverified question; late transcript row counts as operator | Accepted. `card_shown` record keyed by `tool_use_id` is required at capture (7.3, 9.2). An absent row means "not operator" (7.4). |
| E6 | Model can run `leave` or `recover` | Accepted. Both raise cards; `leave` refused while an order is out; "live" defined (3, 7.6, 8.2). |
| E7 | `SessionEnd` releasing the lease unenforces a resumed session | Accepted. Leases are never released at session end; detached leases deny everything; heartbeats are per session (5.5, 7.2, 16.1). |
| E8 | Crash in the stop pipeline destroys finished work; failed attempts unmetered; order file before event | Accepted. Pipeline is resumable, spend is step 1, events precede side files, `recover` offers to finish (8.2, 8.4, 5.3). |
| E9 | Grant driver cannot resume or run a later attempt | Accepted. The script derives nothing; args are issued tokens rebuilt from the ledger (16.2). |
| E10 | Table holes: converge loop, unnamed options, no changes-requested rows, no small-path gate | Accepted. Tables 6.1–6.3 are one row per (stage, cause); delta designs always get a card. |
| E11 | Per-task test lock lets a later task weaken earlier tests | Accepted. Feature-wide lock; reopening a locked test is a line on the plan card (5.4, 11). |
| E12 | Detached checks separate evidence from tree | Accepted. `check_run` carries the tree; the next stop requires equality (8.4). |
| E13 | Push auto-approved and undetected | Accepted. Word list denied; ref digest across all namespaces and config hash compared; a new remote-tracking ref parks as irreversible (D13, 11). |
| E14 | Snapshot before checks; loose objects pruned by gc; stash rule contradicts D9 | Accepted. Re-snapshot after checks; snapshot objects under the state home (D15); stash no longer a hard failure. |
| E15 | Readers quarantining a line in flight; cards exceeding the tool's option limit; irreversible items behind "accept all" | Accepted (5.3, 9.1, 10). |

### Operator and weak model (O)

| # | Finding | Disposition |
|---|---|---|
| O1 | First bind impossible | Accepted; same as E1. |
| O2 | No channel for operator-supplied values; registration not in the machine | Accepted. `register` card and the `set` verb (5.1, 7.5). |
| O3 | `awaiting_external` dead end; one state cannot express provider-first | Accepted. Slices are per repo, ship record per repo, lazy worktrees so a consumer starts from a base that contains the release (5.2, 5.4, 6.2). |
| O4 | Read-only roles cannot follow the protocol | Accepted (D12, 8.5). |
| O5 | Small path under-specified | Accepted (6.1). Size is chosen on the intake card (D16), which departs from the plan's "computed size". |
| O6 | Scope change has no semantics | Accepted for the verb (`scope_changed`, 7.5). **Partly rejected:** the reviewer's "offer a scope card on every free-text prompt" would nag. Instead the status line always shows the verb, and the main session is told to point at it. That remains prose and is listed as a risk. |
| O7 | Hand edit of an approved artifact is invisible | Accepted. Hash check at every release and at converge; `artifact_edited` park (8.2, 9.3). |
| O8 | Grant cannot resume; conductor has no deterministic keep-going; workflow wake unprobed | Accepted. Args from the ledger; `Stop` continues whenever `next` is the main session's job; wake added to probe 0.8 (7.2, 16.2, 19). |
| O9 | Planner cannot author blob shas; pointers drift by construction | Accepted. Hook stamps; late pointers (5.4). |
| O10 | Ways out of a stuck state not enumerated; timeout both pending and parked | Accepted. Table 6.3; unanswered cards wait and do not loop. Relay failure removed by replacing card content in the hook (9.2). |
| O11 | Touch targets missed; one-shot absent | Accepted (D19, 16.2). Paper recount in 21 is an estimate; P5-08 asserts it in replay. |
| O12 | Compatibility arms per task mid-grant | Accepted. Predict at design, acknowledge on the plan card, park only beyond what was acknowledged (14). |
| O13 | Cards assume more than the tool offers | Accepted. Limits in 9.1, tested. |
| O14 | Judge and builder contracts collide on the test lock; verdict has no schema | Accepted (D14, 8.3). |
| O15 | Preset, delegation, slice count, `needs_decision` routing, cartographer trigger, environment capture | Accepted (9.1, 5.4, 10, 13.4, 12). |

### Buildability (B)

| # | Finding | Disposition |
|---|---|---|
| B1 | Small path leans on unspecified, untasked behaviour | Accepted. Spec 6.1; tasks P1-09, P1-20. |
| B2 | `fresh()` used in Phase 1, built in Phase 4 | Accepted. Graph-less body in P1-16 behind the same interface. |
| B3 | Fixtures cannot come from `scratch/` | **Premise wrong, fix accepted.** The evidence exists in the `janus-v2` worktree, not this one. It is still the wrong source for the events Phase 1 needs, so P0-04 captures a fresh baseline and imports the old set as a labelled extra. |
| B4 | Phase 1 not in buildable order | Accepted. Reordered; reconcile split into pure functions and wiring. |
| B5 | Phase 1 is not a walking skeleton | Accepted. Live tracers P1-T1 and P1-T2. |
| B6 | Replay misses the platform side of the hook boundary | Accepted. Replay goes through the shim; conformance test; smoke script after every phase (spec 20). |
| B7 | Phase 0 split defers probes that change earlier code | Accepted. 0.8, 0.17 moved into the blocking headless batch; 0.3 and 0.4 gathered in the one operator sitting; 0.13 asked for at once; 0.1 made soft. |
| B8 | Ship prep and abandon only in Phase 6 | Accepted. P1-21 (small path), P5-08 (feature path). |
| B9 | Doctor half-tasked and moved without an amendment | Accepted (D18; staged across P1-03, P1-22, P2-08, P3-06, P7-04). |
| B10 | "No" side of blocking forks has no tasks | Accepted. P1-23, activated per fork by P0-09. |
| B11 | Sizes do not add up | Accepted. Totals restated (D17); oversized tasks split. The reviewer's alternative of cutting Phase 1 scope was partly taken: takeover, test lock, hand-edit card and missing-repo handling moved to later phases. |
| B12 | Park and takeover relied on before they exist | Accepted. Minimal park in P1-05; takeover in P5-07. |
| B13 | Proofs labelled replay that need a model or the platform | Accepted. P3-09, P6-07 live; `slice.js` test under `node`; meter proof depends on a recorded run; Phase 4 exempted explicitly. |
| B14 | Phase 0 order and labelling | Accepted. Decisions first; nested runs are `A+O`. |
| B15 | macOS and Python 3.9 coverage unreachable | Accepted as tasks P0-08 and P1-25; the Phase 1 exit is no longer waivable in a proof. Whether a Mac exists is the operator's to say. |
| B16 | Operator touches spread thin | Accepted. Four sittings. |
| B17 | Phase 4 fixture has no task; expectation written after the readers | Accepted. P4-01, P4-02 first. |
| B18 | Vacuous or underspecified proofs | Accepted: latency as a reported median with a ceiling, sizes in characters, `test_roots` in the schema, draft schemas tasked. |

### Platform facts (D)

| Topic | Result | Effect on the spec |
|---|---|---|
| Hook timeout | Default 600 s for command hooks, settable per hook; no documented maximum; a timed-out hook lets the action proceed | Checks run in the handler with their own deadline; detached form kept only for longer checks (8.4). |
| `onFailure: "block"` | Exists from 2.1.295; "cannot start" counts as failure; no effect on `Stop` and `SubagentStop` | 7.1 corrected; probe 0.5 reduced to a confirmation. |
| `updatedInput` | Documented, replaces the whole input; documented for `AskUserQuestion` with allow | Card content is replaced by the hook (9.2); D3 reworded. |
| Hook allow | Skips the prompt, except for things no mode auto-approves; no effect in plan mode | 7.7; plan mode refused in bound sessions. |
| Hook deny per permission mode | Not documented | Probe 0.1 stays. |
| `SubagentStop` | Block continues the agent with the reason; carries the four fields; also fires for internal agents; last message is not the report after a hand-back | 7.2 ignores non-janus agents; D6 confirmed. |
| `UserPromptSubmit` | Fires for scheduled tasks, loop iterations, background reports, cross-session messages; no origin field; receives a typed `/skill` line; block shows reason and can suppress the original prompt | 7.4 hardened; binding on `/janus`; `suppressOriginalPrompt` on read-only verbs. |
| `AskUserQuestion` | Not available to sub-agents; never auto-approved; a timeout setting exists that submits selections and tells the model to proceed | New rule in 9.2 and a doctor check; cards withheld while the setting is on and unproven. |
| Agent frontmatter | `tools`, `model`, `effort`, `maxTurns`, `omitClaudeMd` exist; `permissionMode` and `hooks` ignored for plugin agents | 8.5. |
| Plugins | `workflows/` and `bin/` supported; data directory removed on uninstall; two enabled plugins of one name lose one set of hooks | 5.5 keeps nothing durable in the data directory; doctor check; D10's reason strengthened. |
| `SessionEnd` | 1.5 s budget that plugin hooks cannot raise | Nothing depends on it (7.2). |
| Session ending by hook | A `continue: false` output is documented as stopping processing; scope unclear | Noted in 21; nothing relies on it. |
| Workflow `agent()` options | Only `schema`, `label`, `stallMs`, `model` documented | `agentType` and `effort` were probed during planning and are tagged so. |

## What the review did not cover

- Nothing was executed. Every finding is a paper finding against a paper design.
- Revision 2 has not itself been reviewed. The fixes are the author's; some will have introduced their own problems, most likely in the interaction between one-shot grants, compatibility prediction and the per-repo ship record, which is new and untested by any reviewer.
- The graph, readers and freshness sections drew almost no findings. That is more likely because no lens targeted them than because they are sound.
- Token and cost figures were not re-derived.

---

# Review of revision 3

Date: 2026-12-06. Reviewed: revision 3 of spec.md, tasks.md and plan.md, which fold in the operator's four design-changing answers (fetch, never on the default branch / in-place, commit on request, Opus conductor). All three files now include the fixes below.

## How it was run

One fresh agent, given the files, the diff and the four answers, but not the author's reasoning. Its lenses, in priority order: the state machine after the change; fail-closed and zero-footprint claims under fetch, commit and in-place work; in-place attribution walked through a realistic operator session; freshness and the graph under background fetching (barely covered in the first review); the cost arithmetic; buildability; consistency across the three files. It was read-only. It checked git behaviour in throwaway repositories on git 2.55, and the findings below say where.

## Verdict on revision 3 as first drafted

Two blockers, both in in-place mode. The design called rollback "always recoverable", but the builder's own shell could still revert or delete the operator's files, and the small-path rule `owns: ["."]` made every operator edit part of the change. The fetch design held up mechanically once one flag was added. The release flow had a dead end for squash merges. Two existing rules (the ref digest and push detection) would have parked on ordinary operator activity. The cost arithmetic was right; the rotation threshold drawn from it was not.

## What was done with each finding

All 17 findings were accepted. Section numbers are the spec's.

| # | Severity | Finding | Disposition |
|---|---|---|---|
| R1 | blocker | In place, the builder's shell can run `git checkout --`, `git clean`, `rm`, and similar commands in the operator's checkout. The "revert these" block invites it to. | Accepted. Outside-ownership changes are never handed to the builder in place; the operator decides on the `in_place_foreign` card. An extra deny list applies in place (8.5). A `rollback_point` is taken at every in-place release (11). Residual: ignored files are in no snapshot (21). |
| R2 | blocker | S task `owns: ["."]` in place absorbs operator edits into caps, diff, staging and rollback. `changed_since_evaluation` has no "mine" option. | Accepted. In place, ownership is the paths the builder wrote, recorded by `PreToolUse`, plus files named under `created:` in its status note (11). `They are mine: leave them out` added (6.3). |
| R3 | major | The ref digest over all branches, `refs/stash` and the whole config parks on the operator's commits, stashes, new branches and editor config keys. Several reconcile verdicts had no park row. | Accepted. The digest covers only the feature's refs and the `branch.<feature>.*` / `remote.*` config keys. Everything else becomes `main_checkout_changed`. `head_moved`, `outside_ownership`, `test_edited` and `foreign_change` rows added to 6.3. |
| R4 | major | Push detection parks when the operator pushes a shipped provider branch to release it, and when colleagues push to an in-place pull-request branch. | Accepted. Push checks run only in worktree mode and only while the repo's ship record is `none` (11). |
| R5 | major | Release by ancestry misses squash and rebase merges, and the `release` card was issued only after ancestry fired (a dead end). The wait-point rule contradicted the "fetch after the answer" guard, and rate limiting could block it. | Accepted. The card is issued on entering `awaiting_external`; ancestry, patch-id or a tree match answers it automatically. The `Released` wait point ignores the rate limit and needs a fetch that finished after the answer (6.2, 13.5). |
| R6 | major | Wait points, worktree creation and recipes would run in 15 s card hooks, so a timeout could lose the operator's answer. The deadline formula went negative. | Accepted. `PostToolUse` only records the answer. Slow work moves to the `janus prepare` request verb under the long `Bash` timeout, with repos fetched in parallel (17.3). Deadline is `max(timeout − 5 s, 0.7 × timeout)` (7.1). New `prepare` stage in 6.1. |
| R7 | major | A detached fetcher with inherited pipes would hold the hook open. | Accepted. Detached children get `/dev/null` stdio and `close_fds`, spawned through `gitx.py` (section 4). P1-08b now proves the starting hook returns in under 200 ms. |
| R8 | major | `setsid` and `GIT_TERMINAL_PROMPT=0` do not stop `GIT_ASKPASS`, `SSH_ASKPASS` or a credential manager's windows. | Accepted. All are disabled in the child environment, plus `BatchMode` when the repo sets no ssh command (section 4). |
| R9 | minor | **Checked by the reviewer:** the explicit refspec does not stop git's opportunistic update of other remote-tracking refs mapped by config; `--refmap=` does. The fetch's ref lock can collide with the operator's own pull. | Accepted. `--refmap=` added; the collision is documented (13.5). P1-08b tests a remapping refspec. |
| R10 | major | A killed commit can strand unstaged operator edits in a pre-commit cache. husky's `core.hooksPath` may not exist in a fresh worktree, so hooks would silently not run. | Accepted. In place, `Commit for me` is offered only when the checkout holds nothing but the change. A `rollback_point` is taken before committing; `SIGTERM` then 30 s grace; time box raised to 300 s (17.4). `core.hooksPath` is checked at prepare and by the doctor (17.3, 18). |
| R11 | major | "Upstream is the base ref" counts as the default branch, which catches `git switch -c fix origin/main`, the most common way to branch. | Accepted. Clause dropped; the card digest warns instead (17.1, 11, plan). |
| R12 | major | A background fetch between `fresh()` and release refuses the order. The overlay was anchored at the moving base, not the worktree's base. No overlay existed in place. Snapshots re-hashed the whole repo. | Accepted. A moved base no longer refuses a release; only a work-tree change does. The overlay is anchored at `base_commit` for worktree and in-place repos alike. The snapshot index is seeded from the real index (13.3, 11). |
| R13 | major | Rotation pays off above about 39k on a cold turn, not 80k. The conductor has no profile creator. `effort.level` on `Stop` was untagged. | Accepted. Rotation is suggested on cold gaps above about 60k (1.5× base); 150k is a hard guard only. The conductor's profile is created at bind. The `effort.level` source is tagged and added to probe 0.12 (15). |
| R14 | minor | Intake `Where` depended on a size answered on the same card. Truncated headers collide. | Accepted. `Where` is shown whenever the repo is eligible, with `Here` first, and the answer carries to the plan card. Headers are `Where N` (9.1). |
| R15 | minor | P2-12 needed the plan card from Phase 5; P1-08b's park options came too late; proofs were missing (R7, R9, squash merge); P2-09 contradicted P2-13; P2-12 was undersized. | Accepted. P2-12 covers the small path at 600 lines; new P5-10 covers the plan card. P1-08b carries its park options and the new proofs. P6-05 tests squash and rebase merges. P2-09 fixed. |
| R16 | minor | `default_branch` vs `in_place_moved` precedence, and what `Move the work to a worktree` does to the checkout. | Accepted. `default_branch` wins; janus leaves the checkout alone and prints the command (6.3). |
| R17 | minor | Stale text: U1–U10; the footprint point vs an in-place commit; the subprocess rule; the "network ≤10 s" claim vs commit hooks; `set message:`; one-shot offered for S; `ship` card `Park`; a branch checked out in a kept worktree. | Accepted, each fixed in place. |

## What the reviewer found sound

- The fetch flags on git 2.55: no `FETCH_HEAD`, no tags, exactly one ref with `--refmap=`; `origin/HEAD` untouched; the 2.29 floor is right.
- Ignoring other branches' remote-tracking refs (D21) is right in principle.
- Per-turn cost arithmetic and the monthly figure.
- Card limits on every new card.
- Commit-for-me never skips hooks, amends or sets signing, and checks the parent. One-shot grants never commit.
- `tomllib` and the 3.11 floor, consistently across the three files.

## Not covered

- Revision 3's fixes above are the author's and have not been reviewed again. The likeliest new faults are in `janus prepare` (a new stage between cards and build) and in ownership by recorded writes (builder shell output named in `created:`).
- Nothing was executed apart from the reviewer's git checks.
