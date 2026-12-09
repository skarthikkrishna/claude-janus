> Historical. Describes the build, not the current behavior.

# Janus v2: handoff, from the plan to P1-20

Written 2026-12-08 at the end of the session that built P1-01 to P1-20. It is for whoever takes over next (a Claude Project, or a fresh Claude Code session). It explains how the work got here and how to find your way around it. It does not repeat the plan, the spec or the task list: it tells you where to look in them and what happened that they don't say.

Everything is on branch `janus-v2`, checked out as the worktree `.claude/worktrees/janus-v2` of the `claude-janus` repository. The branch was cut from `main` at `c6d1ec7`. **Nothing has been pushed**, by the operator's instruction; all 69 commits on the branch are local. `main` still carries janus v1, which stays installed until v2 passes beta (Phase 7).

---

## 1. Read these, in this order

| # | File | What it gives you | How much to read |
|---|---|---|---|
| 1 | this file | how the pieces fit, what happened, what is next | all |
| 2 | `plan.md` | the needs (N1–N10, M1–M3), the operator's decisions (U1–U17), the architecture (section 4), the phases (section 7) | sections 1–4; skim 7 |
| 3 | `docs/v2/tasks.md` | the build order, one row per task, each with its proof; the progress lines at the top are the live record | the top 10 lines, then Phase 1 and the Phase 2 rows |
| 4 | `docs/v2/spec.md` | the detail: schemas (5), the state machine as tables (6), hooks (7), orders (8), cards (9), reconcile (11), checks (12), freshness and fetching (13), drivers (16), shipping (17) | look up sections as tasks name them; sections 6, 7, 9 and 17 are the ones Phase 1 lives in |
| 5 | `tests/probes/decisions.md` | the closed table of platform forks: what Phase 0 found about Claude Code and which side of each fork the design took | all; it is short and it explains several surprising rules in the code |
| 6 | `tests/probes/report.md` | the raw probe results behind decisions.md | only when a decision needs its evidence |
| 7 | `docs/v2/review.md` | the adversarial review of the plan's revision 3 (17 findings, all accepted) | optional, for why the spec says what it says |
| 8 | `tests/live/results/p1-t1.md`, `p1-t2.md` | what the two live tracer runs found | both; short |

Section numbers in the code and in tasks.md refer to the spec unless they say "plan".

---

## 2. How the work got here

Five Claude Code sessions, plus many short nested `claude -p` sessions started by them for probes and live runs (listed in section 12).

**Session 1, planning (2026-12-06, in a worktree since removed).** The operator asked for a ground-up rewrite of janus as a plugin that sits on Claude Code and helps active development. The requirements, in their words, became N1–N10 in plan.md section 1:
- scale to any feature size without context pollution;
- force constructive pushback and clarifying questions, offering options with a recommendation when the operator has no opinion;
- run development on a weak model under a cost cap;
- leave zero footprint in target repositories;
- handle several independent repositories, never a monorepo;
- track style, reuse and rules per repo;
- keep a dependency graph with fan-out, and keep shared code backward compatible;
- run evals;
- guard against operator fatigue.

What happened in session 1:
- The current v1 code was surveyed, and three existing frameworks were steelmanned for adoption. All three were rejected: plan section 2, "build, not adopt".
- A red team then reshaped the design. The main session became a dialogue shell. Hook processes became the only writers of state. Approvals became hook-authored question cards. Reconciliation moved to git tree hashes instead of parsing shell strings.
- The operator answered the first questions (U1–U10). The plan was written, and the first adversarial pass ran.
- A v1 bug was fixed along the way: SessionStart crashed on Linux. That fix is commit `1d36435` on this branch only; `main` does not have it.

**Session 2, amendments (2026-12-07 early).** The operator answered the plan's open questions (U11–U16):
- OpenAI is ignored for now.
- The conductor defaults to Opus 5.5 at medium effort.
- The base is the remote's default branch, and janus fetches it itself.
- Janus never works on the default branch.
- The operator commits, or asks janus to; janus never pushes.
- Single operator; Python 3.11 floor.

They accepted every amendment as fact (spec section 2, D1–D26) and set the platforms: WSL2 first, then macOS once something works, then raw Linux and native Windows when machines exist (U17). The planning worktree was folded into `janus-v2` and removed: the operator wants **one worktree per task**.

