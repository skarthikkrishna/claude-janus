# Janus v2 — rewrite plan

Status: plan agreed in outline on 2026-12-06; nothing built yet.
Branch `janus-v2`, cut from `main` at `c6d1ec7`. v1 stays on `main` until v2 passes beta (Phase 7), then is retired.

**How to use this file.** A new session should read sections 1–4, then start at Phase 0 in section 7. Section 9 lists what the operator still has to answer. Evidence behind the claims here is in `scratch/v2-recon/` (gitignored, so it may be absent on another machine; this file is written to stand without it).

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

Cost at list prices **[estimate]**: a bug-fix-sized change is about 0.01–0.03 USD on the weak tier; a 12-task feature about 0.2 USD all-weak or 2.5–3 USD with a strong planner and reviewer; a 30-task feature about 1 USD or 8 USD. A heavy month for one operator is roughly 1–14% of the cap. The cap is not the binding constraint. Operator attention is. Money goes wrong in four specific ways: the main session left on an expensive default model, unbounded strong-tier re-runs, the weak model's price step above 100k-token prompts, and a cap shared with other use.

---

## 4. Architecture

### 4.1 Principles

1. **The harness holds the plan; a model holds one step.** No model is trusted to remember where the work is.
2. **State advances on hook events. Hook processes are the only writers.** The `janus` command on the PATH is read-only.
3. **Fail closed by construction.** The next action is released by hook code. If the hooks are not running there is no plan to follow, and the run halts with "run `janus doctor`".
4. **Reconcile against git objects, never against shell parsing.** v1 tried to gate Bash with regexes and was bypassed with `tee`.
5. **No model inside a gate.** Freshness, checks and reconciliation are deterministic and cost no tokens.
6. **Spend tokens to save operator attention,** not the other way round.
7. **Nothing in a target working tree, and nothing on its remote.**

### 4.2 Layout

Plugin (this repository):

```
.claude-plugin/plugin.json
bin/janus              sh shim to the read-only CLI
lib/janus/             python3 stdlib package: store, machine, hooks, graph, pack, meter, doctor
hooks/hooks.json       every event calls hooks/shim.sh <event>
hooks/shim.sh          unbound session: exit 0 in about a millisecond; bound: exec python
agents/                lean role agents (section 4.5)
skills/janus/SKILL.md  the one front door, about 1k tokens
workflows/slice.js     the grant driver (section 4.4)
tests/
```

State home, default `~/.janus/<workspace>/`, relocatable with `JANUS_HOME`:

```
workspace.json         repos: id, normalised remote, role, external-consumers flag, base ref, branch pattern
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
- At bind, the hook checks the session's resolved model and effort against the configured conductor tier and refuses or warns on drift.

### 4.4 Control flow

States: `intake → sized → spec → spec_approved →` per slice `( design → plan_approved → build → converge → slice_ready ) → ship_prep → awaiting_external → done`, plus `parked(reason, resume_state)` and `abandoned`.

Two drivers move work forward. Neither holds state.

- **Dialogue driver: the main session.** Operator-facing steps only: intake, questions, approval cards, status. In stepwise mode it also dispatches one task at a time. Its tool use in a bound session is an allowlist: read-only `janus` commands, an authorised `Agent` spawn of a janus role, the `janus:*` workflow, and the pending `AskUserQuestion`. Everything else is denied with one line naming the single legal next action.
- **Grant driver: the plugin workflow `janus:slice`.** One run is one grant is one slice. The script holds the loop; intermediate results never enter the main session. The script proposes and the hooks dispose: every role agent's first action is `janus order <token>`, and the CLI refuses any order that is not the currently authorised one.

Work orders:

- The design step emits context pointers per task: path, line range, blob sha, reason (one exemplar, the signatures involved, the test fixture).
- `janus order <token>` prints the compiled order: about 1.5k tokens of instruction plus at most about 2.5k tokens of inlined code. It fails, and never truncates, on sha drift or over-budget.
- The spawn prompt is the token and nothing else, so no model can paraphrase or bloat an order.

Completion:

- A role agent ends with a small typed status: `done`, `needs_decision`, `needs_context`, `test_defect`, `env_blocked`, `turn_cap`, `wrong_output`.
- The `SubagentStop` hook validates it, ingests drafts from the agent's draft directory, runs the task's checks with a time box, reconciles the tree, records spend, and writes the ledger.
- On a failed check the hook blocks the stop once, with an excerpt of at most 600 characters. That is the retry-with-feedback step, at no respawn cost.
- A `Stop` hook continues the main session only while a grant is active and the pending action is not operator-facing, with a bounded counter.

### 4.5 Roles and routing

Six lean roles, each a plugin agent with narrow tools, `omitClaudeMd`, and a turn cap:

| Role | Does | Tier | Tools |
|---|---|---|---|
| planner | spec draft, slice design, task list (three different work orders) | strong | read, write to its draft dir |
| reviewer | challenge at spec and design; converge per slice | strong for challenge, mid for converge | read |
| builder | tests and code for one task | weak, low effort | read, edit, shell in its worktree |
| judge | one verdict on one diff | weak, calibrated | read |
| runner | relays the authorised plan to the workflow script, ids only | weak, low effort | shell (read-only janus) |
| cartographer | knowledge cards for a repo on first touch | weak or mid | read |

Scouting is CLI queries over the graph and `git grep`, not an agent.

Routing:

- Two tiers, economy and strong, times effort. Each role file pins a model alias and an effort in frontmatter.
- Opaque enterprise model ids are mapped where the enterprise already controls them (managed settings), not in spawn rewrites.
- `janus doctor` reads the resolved model from a calibration spawn and stores a profile per resolved model: price classes, the prompt size where pricing steps up, context thresholds.
- With one model available, tiers collapse to effort only.
- A routing entry is trusted only after a calibration run (section 4.10).

A non-Anthropic weak model has no supported route into a Claude Code agent loop. v1 runs Claude models in the loop. An optional single-shot judge backend can call an enterprise endpoint over HTTP from the hook process; it is off by default. See open question 1.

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

Targets for operator touches: small change at most 3, 12-task feature 12–15, 60-task feature 35–40.

### 4.7 Approvals (U10)

- **Primary channel: an approval card.** The hook authors the `AskUserQuestion` content: a digest of the artifact (headings, decision list, counts, path, hash), with the artifact opened for the operator. The answer is captured by `PostToolUse`. Sub-agents do not have the tool, and no permission mode answers it.
- **Typed fallback `approve <gate>`:** accepted only as a whole message matching an exact grammar, for the pending gate at the current epoch, and only when the transcript row for that prompt shows operator origin. It is enabled only if the doctor's provenance self-test passes on the installed version.
- Any change to an artifact bumps the gate epoch and voids a pending card.
- Never: first-word matching, or approval through any CLI verb.

### 4.8 Reconciliation

Per task:

- Record the base tree. `HEAD` must stay at the base until the operator or the harness commits.
- Compute the worktree's tree with a temporary index outside the repo (`GIT_INDEX_FILE`, `add -A`, `write-tree`). This exposes files hidden with assume-unchanged or skip-worktree, which plain `status` and `diff` miss **[probed by a review agent]**.
- Changed paths must be inside the task's ownership set or declared as new. Stash refs unchanged. Other registered repos unchanged.
- Tests are locked by hash at first green; the builder cannot edit them afterwards.
- A hand edit by the operator inside a feature worktree raises one adopt-or-exclude question.
- The snapshot tree doubles as the rollback point for a retry. It writes unreferenced objects into the repository's local object store; nothing reaches a remote.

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

The standard library has no YAML or HCL parser and has TOML only from Python 3.11. Bundled subset readers cover what is needed; a file that cannot be parsed yields an explicit `unparsed` fact, never silence.

**Fan-out is tri-state:** known, verified none, unknown. A repo with the provider role or the external-consumers flag arms compatibility checks whatever the graph says.

**The freshness gate (U9).** `fresh(scope)` runs inside the hook before any order is issued: investigate, spec, design, pack, check.

- Scope is the feature's repos plus their graph neighbours.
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
| Harness | Hook contract tests against recorded payloads per Claude Code version; a file-inventory test that asserts zero footprint; state-machine property tests; meter reconciled to within 5% of the reported session cost; start-up token budget per role; replay scenarios. Linux and macOS in CI. | Calibration sets per (role, model, effort): builder on 10 seeded tasks, judge on 20 seeded diffs, reviewer on 5 specs with seeded gaps, runner relaying ids 200 times without alteration. |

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
- **Context:** grants run as workflows, so the main session grows by a small constant per slice. The sensor reads usage from the transcript behind a schema self-test, with hook-kept byte counters as fallback. Thresholds are absolute token counts per resolved model, set below that model's price step. Past the hard threshold new spawns and workflows are denied and the operator is told to start a new session. `/janus` in the new session rehydrates from the ledger in about 800 tokens. No model writes the handoff.
- **Budget (U3):** a monthly USD meter per workspace, at list price by class, de-duplicated by message id, covering the main session too. Projected cost is shown at sizing. Strong-tier runs are count-capped per stage. Gates at 80% and 100% of the configured share. A spawn whose usage cannot be read is charged its role ceiling, never zero.

### 4.13 Worktrees and shipping (U4)

- One worktree per repo per feature under the state home, created by the harness with `git worktree add`, on a branch named by a pattern the operator gives once. No janus-specific prefix.
- A provisioning recipe per repo (ignored files to copy, a setup command) is captured and verified at first use. Failure is `env_blocked`, not a builder problem.
- Every role agent works only inside janus worktrees, so repository instruction files behave the same for all of them.
- The first version ends at ship prep: staged path lists, check results, a commit message in the repo's own convention with no harness reference, and the exact commands. The operator commits and raises the pull request.
- One medium or large feature per repo at a time, plus small fixes in their own worktrees.
- Abandoning a feature removes its worktrees and local branches and archives its state.

### 4.14 Operator surface

- `/janus` starts, resumes or binds. With several features open it asks which.
- Cards to answer.
- Plain verbs handled by the hook itself: `go`, `stop`, `status`, `undo <id>`, `why <id>`, `defer <id>`, `scope: <text>`.
- Any other free text reaches the main session, and nothing is recorded under the operator's name without a confirm card.
- Status the operator can actually see: hook `systemMessage` (not model context), the session title, and `janus status` in any terminal. v1's banner went to the model; on desktop and IDE the operator never saw it.

Presets survive from v1 and stay per feature, separate from autonomy. `prototype`: no challenge, judge at slice only. `standard`: as described here. `strict`: agent reviewer on every task.

### 4.15 What the design can honestly claim

The threat is a weak model cutting corners and a tired operator, not an adversary.

- **Prevents:** accidental or incorrect approval, including from background agents and scheduled prompts; writes outside a task's files through file tools; a run that looks gated while hooks are dead.
- **Detects:** shell-side changes at the next checkpoint; a damaged ledger.
- **Does not stop:** a model that deliberately attacks the harness as the same OS user. A hook entry point can be fed a forged payload from the shell. The optional hardened profile turns on the Bash sandbox for an OS-level boundary.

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
| The test-baseline discipline | Extended with payload fixtures per Claude Code version and a macOS/Linux matrix. |

| Dropped | Why |
|---|---|
| `.janus/` in the repo, its `.gitignore`, `scripts/checks/`, the CLAUDE.md stanza, copy-mode install | N4. |
| Nine stage skills, about 12.5k tokens of prose per full run | N3, M1. Replaced by role agents and compiled orders. |
| One linear stage per feature with verify at the end | N1, N9. |
| Bash regex gating as a boundary | Bypassed in testing. Replaced by reconciliation. |
| sh + jq | U8. |
| "Never keep a standing inventory" | N6 reverses it. The store is an index with evidence and staleness, queried on demand, not prose. |
| A model-written handoff | Resume is derived from the ledger. |

---

## 6. v1 defect fixed during planning

v1's `SessionStart` hook crashed on Linux whenever the handoff file had a header timestamp: it tried the BSD form of `stat` first, and GNU `stat -f` prints filesystem information before failing. Three of 122 baseline checks failed, and one of the others passed only because an empty output contained no warning.

- **Fix:** GNU form first, plus a numeric guard. The two timestamp checks now fail when the hook emits nothing. With the bug reintroduced they report two failures where there was one.
- **Result:** 74/74, 20/20 and 28/28 on Linux.
- **State:** committed on this branch as `1d36435`, kept as its own commit so it can be cherry-picked to `main`. v1 as installed from `main` does not have the fix until that happens.

v2 removes the class of bug rather than the instance: Python's `os.stat`, CI on both platforms, a heartbeat file per hook so `janus doctor` can tell idle from dead, and tests that treat empty output as failure.

---

## 7. Phases

Each phase ends with something that runs and a test that proves it. Sizes are rough.

### Phase 0 — Probes and `janus doctor`

Nothing else starts until the forks below are decided. Each probe is a yes/no question with a small dump-hook plugin; the planning probes in `scratch/v2-recon/` are the template.

| # | Question | Decides |
|---|---|---|
| 0.1 | Does a hook exit 2 still deny under bypass, auto, accept-edits and don't-ask modes, in the main thread and in a sub-agent? | Whether a bound session must refuse those modes. |
| 0.2 | Can `PreToolUse` replace an `AskUserQuestion`'s content and still show the dialog? What does `PostToolUse` carry for a click, for free text, and for a timeout auto-close? On terminal, desktop, IDE. | Approval card as primary channel. |
| 0.3 | Is the transcript row for a prompt present when `UserPromptSubmit` fires? What are its provenance fields for a typed prompt on each surface, a scheduled prompt, a cross-session message, a message posted to the session's own socket? | The typed fallback and the verb router. |
| 0.4 | Is `systemMessage` shown to the operator and kept from the model on desktop and IDE? Does the session title update? | The operator status channel. |
| 0.5 | Does `onFailure: "block"` block when the hook command cannot start, in the main thread and in sub-agents? | The fail-closed mechanism (otherwise the nonce alone). |
| 0.6 | Can `PreToolUse(Bash)` append a nonce to `janus order` through `updatedInput`, including inside workflow agents? | Hook-released orders. |
| 0.7 | Does `SubagentStart` context reach the agent's first request? Does a `SubagentStop` block feed its message back and continue the agent? How long may that hook run? | Check-in-hook and retry-in-context. |
| 0.8 | Can `PreToolUse(Workflow)` set the script's `args`? Can a workflow agent work in a directory outside the session's? Is a resume visible to the hook? | Grant-driver details; whether the runner role is needed. |
| 0.9 | Does a hook allow suppress prompts for edits and shell in a worktree outside the session directories, for main, sub-agent and workflow agents? Does any consent write into a repo? | Worktree location; N4. |
| 0.10 | Does a repo's instruction file load into an `omitClaudeMd` agent when it reads files under the session directory, and in an external worktree? | Uniform start-up cost. |
| 0.11 | Do hook processes see the same `PATH` and toolchain variables as the Bash tool on desktop and IDE? | Where checks run. |
| 0.12 | Does the context sensor self-test hold, and what does usage look like for a gateway-routed model? | Sensor and meter. |
| 0.13 | Managed policy: hooks restricted to managed sources, model allowlist, sandbox, disabled tools, minimum version, how the plugin is distributed. | Install route; doctor checks. |
| 0.14 | Does file locking and atomic rename behave on the chosen state-home path? | Ledger safety. |

Already answered during planning: see section 3.

Deliverables: `janus doctor` (all of the above as checks, plus python version and hook heartbeat), a probe report committed under `tests/probes/`, and a short decision record for each fork.

### Phase 1 — Walking skeleton (about 1,500 lines)

One small change, one repo, end to end.

- Store, ledger, state-root resolver, session binding, shell shim, hook entry.
- Worktree creation and provisioning recipe.
- One builder agent, order token, `SubagentStop` running one acceptance command, reconciliation, eval card.
- Approval card at the diff.
- Zero-footprint inventory test.

Exit: a real one-file fix reaches an approved diff in at most three operator touches, with `git status` in the main checkout unchanged and the inventory test green on Linux and macOS.

### Phase 2 — Orders, roles, meter (about 1,500 lines)

- `pack` with context pointers; fail-not-truncate.
- All six role files; turn caps; typed statuses; test lock.
- Judge, with its pack.
- USD meter and its reconciliation test.
- Calibration harness, and first runs for builder and judge.

Exit: start-up token budgets hold per role; meter within 5%; builder completes at least 8 of 10 seeded tasks on the weak tier with code-carrying orders.

### Phase 3 — Pushback and approvals (about 1,200 lines)

- Planner and reviewer orders for spec.
- Question ledger, admission test, topics, defaults card, decision records with supersession, `undo`.
- Approval epochs; the verb router; delegation label and standing policy; irreversible-class detection.

Exit: on five recorded specs the reviewer finds at least 80% of seeded gaps with at most three unseeded P0/P1 items; a scripted background agent and a scheduled prompt both fail to approve.

### Phase 4 — Workspace, graph, freshness (about 2,500 lines)

- Registry; extractors for the four ecosystems; subset readers; `unparsed` facts.
- Operator list and command adapters; fan-out tri-state.
- `fresh()` with base layer and overlay; freshness stamp on orders.
- Lazy command and test cards; cartographer; stale-card withholding.

Exit: on a fixture workspace of 12 repos, edges match a hand-written expectation; freshness stays inside its time budget; a commit, a pull, a branch switch and an uncommitted manifest edit each produce exactly the targeted update.

### Phase 5 — Slices, grants, the workflow driver (about 1,200 lines)

- Slicing; the slice grant; `workflows/slice.js`; the `Stop` hook; the runner if Phase 0 says it is needed.
- Converge. Context sensor, thresholds, refusal and resume.

Exit: a 12-task feature runs as two grants with the main session growing by less than 2k tokens per slice, and a forced rotation resumes correctly from the ledger alone.

### Phase 6 — Multi-repo features and compatibility (about 1,500 lines)

- Features that own tasks in several repos; one worktree and branch each; provider-first ordering.
- Exported-surface diff; the compatibility obligation; consumer search and operator-supplied consumer builds; `awaiting_external`.
- Ship prep per repo.

Exit: a change to a shared library with two consumers in the fixture workspace is blocked until the obligation is discharged, and ships provider first.

### Phase 7 — Beta and retirement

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
| A non-Anthropic model in the agent loop | No supported route. HTTP judge backend only, off by default. |
| Tier escalation as a failure step | Needs calibration data first. |
| Parallel tasks and parallel role agents | One actor per worktree is what makes attribution deterministic. |
| Mutation testing, diff coverage, any tool the repo does not already use | They need configuration or leave state in the working tree. |
| Harness-made commits, pushes and pull requests | U6 stops before commit. |
| More than one medium or large feature per repo | Concurrency rules first. |
| Native Windows | Hook and locking semantics differ. Linux, WSL2 and macOS only. |
| A separate test-author per task | The builder writes tests; the lock and the judge guard them. Returns for slice-level acceptance tests if the beta shows the need. |

---

## 9. Open questions for the operator

1. **OpenAI models.** How would the lowest OpenAI model be reached: an enterprise gateway that Claude Code can be pointed at, a separate agent CLI, or an HTTP endpoint only? The plan assumes Claude models in the agent loop and an optional HTTP judge.
2. **Main-session model.** The main session's model is whatever the operator's session uses, and an enterprise default may be the most expensive tier. Which tier should the conductor be pinned to?
3. **Base ref and fetching.** Should the graph's base be the last-fetched remote default branch, and may janus run `git fetch` on its own before the freshness gate, or only on request?
4. **Small changes.** Always in a worktree (uniform, one-off provisioning cost per repo), or in place on a clean checkout?
5. **Who commits.** The plan ends at ship prep with the operator committing. Should a later version commit after an approval card?
6. **Sharing.** A state home that is a git repository invites a second person. Is this single-operator?
7. **Python floor.** Is 3.11 available on every machine, or must 3.9 be supported?

---

## 10. Risks

| Risk | Mitigation |
|---|---|
| The weak model cannot do a role at all. | Calibration before a routing entry is trusted; strong planner; code-carrying orders. |
| Undocumented surfaces change (transcript format, workflow behaviour). | Self-tests in the doctor; payload fixtures per version; fallbacks named in 4.12. |
| Managed policy blocks plugin hooks. | Phase 0.13 before any build. If hooks are managed-only, the plugin must be distributed as managed. |
| Pushback becomes nagging. | Admission test, topics, interactive budget, metrics, and the touch targets as beta exit criteria. |
| Scope: this is 9–10k lines across seven phases. | Every phase ships something usable; phases 4 and 6 can slip without blocking single-repo use. |
| Hook latency on every tool call in a bound session (about 60 ms per call measured for a Python start). | Shell fast path; do work at order and stop events, not per call. |
