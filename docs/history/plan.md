> Historical. Describes the build, not the current behavior.

# Janus v2 — rewrite plan

Status: complete and accepted by the operator on 2026-12-06, including the answers to section 9 (U11–U16) and every decision in the spec's decision record. Nothing built yet.
Branch `janus-v2`, cut from `main` at `c6d1ec7`. v1 stays on `main` until v2 passes beta (Phase 7), then is retired.

**How to use this file.** This is the source for needs, decisions and architecture. A new session should read sections 1–4, then [docs/v2/spec.md](docs/v2/spec.md) (the detail: schemas, hook contracts, state tables) and [docs/v2/tasks.md](docs/v2/tasks.md) (the build order), and start at Phase 0. The three files agree; where the spec is more specific, it refines this file rather than departing from it. Evidence behind the claims here is in `scratch/v2-recon/` (gitignored, so it may be absent on another machine; this file is written to stand without it).

Every claim below is tagged where it matters: **[probed]** means run against Claude Code 2.1.332 during planning, **[docs]** means read in the official documentation only, **[estimate]** means a model produced by a review agent, **[assumed]** means nobody has checked.

---

## 1. What v2 must do

The operator's needs, referred to by id everywhere else:

| id | Need |
|---|---|
| N1 | Scale to features of any size without context pollution, hallucination or inconsistent rules. |
| N2 | Keep phases, but force clarifying questions at every stage when something is unclear or has more than one path. When the operator has no opinion: options, pros and cons, a recommendation. |
| N3 | Development runs on a weak model under a cost cap. A larger context window is not the answer. |
| N4 | Zero footprint in target repositories: no harness files, no ignore entries, nothing the remote can see. |
| N5 | A workspace is several independent repositories, never a monorepo. |
| N6 | Track code style, reusable components, shared libraries, inferred rules and tests, per repo and across repos. |
| N7 | A graph of dependencies and fan-out, built at bootstrap with operator-supplied discovery. Changes to shared code stay backward compatible. |
| N8 | Evals, deterministic and cognitive: spec intent, code fits intent, edge cases, meaningful tests. |
| N9 | Test and evaluation interleave with development, under context isolation. |
| N10 | Guard against operator fatigue: bounded autonomy, delegation to sub-agents with a chosen model and effort, forced session rotation when context risk rises for the current model. |
| M1–M3 | Lessons from the earlier persona-based harness: prose gets ignored (enforce deterministically); no large up-front prompt per agent; few commands to learn. |

Operator decisions taken on 2026-12-06:

| id | Decision |
|---|---|
| U1 | Managed machines. Managed plugins and hooks are permitted, the Workflow tool is enabled. Surfaces: terminal, desktop app, IDE extension. No web sessions. |
| U2 | Mixed tiers. The weak tier is the lowest supported Claude model (and, if a route exists, the lowest supported OpenAI model) at low reasoning effort. A stronger tier is allowed for a few high-leverage steps. |
| U3 | Cost cap of 2,000 USD per month, across all features. |
| U4 | State lives in a dedicated directory outside the repositories, optionally a private git repository of its own. An in-repo state mode is acceptable as an option, but the default must support one feature spanning several repos with one git worktree per repo until each pull request is raised. |
| U5 | Janus arbitrates only on explicit delegation. Irreversible classes always park. Silence still parks. |
| U6 | One-shot means: approve spec and plan up front, run to the point before any commit or pull request. Large features run one slice per grant. |
| U7 | First ecosystems: JVM (Maven, Gradle), JS/TS, Python, and infrastructure/contracts (Terraform, OpenAPI, protobuf, shared env-var and resource-name strings). |
| U8 | Runtime is Python 3, standard library only. |
| U9 | Graph freshness is a gate: before any investigation, spec, code or test work, detect code change since the last graph state and update the graph in a targeted way, automatically. |
| U10 | A background agent must not be able to trigger an approval or pass a gate, even by accident. |

Answers to the open questions, the same day:

| id | Decision |
|---|---|
| U11 | Ignore OpenAI. Codex support may come later, so the spawn and usage paths sit behind one seam. (Overrides the OpenAI half of U2.) |
| U12 | The conductor (main session) defaults to Opus 5.5 at medium effort. The operator may choose differently. |
| U13 | The base is the default branch of the remote. Janus fetches it itself. |
| U14 | Never make changes on the default branch. If the operator is already on another branch, ask whether a worktree is needed at all. |
| U15 | The operator commits, or asks janus to. Pushes and pull requests stay with the operator. (Amends U6: one-shot still stops before commit; a commit is always its own answer.) |
| U16 | Single operator for now; sharing may come later. Python floor 3.11. |
| U17 | Janus will run on WSL2, raw Linux, native Windows and macOS. It is built and gated on WSL2 first; the operator has no raw Linux or Windows machine yet. macOS is tested once a working implementation exists; raw Linux and Windows when machines are available. |

---

## 2. Build, not adopt

Three existing tools were examined twice: once by researchers, once by agents instructed to argue for adoption as hard as honestly possible. All six passes ended at "do not adopt".

| Candidate | Best honest case | Why it still fails | Share of final behaviour it would supply |
|---|---|---|---|
| Spec Kit v1.4.8 | Use the state home as its project root, so nothing lands in target repos; drive work with its external workflow engine, one fresh headless session per step. | Engine needs third-party packages (breaks U8). Approvals are an unauthenticated CLI input and stay bound after one use (breaks U10, U6). Hooks are project-local, agent-writable and fail open. No graph, knowledge, worktrees or evals. | 20–25%; 5–10% with U8 enforced |
| Squad v2.0.0 | Launch from a non-git state home with repos attached; get a 5.6k-token coordinator and per-member model and effort. | Node runtime (breaks U8). Doctrine is act-first and its coordinator is generated, so forced clarification means replacing it. Its state tool cannot hold stage or approval state. Claude Code support is weeks old. | 15–20% |
| AWS AI-DLC 2.11 | Already hook-enforced, multi-repo, with human-presence checks and per-repo knowledge. | Conductor needs about 45k tokens before any work and 29 of its 33 stages run inline in the main session (breaks M2, N3, N9, N10). Runtime is Bun/TypeScript. Tuned for a top-tier model. | 65–70%, but the missing part is exactly the constraint set |

Ideas taken from them, with thanks:

- **From Spec Kit:** the clarify question shape (one at a time, why it matters, recommended option, options table); the converge gap classes (missing, partial, contradicts, unrequested); checkpoint before side effects; captured-output byte caps.
- **From Squad:** hash-bound versioned approvals; reviewer rules (reviewer is never the author); a decisions inbox merged by one writer; the context-escape thresholds in its design notes.
- **From AI-DLC:** an engine-driven loop where `next` returns one directive; turn provenance read from the transcript; human presence as a fence with no in-band switch; a working-tree fingerprint built with a temporary git index; a human-approved verification command stored by hash; hook heartbeat files.
- **From elsewhere:** per-task implementer plus fresh reviewer (Superpowers); completion counted only on an event plus checks, never model prose (bmad-loop).

---

## 3. What the platform gives us

Claude Code 2.1.332, local.

| Fact | Status | Consequence |
|---|---|---|
| `PreToolUse` fires for the `Agent` tool with `subagent_type`, `model`, `prompt`; `updatedInput` rewrote a spawn prompt. | probed (default permission mode) | Spawns can be authorised and normalised by hook. |
| Tool calls inside sub-agents carry `agent_id` and `agent_type` (`plugin:agent`). | probed | Write rules can be keyed on role. |
| Hooks fire inside agents started by a plugin workflow, with `agent_type`; `SubagentStart`/`SubagentStop` fire; `PreToolUse` fires for the `Workflow` tool itself. No `PreToolUse(Agent)` fires for workflow spawns. | probed | A workflow can drive a slice and stay enforced. Workflow spawns must be authorised at the agent's first action, not at spawn. |
| A workflow `agent()` with `effort: 'low'` reached the agent; plugin agent types work from a workflow. | probed | Per-step effort is real. |
| A two-agent workflow added about 4.3k tokens to the main session. | probed | A slice run as one workflow costs the conductor a small constant. |
| First-request tokens: stock general-purpose sub-agent 29.3k; Explore 15.1k; plugin agent with Bash only 3.5–3.9k; plugin agent with file tools 4.8–5.1k; main session 37–38.5k on this machine. | probed | Lean role agents are the only affordable delegation. Stock agents are denied. |
| Sub-agent first request had no cache read from the parent. | probed | Each spawn pays its base in full. |
| A finishing background agent fires `UserPromptSubmit` in the main session with the same keys as an operator prompt. Its text is a `<task-notification>` wrapper. | probed | "Only the operator fires that event" is false. First-word matching is not a sign-off channel. |
| The transcript row for that turn has `origin.kind = "task-notification"` and `promptSource = "system"`; the operator's row has neither. | probed (headless) | A provenance signal exists. Its timing relative to the hook, and its values for typed prompts on each surface, are not yet known. |
| A `UserPromptSubmit` hook's `systemMessage` was not visible to the model. | probed (headless) | An operator-only display channel exists. Rendering on desktop and IDE not yet checked. |
| `PreToolUse` exit 2 denied a Bash command that an allow rule had pre-approved. | probed | Hook deny beats allow rules. |
| Hook stdin has `effort.level` and `permission_mode`, no model and no context figure. The transcript has `message.model` and `message.usage` per assistant row. | probed | Context = `input + cache_read + cache_creation` of the last main-thread row. Reading `input_tokens` alone gives 2. The format is undocumented, so it needs a self-test. |
| `SubagentStop` carries `agent_transcript_path` and `last_assistant_message`. | probed | Results and spend can be ingested by hook. |
| `CLAUDE_PLUGIN_DATA` is `~/.claude/plugins/data/<id>/`. | probed | Machine-local scratch for session bindings and the meter. |
| Hook `additionalContext` is capped at 10,000 characters. `SubagentStop`, `Stop`, `PreCompact` can block. Nothing can end a session. | docs | Forced rotation means refusing work, not closing the session. |
| `AskUserQuestion` is not available to sub-agents and is not auto-approved in any permission mode. | docs | Candidate for the only approval channel. |
| A hook that crashes, times out or prints bad JSON is a non-blocking error by default. `onFailure: "block"` exists from 2.1.295. | docs | Fail-open is the platform default; v2 must fail closed by construction. |
| Interactive sessions start custom sub-agents in the background by default. | docs | The control loop must never key on a result arriving in the conversation. |
| Claude Code's own worktrees live inside the repo at `.claude/worktrees/`. "Don't ask again" writes `.claude/settings.local.json` into the repo. | docs | Never use `isolation:` or `EnterWorktree` for feature work. Suppress prompts by hook, not by consent. |
| Whether a hook still denies under permission-bypass mode. | **not probed** (the session's own safety classifier refused the nested run; it held on an earlier version) | Until checked, a bound session refuses to operate in bypass mode. |

Cost at list prices **[estimate]**, revised for U12. Prices checked 2026-12-06: Opus 5.5 is 4 USD per million input tokens, 20 output, 0.20 cache read, 5 or 8 per cache write (5-minute or 1-hour lifetime); Haiku 5.5, the weak tier, is 0.10 / 0.50 up to a 100k-token prompt and five times that above.

| Change | Role agents | Conductor on Opus 5.5 medium | Total |
|---|---|---|---|
| Bug-fix sized | 0.01–0.03 | 0.3–0.8 | under 1 USD |
| 12-task feature | 0.2 all-weak; 2.5–3 with a strong planner and reviewer | 2–6 | 2–9 USD |
| 30-task feature | about 1, or 8 | 8–15 | 9–23 USD |

The conductor is now most of the bill. Its cost is driven by cold turns: each time the operator answers a card after the prompt cache has expired, the whole context is written again at 25–40 times the price of reading it. So context size and the number of answered cards drive cost, which is the same lever as operator attention. A heavy month for one operator (say 40 small fixes, 8 medium and 2 large features) comes to roughly 130 USD, 5–15% of the cap. The cap is still not the binding constraint. Money goes wrong in four specific ways: a long bound session that is never rotated, unbounded strong-tier re-runs, a weak-tier agent crossing the 100k-token price step, and a cap shared with other use.

---

## 4. Architecture

### 4.1 Principles

1. **The harness holds the plan; a model holds one step.** No model is trusted to remember where the work is.
2. **State advances on hook events. Hook processes are the only writers.** The `janus` command on the PATH never writes. A few exact command lines (request verbs such as `janus order`, `janus prepare`, `janus commit`) are recognised by the `PreToolUse` hook, which does the work and leaves output for the CLI to print. Request verbs that would weaken enforcement (`leave`, `recover`) only raise a card.
3. **Fail closed by construction.** The next action is released by hook code. If the hooks are not running there is no plan to follow, and the run halts with "run `janus doctor`".
4. **Reconcile against git objects; shell strings are a guard rail only.** v1 tried to gate Bash with regexes and was bypassed with `tee`, so no string check is a boundary. Reconciliation is. The builder's shell does carry two string rules in front of it: every command starts with `cd '<work tree>' && ` (an agent's shell otherwise starts in the session's directory, often a main checkout), and a short list of words (`push`, `commit`, `gh`, `remote`, `fetch`, `pull`) is denied.
5. **Verify relayed content; rewrite only where documented or probed.** Where a model passes harness content along (a token, workflow arguments, a card), the hook compares it with what it expects and denies a mismatch. Rewriting a tool's input is used for `Agent` (probed) and `AskUserQuestion` (documented), elsewhere only after a probe.
6. **No model inside a gate.** Freshness, checks and reconciliation are deterministic and cost no tokens.
7. **Spend tokens to save operator attention,** not the other way round.
8. **Nothing of the harness in a target working tree, and nothing on its remote.** The feature's own edits land in a janus worktree, or, when the operator chooses, in place on a branch that is not the default (U14). Janus's only network action is a fetch (U13).

### 4.2 Layout

Plugin (this repository):

```
.claude-plugin/plugin.json
bin/janus              sh shim to the CLI (it never writes; request verbs are done by the hook)
lib/janus/             python3 stdlib package: store, machine, hooks, graph, pack, meter, doctor, hostos (the platform seam, 4.16)
hooks/hooks.json       every event calls hooks/shim.sh <event>
hooks/shim.sh          unbound session: exit 0 in about a millisecond; bound: exec python
agents/                lean role agents (section 4.5)
skills/janus/SKILL.md  the one front door, about 1k tokens
workflows/slice.js     the grant driver (section 4.4)
tests/
```

State home, default `~/.janus/<workspace>/`, relocatable with `JANUS_HOME`:

```
workspace.json         repos: id, normalised remote, remote name, default branch, role, external-consumers flag, branch pattern, fetch settings; conductor model and effort
workspace.local.json   machine paths; never tracked ("disk wins")
graph/                 facts keyed by (repo, path, blob sha); index.json maps repo to indexed commit
knowledge/<repo>/      commands, tests, style, rules, reuse: line-capped cards, each line cites path@blob
features/<slug>/
    feature.json       size, preset, repos, worktrees, base commits, grant, delegation policy, schema version
    spec.md  decisions.jsonl  questions.jsonl
    slices/<n>/design.md  tasks.jsonl
    ledger.jsonl       append-only events: sequence number, file lock, fsync, torn-tail recovery
    evidence/          hashes and exit codes
wt/<feature>/<repo>/   git worktrees
local/                 untracked: session leases, raw logs, meter, hook heartbeats, drafts
```

If the state home is made a git repository, `wt/` and `local/` are ignored by that repository's own ignore file. Raw test logs and transcripts can hold proprietary code and stay in `local/`; tracked state holds hashes and exit codes only.

The in-repo state mode from U4 is **not in the first version.** One state-root resolver is written so it can be added. It would be single-repo only by nature: per-repo worktrees fork in-repo state, which is the merge-conflict problem v1 already hit.

### 4.3 Session binding

A user-scope plugin's hooks fire in every session on the machine. Enforcement therefore binds to a session, not to a directory:

- `/janus` binds `session_id` to one feature and takes a lease. A second session on the same feature is read-only until a takeover question is answered.
- An unbound session gets one rule only: no writes under the state home. Everything else is a no-op on the shell fast path.
- After bind, at the session's first `Stop` (the first prompt has no model row yet), the hook checks the session's resolved model and effort against the configured conductor, Opus 5.5 at medium by default (U12). Drift is a visible warning; it refuses only if the operator has set `enforce`.

### 4.4 Control flow

States: `intake →` (small fix: `prepare → build → diff_review → ship_prep → done`) or (feature: `spec →` per slice `( design → [prepare, for a repo's first slice] → build → converge → slice_ready ) → ship_prep → awaiting_external → done`), plus `parked(reason, stage)` and `abandoned`. The full tables are in the spec, section 6.

**Size is chosen by the operator on the intake card** (`Small fix` or `Feature`), with a recommended default; nothing deterministic can size free text and a model sizing step costs tokens for no saved touch. Medium against large is computed after the first design: more than 15 tasks or more than one repo is large.

Two drivers move work forward. Neither holds state.

- **Dialogue driver: the main session.** Operator-facing steps only: intake, questions, approval cards, status. In stepwise mode it also dispatches one task at a time. Its tool use in a bound session is an allowlist: `janus` verbs, an authorised `Agent` spawn of a janus role, the `janus:slice` workflow with the current grant's arguments, and the pending `AskUserQuestion`. Everything else is denied with one line naming the single legal next action. It does not read code: that is how a conductor fills its context.
- **Grant driver: the plugin workflow `janus:slice`.** One run is one grant is one slice. The hook issues the grant's full list of order tokens, rebuilt from the ledger each time the grant starts or resumes; they reach the script as its arguments, and the hook checks them. There is no relay agent. The script proposes and the hooks dispose: every role agent's first action is `janus order <token>`, and the hook denies any order that is not the currently authorised one.

Work orders:

- The design step emits context pointers per task: path, line range, blob sha, reason (one exemplar, the signatures involved, the test fixture).
- **Orders are released by a hook-written file.** When an agent runs `janus order <token>`, `PreToolUse` checks the token is the authorised one, compiles the order, writes it to a file and allows the call; the CLI only prints that file. A refused order is a deny, so the CLI is never reached. The order is about 1.5k tokens of instruction plus at most about 2.5k tokens of inlined code. It fails, and never truncates, on sha drift or over-budget. The planner writes pointers as path and line range; the ingest hook stamps the blob sha.
- The spawn prompt is the token and nothing else, so no model can paraphrase or bloat an order.

Completion:

- **A role agent's output is files in its draft directory, including its status** (`status.json`), never its last message: weak models decorate prose, and the final message is not the report once a hand-back tool is used. Statuses: `done`, `needs_decision`, `needs_context`, `test_defect`, `env_blocked`; the hook alone assigns `turn_cap` and `wrong_output`.
- The `SubagentStop` hook validates it, ingests drafts, reconciles the tree, runs the task's checks with a time box, re-snapshots, records spend first so failed attempts are metered, and writes the ledger. Each step is a ledger event, so a killed handler resumes where it stopped without discarding work.
- On a failed check the hook blocks the stop once, with an excerpt of at most 600 characters. That is the retry-with-feedback step, at no respawn cost.
- A `Stop` hook continues the main session whenever the next action is the main session's own (not "wait for the operator", not "wait for an agent"), with a counter of at most five per operator prompt.

### 4.5 Roles and routing

Five lean roles, each a plugin agent with `omitClaudeMd`, a role file under 1,600 characters, and a turn cap counted by the hook per agent (frontmatter `maxTurns` is set as well). **Every role has `Bash` and `Write`**, because every role must fetch its order and write its status; the hook fences them:

| Role | Does | Tier | Writes | Shell | Turn cap |
|---|---|---|---|---|---|
| planner | spec draft, slice design, task list (three different work orders) | strong | its draft dir | one `janus` verb | 30 |
| reviewer | challenge at spec and design; converge per slice | strong for challenge, mid for converge | its draft dir | one `janus` verb | 25 |
| builder | tests and code for one task | weak, low effort | its work tree, inside the task's files; its draft dir | `cd` prefix and word list (4.1) | 40 |
| judge | one verdict on one diff | weak, calibrated | its draft dir | one `janus` verb | 12 |
| cartographer | knowledge cards for a repo on first touch | weak or mid | its draft dir | one `janus` verb | 30 |

Scouting is CLI queries over the graph and `git grep`, not an agent.

Routing:

- Two tiers, economy and strong, times effort. Each role file pins a model alias and an effort in frontmatter.
- Opaque enterprise model ids are mapped where the enterprise already controls them (managed settings), not in spawn rewrites.
- A profile per resolved model (price classes, the prompt size where pricing steps up, context thresholds, characters per token) is captured from the first real spawn of each role, and the conductor's at bind. `janus doctor` never spawns a session and writes only machine-local files.
- With one model available, tiers collapse to effort only.
- A routing entry is trusted only after a calibration run (section 4.10).

Only Claude models run in the loop (U11). Spawning a role and reading an agent's usage each go through one function, so a second agent CLI such as Codex can be added later without touching the hooks. The optional HTTP judge backend is dropped.

### 4.6 Pushback, bounded

As first sketched, forced pushback produced about 92 operator questions on a 60-task feature **[estimate]**. That is how gates end up certifying decisions nobody made. Pushback stays forced; what is interactive is bounded.

- The reviewer returns items: topic, severity, kind (gap, fork, risk, contradiction), a spec anchor, two concrete divergent outcomes, the question, why it matters, options with pros and cons, a recommendation.
- **Admission test, in code:** a P0 or P1 must cite an anchor and two divergent outcomes, or it is demoted to P2.
- **Topics:** a closed topic cannot be re-raised. A second round is delta-only.
- **Interactive budget:** at most three questions per round. The rest arrive as one card of recommended defaults to accept or open individually. P2 is ruled automatically and logged.
- **Where:** a challenge at spec and at the first design; later slices only when they introduce a topic the spec did not settle. During build, a `needs_decision` status becomes a question.
- **Dependency, not a global stop:** a question blocks only the tasks that consume its topic.
- **Decision records:** `{id, topic, supersedes, origin: operator | delegated | auto, reversible, consumed_by}`. `undo <id>` marks the consuming tasks stale.
- **Delegation (U5)** is a fixed option label on the card, never inferred from free text. Irreversible classes are detected in code where possible (exported-surface diff with consumers, migration paths, deletions, declared security paths) and always park.
- A standing delegation policy can be set once at intake, explicitly.
- Per feature, janus keeps: questions asked, items demoted, rejections overridden, rulings reversed. Without these nobody can tell a strict reviewer from a noisy one.

Targets for operator touches: small change at most 3, 12-task feature 12–15, 60-task feature 35–40. Three merges make them reachable: plan approval and the grant are one card; one challenge round is one card (up to three questions plus "accept all recommendations"); a commit is detected from git instead of confirmed.

### 4.7 Approvals (U10)

- **Primary channel: an approval card.** The hook authors the `AskUserQuestion` content: whatever the main session puts in the call, `PreToolUse` replaces it with the pending card (a digest of the artifact: headings, decision list, counts, path, hash) and records that it showed it. `PostToolUse` captures the answer and passes a gate only if that record exists for the same call, so a question the hook did not put on screen cannot pass a gate. Sub-agents do not have the tool, and no permission mode answers it.
- **Typed fallback `approve <gate>`:** accepted only as a whole message matching an exact grammar, for the pending gate at the current epoch, and only when the transcript row for that prompt shows operator origin. It is enabled only if the doctor's provenance self-test passes on the installed version.
- Any change to an artifact bumps the gate epoch and voids a pending card.
- Never: first-word matching, or approval through any CLI verb.

### 4.8 Reconciliation

Per task:

- Record the base tree. `HEAD` must stay at the base until the operator or the harness commits.
- Compute the worktree's tree with a temporary index outside the repo (`GIT_INDEX_FILE`, `add -A`, `write-tree`). This exposes files hidden with assume-unchanged or skip-worktree, which plain `status` and `diff` miss **[probed by a review agent]**.
- Changed paths must be inside the task's ownership set or declared as new. The feature's other work trees unchanged.
- Tests are locked by hash when the judge approves the task (or at task completion where the preset has no judge), and the lock is feature-wide; the builder cannot edit them afterwards, and a later task that must reopen one says so on the plan card. Locking at first green would stop the builder acting on a judge's "these tests are meaningless", and a per-task lock would let a later task weaken an earlier task's tests.
- A hand edit by the operator inside a feature worktree raises one adopt-or-exclude question.
- **Changes in the operator's main checkouts during an order are reported, not failed.** They appear on the eval card and must be acknowledged on the next approval card. Hard failures are limited to the feature's own work trees, branch refs and config.
- The snapshot tree doubles as the rollback point for a retry. Its objects go to an object directory under the state home, with the repository's store as an alternate, so git's ordinary garbage collection in the target repo cannot prune rollback points and nothing is written there.
- **Push detection is keyed on the feature's own branches.** A remote-tracking ref for a feature branch, or upstream config for one, parks as irreversible. Other remote-tracking refs move whenever janus, the operator or an editor fetches, and are ignored.
- **Never on the default branch** is checked at every release and stop of an order that may write: not the default branch, not detached (U14).
- **In place** (4.13), the builder and the operator share a tree. The builder owns only what it wrote; any other change is asked about on a card, never handed to the builder to revert, and the builder's shell is denied commands that undo or move files. Rollback touches only the task's own paths, and a snapshot is taken at every release and before every rollback, so the operator's work is always recoverable (ignored files excepted).
- Push checks run only in worktree mode and stop once a repo has shipped, since after that the operator pushes on purpose.

### 4.9 Workspace, graph and the freshness gate

**Bootstrap is lazy.**

1. Under two minutes, no tokens: register repositories (scan for `.git` directories, read an operator list or editor workspace file), run manifest extraction everywhere.
2. Per repo, the first time a feature touches it: derive command and test cards from manifests and CI configuration, verify the commands run, then the cartographer writes style and rule cards. Existing instruction files are low-trust hints checked against manifests. In the sample workspace they were 85–94% process text and stale on stack facts.

**Discovery the operator supplies:** a static list, or one command whose output is rows in the store's format. An MCP-backed adapter, run once by a bootstrap agent with its result persisted, follows after the first version; the adapter interface is fixed now.

**Extraction** reads the git object database at a commit (`ls-tree`, `show <sha>:<path>`, `grep <sha>`), never a working tree, and caches by blob sha. So a branch switch or a pull in the operator's own checkout cannot corrupt the graph.

| Ecosystem | Sources | Reliability |
|---|---|---|
| JVM | `pom.xml` with parent resolution; Gradle build files, settings and version catalogs | Maven medium; Gradle-published coordinates low, operator-declared |
| JS/TS | `package.json`, workspaces, lockfiles | high |
| Python | `pyproject.toml`, requirements files | high |
| Infra and contracts | Terraform module sources, OpenAPI, protobuf imports, compose files, operator-declared key names found by `git grep` | manifests high; string contracts only as declared |

The standard library has no YAML or HCL parser; TOML comes from `tomllib`, since the floor is 3.11 (U16). Bundled subset readers cover YAML and HCL; a file that cannot be parsed yields an explicit `unparsed` fact, never silence.

**Fan-out is tri-state:** known, verified none, unknown. A repo with the provider role or the external-consumers flag arms compatibility checks whatever the graph says.

**The freshness gate (U9).** `fresh(scope)` runs inside the hook before any order is issued: investigate, spec, design, pack, check.

- Scope is the feature's repos plus their graph neighbours.
- **The base ref is the remote's default branch** (`refs/remotes/<remote>/<default>`), kept current by janus's own fetch (U13). The gate itself never touches the network: a background fetcher, started by hooks and rate-limited per repo, runs one fixed command that moves only that ref and leaves the operator's branches, tags and working tree alone. Two moments wait up to 10 s for a fresh fetch, inside a dedicated step rather than a card hook: taking a worktree's base, and a provider's release (where only a fetch after the operator's answer counts; squash merges are recognised by patch-id). A feature's own repos are seen at the commit the work started from, not at the moving base. If the last good fetch is older than a day there, one card offers to try again or proceed on the old base. A failed fetch never stops a grant.
- **Base layer:** compare the indexed commit with the repo's base ref. If it moved, `diff-tree` between the two commits, filter to graph-relevant paths, re-extract only those blobs, rejoin edges.
- **Feature overlay:** compare the worktree's tree hash with the last overlay; re-extract what changed.
- Any git error gives the verdict `UNVERIFIED`, never a false `CURRENT`, and parks with the reason.
- Orders carry a freshness stamp, rechecked in milliseconds at delivery.
- Budget: under 150 ms warm for 10 repos, under 2 s after a 500-file pull.
- A knowledge card whose evidence changed is marked stale and withheld from orders. It is re-derived on demand, outside the gate, because that needs a model.