**Session 3, Phase 0 (2026-12-07).** The operator gave standing consent for nested probe runs, and the probe kit was built. The design rested on a number of facts about Claude Code that were "documented" or "assumed" but not tested; Phase 0 tested them on the terminal and desktop surfaces:
- The agent ran the terminal probes itself in tmux; the operator ran the desktop ones.
- The IDE run and a manual-mode desktop run were declined by the operator; those cells are marked "assumed".
- Two forks were the operator's call: keep **two drivers** (workflow and direct spawn) in case managed machines disable workflows, and **deny every platform workflow resume**, so grants restart from the ledger.

The results that changed the design are in section 6 below. Phase 0 closed at `4d0ff5a`.

**Session 4, Phase 1 (2026-12-07 to 08, this session).** The operator said "Start Phase 1" and then "Continue to P1-nn" one task at a time; every task is one local commit plus a tasks.md progress commit. They let the agent run both live tracers itself: "Yes, run it yourself" for P1-T1, and "Terminal, you drive it" for P1-T2. The session stopped after P1-20, at the operator's request, to write this handoff.

---

## 3. Working rules the operator has set

These are standing instructions. They are not written in the plan, and breaking them has cost time before.

- **No remote push** for this work. Commit locally, one commit per task plus the tasks.md update. Never open a pull request.
- **One worktree.** Work in `janus-v2`; never create a second worktree for the same task.
- **Task by task.** The operator says "Continue to P1-nn". Finish one task, show its proof, stop, and ask before starting the next.
- **Grill before locking a plan.** The operator expects clarifying questions on anything that is the operator's to decide, and substantive pushback rather than agreement; engage with their pushback instead of folding.
- **Terminal work: just do it.** "Anything to do with terminal, just do it yourself": terminal probes and tmux-driven interactive runs need no permission. Nested `claude -p` runs are covered by standing consent and must use `--setting-sources project --strict-mcp-config`, so the operator's own plugins don't load.
- **Hard design rules** (plan 4.1; these carried over from v1):
  - Enforce with hooks, not prose.
  - Near-zero idle tokens.
  - Only the operator can approve anything, and silence never approves.
  - Rigour is chosen per feature, through presets.
  - No persona agents.
- **Generic naming.** Nothing committed may name the operator's particular use cases; presets are `prototype`, `standard` and `strict`.
- **Python 3 standard library only, floor 3.11.** Everything is built and tested on WSL2.
- **Two budgets.** Model tokens and the operator's attention are both budgets; a feature is judged against both.
- **Large multi-agent runs** have hit the operator's 5-hour usage limit before; size them with that in mind.

---

## 4. The design in one page

Read plan section 4 for the real thing; this is the mental model you need to read the code.

- **The harness holds the plan; a model holds one step.** Each feature has an append-only ledger (`features/<slug>/ledger.jsonl` in the state home). Its state is a fold over the ledger's events, and every transition is a pure guard function run inside `transact()` under a file lock.
- **Only hooks write.** `hooks/hooks.json` sends every event to `hooks/shim.sh`. In an unbound session the shim exits in about 3.6 ms; in a bound one it runs `python3 -m janus.hook`. The `janus` command on PATH (`bin/janus`) never writes.
  - A few exact command lines are **request verbs**: `janus order`, `prepare`, `commit`, `ship`, `clean`, `leave`, `recover` and `restore`.
  - `PreToolUse(Bash)` does the work for a request verb and leaves a stamped output file; the CLI prints that file only if it is fresh.
  - If the hooks are dead, the CLI prints nothing useful and exits 3. That is "fail closed by construction" (spec 7.3).
- **Binding.** `/janus [text]` in `UserPromptSubmit` binds the session to a feature through a lease kept in the plugin data directory. Unbound sessions are untouched, except that nobody may write under the state home.
- **Main thread is a dialogue shell.** In a bound session the main thread may only:
  - run a `janus` verb;
  - spawn the authorised janus agent, with its token as the whole prompt;
  - call `AskUserQuestion` (the hook replaces the content with a janus card);
  - read the feature's state;
  - use host UI tools.

  Everything else is denied with the next legal action (spec 7.6; `mainguard.py`).