### 4.10 Evals

| Level | Deterministic | Cognitive |
|---|---|---|
| Task | Acceptance command (approved by the operator, stored by hash, never interpolated into a shell line) with a per-check timeout; the repo's own lint, type and test commands for the touched scope; test lock; assertion-presence check; reconciliation; compatibility obligation. | The judge: never the author, fresh context, read-only. Verdicts: approve; reject with checkable evidence (a failing command, or a requirement id plus `file:line` inside the diff); concern, which does not block and rolls up. Its pack lists what is out of scope and which later task owns it. |
| Slice | Full suites; consumer checks when fan-out is armed. | Converge: missing, partial, contradicts, unrequested. Remaining work becomes new tasks. |
| Spec and design | Size caps; admission test. | The reviewer's challenge. |
| Harness | Hook contract tests against recorded payloads per Claude Code version; a file-inventory test that asserts zero footprint; state-machine property tests; meter reconciled to within 5% of the reported session cost; start-up token budget per role; replay scenarios through the real shim; a live smoke run at the end of every phase. On WSL2 for every phase; on the other platforms from the beta (4.16), run by the operator until CI is possible. | Calibration sets per (role, model, effort): builder on 10 seeded tasks, judge on 20 seeded diffs, reviewer on 5 specs with seeded gaps; a non-default conductor on 200 turns of "do what `next` says". |

An agent-with-tools reviewer runs only on risk triggers (compatibility armed, security-tagged paths, large diff) and at converge. A hung check parks with its own reason. The pilot lost 22 of 46 build minutes to one hung check.

Per-tick output to the operator is an eval card rendered by the CLI: what landed, what is now testable, the probe command, the worktree path.

### 4.11 Backward compatibility (N7)

- Arms when a task's diff touches an exported surface of a repo that has consumers, might have consumers, or is flagged as a provider.
- Discharged by an ecosystem checker when one is installed, otherwise by a search for the changed exported names across consumers at their base commits, plus a consumer build where the operator supplied the command (JVM first).
- Unknown consumers mean "unverifiable", which parks for an operator acknowledgement with a migration plan. It never passes silently.
- Ship order is provider first and compatible. Consumer slices wait in `awaiting_external` for the release.

### 4.12 Autonomy, failure and context

- **Modes:** stepwise; a slice grant (the only grant shape in the first version); one-shot per U6.
- A mid-run "take care of the rest" becomes one card offering "this slice". Never wider.
- **Always stops:** a failed check after its one in-context retry; an open P0 or P1 on a consumed topic; an armed compatibility obligation; an irreversible trigger; a budget gate; the context threshold; a hung check; three denials of the same rule.
- **Failure typing:** only `wrong_output` retries, once, with evidence. Everything else parks with a card of options. Tier escalation waits for calibration data.
- **Context:** grants run as workflows, so the main session grows by a small constant per slice. The sensor reads usage from the transcript behind a schema self-test, with hook-kept byte counters as fallback. Thresholds are absolute token counts per resolved model. For a conductor on Opus 5.5, which has no price step, rotation follows cache state: when the operator returns after the cache has expired and the context is above about 60k, the status line suggests rotating before the cold write is paid; a hard threshold of 150k remains as a quality guard. For a model with a price step both stay below it. Past the hard threshold new spawns and workflows are denied and the operator is told to start a new session. `/janus` in the new session rehydrates from the ledger in about 800 tokens. No model writes the handoff.
- **Budget (U3):** a monthly USD meter per workspace, at list price by class, de-duplicated by message id, covering the main session too. Projected cost is shown at sizing. Strong-tier runs are count-capped per stage. Gates at 80% and 100% of the configured share. A spawn whose usage cannot be read is charged its role ceiling, never zero.