- **Cards are the only way a gate passes.**
  1. A gate appends `card_issued`.
  2. The main session calls `AskUserQuestion`. `PreToolUse` builds the card, records `card_shown` with its hash and the hashes of the artifacts it is about, and replaces the tool input. It returns `updatedInput` only, never `allow`: with `allow` the dialog is skipped.
  3. `PostToolUse` accepts the answer only when four things hold: a `card_shown` exists for that `tool_use_id`, the questions are byte-identical to the card, the artifacts are unchanged, and the value is one of the card's labels.

  Free text never approves (on a card with `Request changes`, it *is* the change request). No answer leaves the gate pending, and nothing re-asks until the operator sends a prompt.
- **Orders.** A role agent's only possible first action is `janus order <token>`. The hook checks that the token is the one authorised order, runs the freshness check and the never-on-default-branch check, then compiles the order (task text, the `cd '<worktree>' &&` rule, edit scope) into a file. A refusal is a deny, so the CLI is never reached.
- **Fences.** While an agent holds an order:
  - writes are allowed only in its worktree and draft directory;
  - every shell command must start with the `cd` prefix;
  - the words push, commit, gh, remote, fetch and pull are denied;
  - there is a turn cap.
- **Stop pipeline** (`SubagentStop`, spec 8.4), in order:
  1. record spend;
  2. read the agent's `status.json`;
  3. reconcile the worktree against the release snapshot, using git trees through janus's own index and object directory;
  4. run the approved checks;
  5. re-snapshot;
  6. advance.

  A first failure blocks the agent's stop once, with a 600-character excerpt; a second one parks. Every step is a ledger event, so a killed handler resumes from where it stopped.
- **Parks.** A park wraps a stage with a reason. Each reason has a fixed card (spec 6.3); `Abandon` is always offered.
- **Zero footprint.** The operator's main checkout must be byte-identical afterwards, apart from what spec section 3 allows: the feature branch ref, and the default branch's remote-tracking ref moved by a fetch. Worktrees live under the state home (`~/.janus/<workspace>/wt/<slug>/<repo>`). The replay harness checks this with a full inventory.

**The small path (S)** is what Phase 1 builds end to end:

`/janus <text>` → (first use on a machine: register card) → intake card `Small fix` → (first use of a repo: setup card for its checks) → `janus prepare <slug>` (fetch wait point, worktree, recipe, first check) → spawn `janus:builder` → stop pipeline → diff card → `ship_prep` → (P1-21) commit → `done`.

---

## 5. Code map

`lib/janus/`:

| Module | Role | Spec |
|---|---|---|
| `hostos.py`, `paths.py`, `store.py` | platform seam (locks, spawn, detach), every path, schema'd JSON and JSONL I/O | 4, 5, plan 4.16 |
| `ledger.py` | `transact(guard)`, fold, snapshot cache, torn-tail quarantine | 5.3 |
| `machine.py` | **the state machine**: fold, `TABLE` (table 6.1 as data), guards, park labels, cards as gates, `next_action()` | 6, 9 |
| `hook/__init__.py`, `hook/decision.py`, `hook/handlers.py` | hook entry, deadlines, fail-closed wrapper; how a decision is written per event; the default handler per event | 7 |
| `session.py` | binding, leases, liveness, the state-home write rule | 16.1, 5.5 |
| `intake.py` | registration, the intake card, feature creation, `set` routing, the change-note staging | 5.1, 5.2, 7.5, 16.1 |
| `prepare.py` | `janus prepare` (registration's `ls-remote` step; the fetch wait point and provisioning) | 17.3 |
| `workspace.py` | repo scan, remote and default-branch detection, the registration draft, `workspace.json` | 5.1 |
| `fetch.py` | the background fetcher and wait points | 13.5 |
| `gitx.py` | every git call: isolated env, snapshots into janus's own index and object dir, diffs, worktrees | 4, 11 |
| `provision.py` | worktree creation, recipe copy, setup check, `core.hooksPath` check, first check | 17.3 |
| `checks.py` | check definitions, proposal from manifests, hash-bound approval, the runner | 12 |
| `fresh.py` | the freshness gate (Phase 1 body: refs and snapshots, no graph yet) | 13.3 |
| `reconcile.py` | pure verdicts from two snapshots → park reasons | 11 |
| `orders.py` | tokens, release, compile, `status.json` | 8.1–8.3 |
| `fences.py` | what a role agent may do | 8.5 |
| `stop.py` | the builder's stop pipeline | 8.4 |
| `mainguard.py` | the main-thread allowlist and the three-denial park | 7.6 |
| `recover.py` | orphaned orders and the recover card | 8.2 |
| `cards.py` | card content per kind, show, capture, re-issue, artifact hashes | 9 |
| `render.py` | question building within the tool's limits, digests, the status line, surface detection | 9.1, 7.5 |
| `requests.py` | request-verb parsing and the stamped output file | D5 |
| `cli.py`, `doctor.py` | the read-only CLI; `janus doctor` | 7.3, 18 |

Also: `agents/builder.md` (the only role agent so far), `skills/janus/SKILL.md` (a **stub** until P1-22), `bin/janus`.

Tests (`tests/run.sh`; 292 green at P1-20):

| Layer | What it covers |
|---|---|
| `tests/unit/` | pure functions; `test_machine.py` has a 400-seed property test that every transition is a `TABLE` row, every row is reached, no gate passes without show and answer, and no two orders are live |
| `tests/replay/` | the scenario layer of spec 20. `tests/support/replay.py` builds payloads shaped like the captured fixtures, feeds them through `hooks/shim.sh` exactly as the platform would, and checks the main checkout's inventory. `FakeActor` acts like a model: asks the hook, does the effect only if allowed. `test_small_path.py` is the end-to-end small path |
| `tests/fixtures/payloads/2.1.332/` | real hook payloads captured in Phase 0 |
| `tests/golden/render/` | card renderings; `UPDATE_GOLDEN=1` rewrites them |
| `tests/live/` | `smoke.sh` (headless nested `claude -p`, binds and runs the builder for real) and `card_roundtrip.sh` (interactive, in tmux) |

---

## 6. What Phase 0 found that shapes the code

Full table in `tests/probes/decisions.md`. The ones you will meet in the code:

- **Card replacement:** `PreToolUse` returns `updatedInput` *without* `permissionDecision`. With `allow` the dialog is skipped and the answer comes back empty.
- **Dismissed cards:** a dismissed dialog fires no `PostToolUse` on the terminal. On desktop it fires one, with the value `[No preference]`. Both mean "no answer".
- **No prompt counts as operator-origin.** The transcript row is never present when `UserPromptSubmit` runs, and a scheduled prompt looks identical to a typed one. So no typed verb can approve anything, and staged values must be confirmed on a card.
- **Status lines:** `systemMessage` reaches the operator on the terminal only; on desktop nobody sees it. Status therefore also goes into card text and `janus status`. `render.surface()` picks the channel.
- **Host UI tools:** desktop calls `mcp__ccd_turn__update_plan` and `mcp__ccd_turn__wrap_up` every turn. Denying them would park a desktop session on `denials` at once, so they are allowed.
- **Deny holds in every mode:** a hook's deny (exit 2) holds in auto, acceptEdits, dontAsk and bypass modes. `onFailure: block` blocks a hook that crashes or times out.
- **Long stop hooks work:** a `SubagentStop` block continues the agent in context, and a 240 s hook was honoured. So checks run inside the hook, with time boxes up to 180 s.
- **Agent shells:** an agent's shell starts in the session's directory and `cd` does not persist between calls. Hence the `cd '<worktree>' &&` prefix rule.
- **Workflow resumes:** a resume arrives as `{scriptPath, resumeFromRunId, args}` and replays agents with no hooks. It is denied, and the grant restarts from the ledger.
- **Filesystem:** locks and atomic renames are sound on ext4. The 9p mount of `/mnt/c` lost about 3 of 4 concurrent appends, so a state home on a Windows drive is refused.
- **`/janus` binding:** the line arrives verbatim in `UserPromptSubmit` with or without a skill, so binding happens there with no model turn.

---

## 7. Phase 1, task by task

All on `janus-v2`, local. Commit is the task's own commit; each is followed by a `tasks.md` commit.

| Task | Commit | What it delivered | Worth knowing |
|---|---|---|---|
| P1-01 | `2b7a143` | paths, hostos, store | `JANUS_HOME` relocates the janus root; lock files in `local/locks/` |
| P1-02 | `03cc19b` | ledger | snapshot cache per feature, every 64 events |
| P1-03 | `332a44f` | shim, hook entry, hooks.json, first doctor checks | one `PreToolUse` entry at the 360 s Bash timeout serves every tool (splitting needs an unprobed negative matcher); per-tool handler deadlines inside |
| P1-04 | `8721ec4` | replay harness, footprint inventory, payload conformance | |
| P1-05 | `b4b344c` | `machine.py` for the S path, property test | |
| P1-06 | `a479f52` | binding, leases, rehydration stub, state-home rule | |
| P1-07 | `eccaab7` | CLI skeleton, request-verb plumbing, exit 3 when hooks are dead | the CLI finds plugin data under `~/.claude/plugins/data/janus-*` because the Bash tool has no `CLAUDE_PLUGIN_DATA` |
| P1-08 | `419bdfa` | `gitx.py` | snapshots keep janus's own index between calls, seeded once (re-seeding would re-hash every edited file) |
| P1-08b | `ca1156b` | background fetcher | fixed refspec, detached via `posix_spawn`, rate-limited |
| P1-09 | `5495932` | minimal workspace | |
| P1-10 | `778addc` | orders | |
| P1-11 | `f4e5560` | fences, `agents/builder.md` | |
| **P1-T1** | `65b5179` | **live tracer one passed** | found the lease collision across janus roots (fixed: leases record the state-home path); the plugin's `bin/` is on the agent's PATH |
| P1-12 | `f8e7f33` | `render.py` | |
| P1-13 | `7f09ebc` | cards | the card hash is recorded at `card_shown`, not `card_issued`, because content is built when shown |
| **P1-T2** | `2e15b5d` | **live card round-trip passed** (terminal, tmux) | the platform returns the tool input with `answers` and `annotations` added; capture compares only `questions` |
| P1-14 | `f646e33` | `checks.py` | argv only, `{slot}` from a strict charset, process group, 2 MB cap |
| P1-15 | `b65f84a` | worktree and recipe | `core.hooksPath` is checked after setup, since the recipe may create it |
| P1-16 | `8207e17` | `fresh()` | no network; the fetch age is reported, never a verdict alone |
| P1-17 | `e9dfa75` | `reconcile.py` | the "no re-hash" proof uses git's stat rule (`ls-files --debug`) |
| P1-18 | `7822493` | stop pipeline | live smoke re-run PASS |
| P1-19 | `a05fb06` | allowlist, denials park, turn cap, orphans and recover | the recover answer is recorded in `PostToolUse`; the work runs on the next `janus recover` |
| P1-20 | `8a02304` | the small path end to end | see below |

**P1-20, in more detail.** This is the latest and least reviewed work.

- **First `/janus` on a machine:** janus scans the session's folder and its parent and issues a register card in the *workspace* ledger (`ledger/` under the state home; cards before any feature live there).
  - If a repo's default branch is not in its local refs, the next action is `janus prepare` with no argument. That runs `ls-remote` once, then issues the card.
  - Keeping it there keeps network calls out of `UserPromptSubmit`.
- **`/janus <text>`** stages the text on an intake card.
- **`Small fix`** creates the feature:
  - the next id `fN`, and a slug from the text's first four words;
  - `feature.json`;
  - the synthesised S task (`owns: ["."]`, the repo's approved checks);
  - the session's lease moves to the new feature.
- **`janus prepare <slug>`**:
  1. Takes the base at a fetch wait point of at most 10 s. A stale result parks `fetch_stale`, which offers `Try again` or `Use the base fetched <age> ago`.
  2. Provisions the worktree, then records the repo in `feature.json`.
- **Over the S caps** (5 files, 150 lines) parks `resize`. The diff is kept as evaluated, and `Raise the cap for this change` goes to the diff card.
- **The diff card** shows files, line counts and the branch. Its artifact is the worktree's snapshot, so an edit between show and answer voids it.
- **`Request changes`:** typed text becomes the change note at once. A click waits for the operator's next prompt, which becomes the note. Attempt n+1's order carries it.
- **`set <field>: <value>` prompts** go to the card that consumes them:
  - registration fields to the register card;
  - `set repo:` to the intake card;
  - `set check:` to the setup card.

  That card is re-issued at a new epoch with the value shown.
- **Proof:** `tests/replay/test_small_path.py`.
  - First use shows exactly Register, Size, Setup and Diff: three operator touches plus the register and setup cards.
  - A second change in a set-up repo takes exactly three touches.
  - The footprint holds.
  - A 200-line diff parks `resize`.
  - Also covered: both kinds of `Request changes`, `set` staging, two repos needing `set repo:`, the `fetch_stale` path, and the `ls-remote` step.
- **Live smoke** PASS after P1-20.

**Choices made inside the spec's latitude** (also recorded in tasks.md's progress line; revisit any you disagree with):
1. `janus prepare` with no feature *is* the registration network step; no new verb was added.
2. A staged `set` value is never acted on by itself. The card that consumes it, re-issued with the value shown, serves as 7.5's confirm card, because no prompt can be shown to be operator-origin.
3. With a single registered repo, the intake text does not need to name it.
4. `Feature` on the intake card re-issues the card with a note until Phase 2 builds that path.
5. The `resize` card offers `Raise the cap for this change`; `Re-size to a feature` joins in Phase 2.
6. `Where` (in place or new worktree) is not asked until in-place mode exists (P2-12).
7. Earlier tasks, already in tasks.md: lock files in `local/locks/`; a per-feature snapshot cache; one `PreToolUse` entry for every tool; a second consecutive `Stop` after a crashing handler is let through so it cannot loop the session.

---

## 8. What is not done, and what is owed

**Phase 1 remaining** (tasks.md has each row's proof):

- **P1-21: ship prep, commit for me, abandon** (spec 17.4, 17.5). Today `Approve and commit` records `commit_requested` and the next action names `janus commit`, but **no `commit` handler exists** (`requests._builtin()` maps only `order`, `recover` and `prepare`). Owed:
  - message drafting from the base's `git log` into `local/ship/<feature>/<repo>.msg`;
  - `set message:`;
  - `janus ship`;
  - `janus commit`'s five steps (snapshot equals the evaluated tree, stage, rollback point, commit with the repo's own hooks, read the result);
  - commit detection on the next prompt;
  - the `commit_failed` and `changed_since_evaluation` parks;
  - abandon;
  - `janus clean`.

  The diff card's "Commit message:" line currently says "(none drafted)"; `cards._diff_detail` reads `state["message_first_line"]`, which P1-21 should fill.
- **P1-22: the real skill and the rest of render and doctor.**
  - The skill replaces the stub, at most 4,000 characters. It must tell the main session to expect a janus card in place of its own question.
  - The eval card.
  - The remaining doctor checks: git, permission mode, footprint, fixtures.
  - **New payload fixtures for the installed Claude Code version.** The fixtures are 2.1.332; the machine ran 2.1.337, and 2.1.339 was installed mid-session.
- **P1-23** is struck: Phase 0 activated none of its conditional tasks.
- **P1-24: the live run** of a one-file fix on a real repository, against Phase 1's exit: at most three operator touches, the main checkout's inventory unchanged, the suite green on WSL2. It also commits with `Approve and commit` on a branch that is never pushed, and abandons a second trial feature and checks the repository by hand.

**Known gaps inside what is built** (small, and worth fixing on the way):

- The `Approve` guard "no unacknowledged main-checkout change" (spec 6.1) is not enforced. Reconcile records `main_checkout_changed`, but no acknowledgement mechanism exists yet.
- The main-session `Stop` continuation (spec 7.2; task P5-04) is not built. Until it is, the main session moves only when a hook's context or a request verb's output tells it the next action. This matters for the P1-24 live run, so the skill (P1-22) has to carry the loop: "do what `janus next` prints".
- `PostToolUse` cannot add `additionalContext` in `decision.render` (unprobed). After a card answer, the next action reaches the model only on the next prompt or through the skill.
- `PARK_TEXT` in `render.py` covers only some reasons; the others fall back to the reason's name.

**Things that live outside the repository and may be gone:**
- `scratch/v2-recon/` (planning evidence) and `scratch/janus-backlog.md` are gitignored and did not survive a machine move.
- The backlog's six ideas survive only as one line each in the agent's memory:
  - B1: a design-critique step.
  - B2: re-approval is not enforced after an amended sign-off.
  - B3: require a running-instance eval for UI tasks.
  - B4: an eval-caught defect should harden the check.
  - B5: the reuse survey must trace mechanisms, not just APIs.
  - B6: the cold-start build turn is unbounded; cap it to "orient, then the smallest next step".

**After Phase 1** comes Phase 2 (orders in full, the other roles, the meter, in-place mode, the conductor). See tasks.md. The critical path is P0 → P1 → P2 → P3 → P5.

---

## 9. How to run things

From the worktree root, on WSL2:

```bash
tests/run.sh
```

This runs all tests; it takes about 90 s, and `PYTHON=` picks the interpreter. One module:

```bash
PYTHONPATH=lib:tests python3 -m unittest tests.replay.test_small_path
```

The live smoke spends a few cents of Haiku tokens. It runs nested `claude -p` sessions with only this plugin loaded, and prints `PASS` at the end:

```bash
sh tests/live/smoke.sh
```

The interactive card round-trip runs in tmux. Fresh terminal sessions there start in auto permission mode; cycle to manual with shift+tab before answering.

```bash
sh tests/live/card_roundtrip.sh
```

Doctor:

```bash
bin/janus doctor
```

Gotchas that cost time before:
- **Background fetches in tests.** Replay tests that bind start a real background fetch. Tests that move refs should turn the repo's fetch off (set `fetch.enabled` to false in `workspace.json`), as `test_stop.py` does.
- **Stale leases.** Plugin data is machine-wide, so leases from one run can block another. The smoke scripts clean their own; after a crashed live run, look in `~/.claude/plugins/data/janus-*/sessions/`.
- **Doctor.** `janus doctor` must never create `~/.janus` (that was fixed once).
- **Git commands in a worktree-isolated agent session.** The harness refuses git commands that are not plain and separate. Don't use `git -C`, loops, or compound commands whose text contains "git"; the repository path contains "GitHub", which trips it. Run one simple git command per call.
- **The stash is shared** with the main checkout and every worktree. Prefer a temporary commit.

---

## 10. How to continue

1. Read sections 1–4 of plan.md, then tasks.md's top and its P1-21 row, then spec 17.4 and 17.5.
2. Check the branch: `git log --oneline -3` should show `bcf80c7` on top. Then run `tests/run.sh`: 292 tests, OK.
3. Ask the operator before starting P1-21. They drive task by task.
4. Per task:
   - build it, with its proof as replay or unit tests;
   - run the full suite;
   - run the live smoke if a hook path changed;
   - commit (message `P1-nn: <what>`);
   - update tasks.md's progress line and its "Next session starts here" line;
   - commit that as `tasks.md: P1-nn done; next ...`.
5. Phase 1 exits with the P1-24 live run, recorded under `tests/live/results/`.

---

## 11. Decisions the operator made, in one place

Already in plan.md (U1–U17) and the spec (D1–D26). These are the ones made later or only in conversation:

| When | Decision |
|---|---|
| 2026-12-06 | Plan accepted; every amendment is fact, not deviation. One worktree per task. No remote push. |
| 2026-12-07 | Platforms: WSL2 first; macOS after a working implementation; raw Linux and Windows when machines exist. |
| 2026-12-07 | Standing consent for nested probe and live runs (spec 21). |
| 2026-12-07 | 0.17: two drivers (workflow and direct spawn), accepting about 1k main-context tokens per workflow step if bounded. |
| 2026-12-07 | 0.8: deny every platform workflow resume; grants restart from the ledger. |
| 2026-12-07 | Phase 0 closed without the IDE run or a manual-mode desktop 0.9 run; those cells are assumed (risk in spec 21). |
| 2026-12-07 | The agent runs terminal work itself, including both live tracers. |
| 2026-12-08 | Pause after P1-20; hand over with this file. |

---

## 12. The session record

For traceability; none of it is needed to continue. Transcripts are under `~/.claude/projects/` on the development machine, in the folder Claude Code names after each session's working directory:

| Session | Project folder | What |
|---|---|---|
| `146e11ff` | the `janus-v2` worktree's | planning: survey, frameworks rejected, red team, plan written, v1 hotfix |
| `20407d3a` | a since-removed worktree's | answers U11–U16, revision 3, its review; merged into `janus-v2` |
| `df32d267` | the repository root's | amendments accepted as facts; platforms (U17) |
| `8729c1c0` | the repository root's | Phase 0: probe kit, fixtures, probes, decision record |
| `30401591` | the repository root's | Phase 1: P1-01 to P1-20, both tracers, this handoff |

Nested sessions:
- Probe runs are in folders named after their scratch directories (`...-scratchpad-probes-<probe>-work`, `...janus-probe-runs-*`).
- Live smoke runs are in `...janus-smoke-work`, card round-trips in `...janus-card-work`.
- Their results are summarised in `tests/probes/report.md` and `tests/live/results/`.