### 4.13 Where work happens, and shipping (U4, U14, U15)

- **Never on the default branch** (U14), as an invariant: janus never writes to a work tree on the default branch or a detached `HEAD`.
- **Worktree mode**, the default: one worktree per repo per feature under the state home, created with `git worktree add` from a freshly fetched base, on a branch named by a pattern the operator gives once. No janus-specific prefix. A provisioning recipe per repo (ignored files to copy, a setup command) is captured and verified at first use. Failure is `env_blocked`, not a builder problem.
- **In-place mode** (U14): when a repo's main checkout is clean and on a branch that is not the default, the card where the repo first enters build asks `Where`: here, or a new worktree. It is not asked when in-place is impossible, so it costs no touch. In place, the builder edits the operator's checkout on the operator's branch; no worktree, no recipe. One in-place feature per checkout. Switching branch or committing there mid-feature is detected and asked about. It lands in Phase 2.
- **Ship prep**: check results, a commit message in the repo's own convention with no harness reference and no trailer, how far the branch is behind its base, and the exact commands.
- **Commit for me** (U15): the last approval card of a repo offers `Approve and commit`. Janus stages exactly the evaluated change (in place, only when the checkout holds nothing else), runs the repository's own `git commit` with its hooks under the operator's identity, and checks the committed tree against the evaluated one; a hook that reformats triggers a re-run of the checks, a hook that fails falls back to `I'll commit`. Janus never pushes, amends or opens a pull request, and a one-shot grant never commits by itself.
- One medium or large feature per repo at a time, plus small fixes in their own worktrees or in place.
- Abandoning a feature removes its worktrees and its branches that have no commits, and archives its state. In place, the operator chooses to keep the changes or roll them back. A finished feature keeps its worktrees until the operator cleans them, since a pull request may come back.

### 4.14 Operator surface

- `/janus` starts, resumes or binds. With several features open it asks which.
- Cards to answer.
- Plain verbs handled by the hook itself: `go`, `stop`, `status`, `undo <id>`, `why <id>`, `defer <id>`, `scope: <text>`, and `set <field>: <value>` for values only the operator can supply (a repo path, a check command, a commit message). The status line always ends with the verbs that make sense now.
- Any other free text reaches the main session, and nothing is recorded under the operator's name without a confirm card.
- Status the operator can actually see: hook `systemMessage` (not model context), the session title, and `janus status` in any terminal. v1's banner went to the model; on desktop and IDE the operator never saw it.

Presets survive from v1 and stay per feature, separate from autonomy. `prototype`: no challenge, judge at slice only. `standard`: as described here. `strict`: agent reviewer on every task.

### 4.15 What the design can honestly claim

The threat is a weak model cutting corners and a tired operator, not an adversary.

- **Prevents:** accidental or incorrect approval, including from background agents and scheduled prompts; writes outside a task's files through file tools; a run that looks gated while hooks are dead.
- **Detects:** shell-side changes at the next checkpoint; a push that updates a feature branch's remote-tracking ref or upstream config; a branch switch under an in-place feature; a damaged ledger.
- **Does not stop:** a model that deliberately attacks the harness as the same OS user. A hook entry point can be fed a forged payload from the shell. The optional hardened profile turns on the Bash sandbox for an OS-level boundary.

### 4.16 Platforms and portability (U17)

Janus targets WSL2, raw Linux, native Windows and macOS, and is built and gated on WSL2 first. The other three are not built blind: everything that differs between operating systems sits behind one seam from the first line of code, so adding a platform means filling in its side of the seam and running the suite there, not hunting through the code.

| Differs by platform | Where it is isolated | WSL2 / Linux / macOS | Native Windows (later) |
|---|---|---|---|
| File locking for the ledger | `hostos.py` | `fcntl.flock` | `msvcrt.locking` |
| Starting, detaching and killing a child | `hostos.py` | new session, process group, `SIGTERM` then `SIGKILL` | new process group, `CTRL_BREAK`, then terminate the tree |
| The null device, temp dirs, atomic replace | `hostos.py` | `os.devnull`, `os.replace` | same calls |
| Paths: separators, drive letters, case, symlinks like macOS's `/var` | `paths.py` | real paths, compared the way git does (`core.ignorecase`) | same, plus drive letters and backslashes |
| The hook entry | `hooks/shim.sh` execs `python3 -m janus.hook` | POSIX `sh`, no GNU-only or BSD-only flags | a small native shim calling the same module, written with the Windows port |
| Finding Python 3.11 and git | the shim and the doctor | the doctor names the interpreter it found; on macOS the system `python3` is 3.9 and is refused | same check |

Rules: no `fcntl`, `signal`, process-group call or hard-coded path separator outside those two modules, and a test greps for it. On WSL2 specifically, the doctor refuses a state home on a Windows drive mounted under `/mnt/` (locking, atomic rename and speed differ there) and warns for a registered repository on one.

What only a real machine can show, and is therefore tested in Phase 7 rather than designed away: whether hooks started by the desktop app or the IDE see the shell's `PATH` and credentials (probe 0.11, which is re-run on every platform); case-insensitive file systems; line-ending settings; the macOS Keychain and Windows credential managers under the fetch's no-prompt rules.

---

## 5. Carried over from v1, and dropped

| Kept | How it changes |
|---|---|
| Operator-only sign-offs applied by hook | Approval card as primary; typed form behind a provenance check; bound to gate and epoch. v1 accepted `approve verify` during requirements. |
| Park; silence is never consent | Unchanged, plus explicit delegation (U5). |
| Rigor presets per feature | Separated from autonomy. |
| A line that names the next keystroke | Moved to a channel the operator can see. |
| Near-zero idle cost | One skill header; hooks exit in a millisecond when unbound. |
| Walking skeleton first; eval card per tick; deferral vocabulary | Rendered by the CLI instead of asked for in prose. |
| The test-baseline discipline | Extended with payload fixtures per Claude Code version and per platform. |

| Dropped | Why |
|---|---|
| `.janus/` in the repo, its `.gitignore`, `scripts/checks/`, the CLAUDE.md stanza, copy-mode install | N4. |
| Nine stage skills, about 12.5k tokens of prose per full run | N3, M1. Replaced by role agents and compiled orders. |
| One linear stage per feature with verify at the end | N1, N9. |
| Bash regex gating as a boundary | Bypassed in testing. Replaced by reconciliation; what remains on the builder's shell is a guard rail (4.1). |
| The v1 tree on this branch | v1 and v2 would collide on `hooks/hooks.json`, `skills/` and `plugin.json`, and two enabled plugins with one name lose one set of hooks. The first build task deletes it; v1 lives on `main` until Phase 7. |
| sh + jq | U8. |
| "Never keep a standing inventory" | N6 reverses it. The store is an index with evidence and staleness, queried on demand, not prose. |
| A model-written handoff | Resume is derived from the ledger. |

---

## 6. v1 defect fixed during planning

v1's `SessionStart` hook crashed on Linux whenever the handoff file had a header timestamp: it tried the BSD form of `stat` first, and GNU `stat -f` prints filesystem information before failing. Three of 122 baseline checks failed, and one of the others passed only because an empty output contained no warning.

- **Fix:** GNU form first, plus a numeric guard. The two timestamp checks now fail when the hook emits nothing. With the bug reintroduced they report two failures where there was one.
- **Result:** 74/74, 20/20 and 28/28 on Linux.
- **State:** committed on this branch as `1d36435`, kept as its own commit so it can be cherry-picked to `main`. v1 as installed from `main` does not have the fix until that happens.

v2 removes the class of bug rather than the instance: Python's `os.stat`, platform differences confined to one seam and run on every target platform (4.16), a heartbeat file per hook so `janus doctor` can tell idle from dead, and tests that treat empty output as failure.

---

## 7. Phases

Each phase ends with something that runs and a test that proves it. Sizes are rough.

### Phase 0 — Probe kit and the probes that shape Phase 1

Each probe is a yes/no question asked with a small dump-hook plugin. **Only probes whose answer changes Phase 1 code block Phase 1;** every other probe blocks the phase that consumes it. Every fork has a design on both sides, written in the spec (section 19), so a "no" switches a branch rather than stopping work. Interactive probes on the three surfaces are run by the operator in one sitting; the managed-machine probe (0.13) is asked for at once and reported before Phase 2.

| # | Question | Decides |
|---|---|---|
| 0.1 | Does a hook exit 2 still deny under bypass, auto, accept-edits and don't-ask modes, in the main thread and in a sub-agent? | Whether a bound session must refuse those modes. |
| 0.2 | Can `PreToolUse` replace an `AskUserQuestion`'s content and still show the dialog? What does `PostToolUse` carry for a click, for free text, and for a timeout auto-close? On terminal, desktop, IDE. | Approval card as primary channel. |
| 0.3 | Is the transcript row for a prompt present when `UserPromptSubmit` fires? What are its provenance fields for a typed prompt on each surface, a scheduled prompt, a cross-session message, a message posted to the session's own socket? | The typed fallback and the verb router. |
| 0.4 | Is `systemMessage` shown to the operator and kept from the model on desktop and IDE? Does the session title update? | The operator status channel. |
| 0.5 | Does `onFailure: "block"` block when the hook command cannot start, in the main thread and in sub-agents? (Documented; one confirming run.) | The fail-closed mechanism on `PreToolUse`. |
| 0.7 | Does a `SubagentStop` block feed its message back and continue the agent, for a plain agent and a workflow agent? How long may that hook run? | Check-in-hook and retry-in-context; detached checks if the limit is short. |
| 0.8 | Are a workflow's `args` visible to `PreToolUse(Workflow)`? What do workflow agents' hook payloads carry, what wakes the main session when the workflow ends, and is a resume visible? | Grant-driver details. |
| 0.9 | Does a hook allow suppress prompts for edits and shell in a worktree outside the session directories, for main, sub-agent and workflow agents? Does any consent write into a repo? | Worktree location; N4. |
| 0.10 | Does a repo's instruction file load into an `omitClaudeMd` agent when it reads files under the session directory, and in an external worktree? | Uniform start-up cost. |
| 0.11 | Do hook processes see the same `PATH`, toolchain and credential variables (`SSH_AUTH_SOCK`, credential helpers, a signing agent) as the Bash tool on desktop and IDE? | Where checks, fetch and commit run. |
| 0.12 | Does the context sensor self-test hold, and what does usage look like for a gateway-routed model? | Sensor and meter. |
| 0.13 | Managed policy: hooks restricted to managed sources, model allowlist, sandbox, disabled tools, minimum version, how the plugin is distributed. | Install route; doctor checks. |
| 0.14 | Does file locking and atomic rename behave on the chosen state-home path? | Ledger safety. |
| 0.15 | Does a typed `/janus` line arrive in `UserPromptSubmit`? | Binding without a model turn. |
| 0.16 | How do hooks behave for parallel tool calls: concurrency, ordering? | Confirms the ledger transaction makes order irrelevant. |
| 0.17 | What does a one-agent workflow cost the main session against a direct spawn? | Whether stepwise mode keeps its own driver. |
| 0.18 | What is an agent's shell working directory, and can the CLI learn who called it? | Whether the builder's `cd` rule can be relaxed. |

Already answered during planning: see section 3. Dropped: a nonce injected into `janus order` (orders are released by a hook-written file instead, 4.4).

Which probes block Phase 1: 0.2, 0.7, 0.8, 0.9, 0.11, 0.14, 0.15, 0.17, 0.18. Phase 2: 0.10, 0.12. Phase 3: 0.3. Phase 7: 0.13. Soft (a safe default holds until answered): 0.1, 0.4, 0.5, 0.16.

Deliverables: the probe kit, payload fixtures for the installed Claude Code version, a probe report under `tests/probes/`, and a decision record per fork. **`janus doctor` is built in stages** across Phases 1, 2, 3 and 7, each check arriving with the thing it checks.

### Phase 1 — Walking skeleton (about 3,800 lines)

One small change, one repo, end to end. Two live tracers run early, before most of the machinery exists, so platform assumptions meet a real session soon.

- Delete the v1 tree from this branch (section 5).
- Store, ledger, state-root resolver, session binding, shell shim, hook entry.
- The background fetcher and the base it feeds.
- Worktree creation and provisioning recipe.
- One builder agent, order token, `SubagentStop` running one acceptance command, reconciliation, eval card.
- Approval card at the diff, with `Approve and commit`.
- Zero-footprint inventory test.

Exit: a real one-file fix reaches an approved diff in at most three operator touches, with `git status` in the main checkout unchanged and the inventory test green on WSL2.

### Phase 2 — Orders, roles, meter, in-place (about 2,900 lines)

- In-place mode and its reconciliation rules (4.13).
- `pack` with context pointers; fail-not-truncate.
- All five role files and their fences; hook-counted turn caps; status files; test lock.
- Judge, with its pack.
- USD meter and its reconciliation test.
- Calibration harness, and first runs for builder and judge.

Exit: start-up token budgets hold per role; meter within 5%, conductor included; builder completes at least 8 of 10 seeded tasks on the weak tier with code-carrying orders; a one-file fix done in place leaves nothing in the checkout but the change.

### Phase 3 — Pushback and approvals (about 1,500 lines)

- Planner and reviewer orders for spec.
- Question ledger, admission test, topics, defaults card, decision records with supersession, `undo`.
- Approval epochs; the verb router; delegation label and standing policy; irreversible-class detection.

Exit: on five recorded specs the reviewer finds at least 80% of seeded gaps with at most three unseeded P0/P1 items; a scripted background agent and a scheduled prompt both fail to approve.

### Phase 4 — Workspace, graph, freshness (about 2,800 lines)

- Registry; extractors for the four ecosystems; subset readers; `unparsed` facts.
- Operator list and command adapters; fan-out tri-state.
- `fresh()` with base layer and overlay; freshness stamp on orders.
- Lazy command and test cards; cartographer; stale-card withholding.

Exit: on a fixture workspace of 12 repos, edges match a hand-written expectation; freshness stays inside its time budget; a commit, a pull, a branch switch and an uncommitted manifest edit each produce exactly the targeted update.

### Phase 5 — Slices, grants, the workflow driver (about 1,800 lines)

- Slicing; the slice grant with hook-issued tokens as workflow arguments; `workflows/slice.js`; the `Stop` hook; `Where` on the plan card.
- Converge. Context sensor, thresholds, refusal and resume.

Exit: a 12-task feature runs as two grants with the main session growing by less than 2k tokens per slice, and a forced rotation resumes correctly from the ledger alone.

### Phase 6 — Multi-repo features and compatibility (about 1,500 lines)

- Features that own tasks in several repos; one worktree and branch each; provider-first ordering.
- Exported-surface diff; the compatibility obligation; consumer search and operator-supplied consumer builds; `awaiting_external`.
- Ship prep per repo.

Exit: a change to a shared library with two consumers in the fixture workspace is blocked until the obligation is discharged, and ships provider first.

### Phase 7 — Beta and retirement

- Platform runs (4.16), on a working implementation: macOS first; raw Linux and native Windows when machines are available. Each re-runs the probes that differ by platform, records fixtures, and runs the suite and the smoke script. Windows also needs its native shim and the Windows side of `hostos.py`.
- Run on a real multi-repo workspace for at least one small, one medium and one multi-repo feature.
- Record operator touches, questions, parks, spend and wall-clock against the targets in 4.6 and section 3.
- Documentation in the house style: README as gateway, INSTRUCTIONS as the operating reference, DESIGN for rationale. No mermaid.
- Retire v1.
- Decide the deferred list.

---

## 8. Deferred from the first version

| Item | Why it waits |
|---|---|
| In-repo state mode | Doubles every path rule and the footprint test matrix. Add after the external store has carried a multi-repo feature. |
| MCP discovery adapters; inferred contract-key edges | Static list and one command cover the need. Interface is fixed now. |
| Codex, or any non-Claude agent loop | U11. The spawn and usage seam is kept so it can be added. |
| A second operator on one state home | U16. Records carry an `operator` field, always `local` for now. |
| Tier escalation as a failure step | Needs calibration data first. |
| Parallel tasks and parallel role agents | One actor per worktree is what makes attribution deterministic. |
| Mutation testing, diff coverage, any tool the repo does not already use | They need configuration or leave state in the working tree. |
| Pushes and pull requests | U15: the operator's. Commits are in (4.13), on request only. |
| More than one medium or large feature per repo | Concurrency rules first. |
| Running on macOS, raw Linux and native Windows | U17. Built on WSL2 first behind the portability seam (4.16); each platform gets its run in Phase 7 when a machine exists. Native Windows also needs its own shim and the Windows side of the seam. |
| A separate test-author per task | The builder writes tests; the lock and the judge guard them. Returns for slice-level acceptance tests if the beta shows the need. |

---

## 9. Open questions for the operator — answered

All seven were answered on 2026-12-06 and are recorded as U11–U16 in section 1. What each changed:

| Question | Answer | Effect |
|---|---|---|
| 1 OpenAI models | Ignore; Codex later | HTTP judge dropped; spawn and usage behind one seam (4.5). |
| 2 Main-session model | Opus 5.5, medium; operator may differ | Conductor is most of the bill; thresholds from cache-rewrite cost; drift warns (section 3, 4.3, 4.12). |
| 3 Base and fetching | Remote default branch; janus fetches | Background fetcher, two wait points, push detection narrowed to feature branches (4.8, 4.9). |
| 4 Small changes | Never on the default branch; ask whether a worktree is needed when on another branch | Invariant plus in-place mode in Phase 2 (4.8, 4.13). |
| 5 Who commits | Operator, or janus on request | `Approve and commit`; never push (4.13). |
| 6 Sharing | Single operator for now | `operator` field kept (section 8). |
| 7 Python floor | 3.11 | `tomllib`; no 3.9 runs (4.9). |

Decisions taken while writing the spec, all accepted by the operator on 2026-12-06, are folded into the sections above and listed in the spec's decision record (section 2).

Nothing is open. The platform question was answered as U17: WSL2 first, macOS after a working implementation, raw Linux and Windows when machines exist.

---

## 10. Risks

| Risk | Mitigation |
|---|---|
| The weak model cannot do a role at all. | Calibration before a routing entry is trusted; strong planner; code-carrying orders. |
| Undocumented surfaces change (transcript format, workflow behaviour). | Self-tests in the doctor; payload fixtures per version; fallbacks named in 4.12. |
| Managed policy blocks plugin hooks. | Phase 0.13 before any build. If hooks are managed-only, the plugin must be distributed as managed. |
| Pushback becomes nagging. | Admission test, topics, interactive budget, metrics, and the touch targets as beta exit criteria. |
| Scope: this is about 13k lines across seven phases, with Phase 1 the largest at about 3.8k. |
| A weak builder burns turns on the shell guard rails. | Calibrated in Phase 2; the `cd` rule is relaxed if probe 0.18 shows the platform sets the directory. | Every phase ships something usable; phases 4 and 6 can slip without blocking single-repo use. |
| Janus now writes to the operator's repositories in three new ways: a fetch, a commit on request, and in-place edits. | Each is the operator's explicit choice or the narrowest form of it: one fixed fetch command, a commit only as its own answer, in-place only on a clean non-default branch with recoverable rollback. |
| The conductor's cost depends on operator pauses. | Measured in the Phase 1 live run; rotation thresholds in the model profile. |
| A platform behaves differently in a way WSL2 cannot show. | Everything platform-specific is behind one seam from the start (4.16); the platform runs come before the beta features in Phase 7. |
| Hook latency on every tool call in a bound session (about 60 ms per call measured for a Python start). | Shell fast path; do work at order and stop events, not per call. |
