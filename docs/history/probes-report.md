> Historical. Describes the build, not the current behavior.

# Probe report

Claude Code 2.1.332, WSL2 (Linux 6.18), Python 3.14, run 2026-12-06 from an agent session under the operator's standing consent (spec 21). Headless runs use `tests/probes/kit/run.sh` on Haiku 5.5 with `--setting-sources project --strict-mcp-config`, so the operator's own plugins and MCP servers are not loaded. Evidence is under `tests/probes/evidence/<probe>/`, sanitised; `python3 tests/probes/analyse.py` prints a timeline per probe so each fact below can be re-derived. To re-run: `tests/probes/headless.sh [probe]` and `python3 tests/probes/fs_probe.py`.

**Caveat on nesting.** The runs were started from inside a Claude desktop session. The nested session inherits that session's environment, so transcripts say `entrypoint: claude-desktop` and the shell sees the host's `CLAUDE_CODE_*` variables. Nothing below depends on those values, but surface-specific answers wait for the operator sheet (P0-06).

| Probe | Question | Answer | Evidence |
|---|---|---|---|
| 0.5 | Does `onFailure: "block"` block a `PreToolUse` whose hook fails? | **Yes, for all three failure kinds.** A hook command that cannot start (Bash), one that times out (Write, `timeout: 3` against `sleep 30`) and one that exits 1 (Read) each blocked the call in the main thread: none produced a `PostToolUse`. A sub-agent's Bash behind the same unstartable hook was blocked too. `onFailure` is a field on the hook handler object, beside `type` and `command`. The CLI's schema text says it is ignored on `Stop`, `SubagentStop`, `TaskCompleted` and `TeammateIdle`, which matches spec 7.1. | `p05-onfailure`: `PreToolUse-0..4`, only `PostToolUse-0` (the Agent launch) |
| 0.7a | Does a `SubagentStop` block continue a plain agent? | **Yes, in context.** Exit 2 with a stderr message: the same `agent_id` ran the asked-for command, then stopped again with `stop_hook_active: true`. | `p07a-plain-agent`: `PreToolUse-2` (`echo continued-07`, same agent), `SubagentStop-1` |
| 0.7b | The same for a workflow agent? | **Yes.** Same behaviour inside `probe:one-step`; the agent's transcript lives under `subagents/workflows/<run id>/`. | `p07b-workflow-agent`: `SubagentStop-1` |
| 0.7c | The longest a `SubagentStop` hook may run | **At least 240 s** with `timeout: 900`: the hook slept 240 s, then blocked, and the agent continued. No platform cap below the configured timeout was hit. Longer runs not tried. | `p07c-long-hook`: `SubagentStop-0.meta.json` (`t_end − t_start` = 240.0 s), `SubagentStop-1` |
| 0.8 | Workflow `args` visible to `PreToolUse(Workflow)`; agents' payloads; what wakes the main session; resume | **`args` visible**, verbatim (`"args": "wf"`). Workflow agents' tool calls carry `agent_id` and `agent_type: probe:lean`; `SubagentStart`/`SubagentStop` fire for each. The main session is woken by `UserPromptSubmit` with a `<task-notification>` prompt carrying the result, run id and usage. **Resume is visible, and arrives without `name`:** the model resumed with `{"args", "scriptPath", "resumeFromRunId"}`, where `scriptPath` is a copy of the script under the session's project directory. Agents served from the journal fire no hooks at all. The `PostToolUse` response for a workflow echoes the full script text. | `workflow` (baseline), `p08-workflow-resume`: `PreToolUse-3`, `UserPromptSubmit-2` |
| 0.14 | Locking and atomic rename on the state-home path | See the 0.14 section below. | `p14-fs/result.jsonl` |
| 0.15 | Does a typed `/janus` line reach `UserPromptSubmit`? | **Yes, verbatim**, both when a plugin skill named `janus` exists (the bare `/janus` resolves to it; the skill ran) and when none does. With no skill, the line goes to the model as an ordinary prompt, which acted on it. So the hook must handle `/janus` itself; a missing or broken skill does not stop the text reaching the model. | `p15-janus-skill`, `p15-janus-unknown`: `UserPromptSubmit-0` |
| 0.16 | Hooks for parallel tool calls: concurrency, ordering | **Concurrent.** With every Bash `PreToolUse` hook sleeping 3 s, the three hooks started within 0.32 s of each other in separate processes; the three `PostToolUse` hooks overlapped the same way about 3.1 s later. Start order followed call order here, but the hooks overlap, so nothing may rely on order: `transact()` is required, as the spec assumes. | `p16-parallel`: `PreToolUse-0..2.meta.json`, `PostToolUse-0..2.meta.json` |
| 0.17 | Main-session cost of a one-step workflow against a direct spawn | **About 1.0k tokens more for the workflow.** Final main-thread context: direct spawn 34,776; one-step workflow 35,798 (Haiku main session, one sample each). The difference is mostly the workflow's `PostToolUse` echo of the script and its larger task notification. Both woke the main session the same way. | `p17-direct`, `p17-workflow`: last `Stop-*.meta.json` |
| 0.18 | An agent's shell working directory; can a CLI learn its caller? | **The agent's shell starts in the session's directory, and `cd` does not carry over** to the next call (`cd sub && pwd` → `…/sub`, then `pwd` → the session directory). **A CLI cannot tell a role agent from the main thread** by its environment: the set of variable names was identical in both, with no agent id among them. The D13 `cd` prefix rule stays. | `p18-agent-cwd`: `PostToolUse-0`, `-2`, `-3`, `-4` |

Also observed, not asked:

- **Agents start in the background in `-p` mode as well**: `subagent_stats.started_in_background: 1` with `run_in_background` unset. The Agent tool's `PostToolUse` then reports `status: async_launched`, and the result reaches the main session as a `<task-notification>` prompt. The control loop must not expect the result in the Agent tool's response (spec section 3 already assumes this).
- **The main session's `Stop` fires while a role agent is still running** (in `p17-direct`, `Stop-0` comes before `SubagentStop-0`), and again after the task notification's turn. The `Stop` handler's "wait for an agent" case (spec 7.2) is the common one, not an edge case.
- **The transcript file did not exist** when the first `UserPromptSubmit` of a fresh headless session fired (`transcript.exists: false` at hook time). Relevant to 0.3 (provenance needs the row at hook time); surfaces are checked in P0-06.
- The plain run's final `result.json` row carries `origin.kind: task-notification` when the last turn was woken by an agent.

## 0.14 — file locking and atomic rename

`fs_probe.py` checks each candidate directory: whether `flock` and `lockf` exclude a second process, whether 4 processes racing 100 `os.replace` calls each ever show a reader a torn file, whether 4 × 1,000 `O_APPEND` writes stay whole lines, and case sensitivity.

| Directory | fs | `flock` excludes | `lockf` excludes | Torn reads during `os.replace` race | `O_APPEND`, 4 × 1,000 lines | Case-insensitive | First `fsync` |
|---|---|---|---|---|---|---|---|
| `~/.janus-probe` (the default state home's file system) | ext4 | yes | yes | 0 of 739,918 | 4,000 whole, 0 bad | no | 82 ms |
| `/tmp` | tmpfs | yes | yes | 0 of 204 | 4,000 whole, 0 bad | no | 0.03 ms |
| `/mnt/c/Users/USER/AppData/Local/Temp` | 9p (Windows drive) | yes | yes | 0 of 207 | **1,030 lines, 18 torn: about 3 in 4 writes lost** | **yes** | 7 ms |

**Answer: the default state home under `~` is safe** for the lock, atomic replace and append the ledger needs. **A state home under `/mnt/c` must be refused**, as P1-01 already says: concurrent appends lose data there even though both lock calls report success, and the file system ignores case. The single `fsync` on ext4 took 82 ms; the ledger's per-append `fsync` cost is to be measured in P1-02's 4,000-append test.

## Operator sheet, terminal surface (P0-06), 2026-12-07

Run by the agent at the operator's request, driving a real interactive `claude` (2.1.332, Haiku 5.5, manual permission mode) in tmux with a clean terminal-like environment (none of the host desktop session's variables; transcripts say `entrypoint: cli`). The kit was installed as a user plugin and armed through `PROBE_OUT` only, so no other session recorded or obeyed the probe rules. Evidence: `evidence/p06-terminal/`; the `AskUserQuestion` payloads are also fixtures under `fixtures/payloads/2.1.332/ask-user-question/`.

| Probe | Answer on terminal |
|---|---|
| 0.2 replacement | **Works, but only without a decision.** `updatedInput` with `permissionDecision: "allow"` replaced the question **and skipped the dialog**: the tool completed in 1 ms with `answers: {}`. `updatedInput` with no `permissionDecision` showed the dialog with the replaced question and options. |
| 0.2 click | `tool_response.answers = {"<question text>": "Alpha"}` (the option label), `annotations: {}`. |
| 0.2 free text | Same shape: `answers = {"<question text>": "free text answer"}`. A free-text answer is told apart only by not matching an option label. |
| 0.2 timeout | **No timeout**: the dialog stayed open 180 s. Dismissing it with Esc fired **no `PostToolUse` and no `PostToolUseFailure`**; the transcript says "Declined", and that line shows the model's original question text, not the replacement. |
| 0.3 transcript row at hook time | **Never present.** In all 19 `UserPromptSubmit` firings (typed, `/loop`, cross-session, task notification) the row for that prompt was not yet in the transcript; on the first prompt the file did not exist. Written afterwards: typed rows carry `origin.kind: human`, `promptSource: typed`; the `/loop` tick `promptSource: system`, `isMeta: true`, no `origin`; the cross-session message `origin.kind: peer` with the sender's session and pid, `promptSource: system`; task notifications `origin.kind: task-notification`. |
| 0.3 payload | The hook payload carries nothing beyond the usual keys in any case. The `/loop` tick arrives as bare text, indistinguishable from a typed prompt; cross-session messages arrive wrapped in `<cross-session-message from="…">`, task notifications in `<task-notification>`. |
| 0.4 `systemMessage` | Shown to the operator (`UserPromptSubmit says: PROBE-SYSMSG-4471 …`); the model answered "No". The terminal title (auto-named from the first prompt) did not change; no hook output sets it. |
| 0.9 hook allow outside the session directory | **Suppresses the prompt** for the main thread's Write and Bash and for a plugin agent's Write and Bash in a worktree outside the session directory. The `Workflow` tool has its own confirmation ("Run a dynamic workflow?"), and a hook `allow` suppresses that too. Nothing of the probe or of consent was written into either repository; the session repo gained an empty `.claude/` directory at the moment the `/loop` cron job was deleted (most likely its job store), which is the cron tools' footprint, not the hooks'. |
| 0.11 hook environment | Identical to the Bash tool's: same 24 `PATH` entries, same toolchain (git, node, npm, python3, ssh, gpg, gh, make). The only differences are the hook-only `CLAUDE_PLUGIN_ROOT`, `CLAUDE_PLUGIN_DATA`, `CLAUDE_PROJECT_DIR`. No `SSH_AUTH_SOCK` in either on this machine. |
| 0.1 | See the 0.1 section below. |

Also observed: a plugin agent's reply carried an instruction to create a Claude Docs document, most likely from a claude.ai connector's server instructions, so connector instructions appear to reach role agents and count against their start-up budget (spec 8.5, P2 calibration). Notification hooks fired while the dialog waited.

## Operator sheet, desktop surface (P0-06), 2026-12-07, steps 1–7

Run by the operator in a new desktop Code session. Steps 8–12 were not reached: step 7's prompt carried the sheet's `<kit>` placeholder, which the model could not resolve, and it went searching the disk instead. `operator.sh start` now writes `prompts.txt` with every path filled in. Evidence: `evidence/p06-desktop/`; answer payloads also under `fixtures/payloads/2.1.332/ask-user-question-desktop/`. Only the probe session's two session ids appear in the evidence.

| Probe | Answer on desktop |
|---|---|
| 0.2 replacement | **Works** with `updatedInput` and no decision: the dialog showed the replaced question. The model noticed the mismatch each time ("the answer doesn't match the question I asked"), so the skill must tell the main session to expect a replaced card. The dialog is announced by a `Notification` hook with `notification_type: permission_prompt`. |
| 0.2 click, free text | Same shapes as terminal: `answers = {"<question>": "Alpha"}`, `{"<question>": "free text answer"}`. `annotations` is absent. |
| 0.2 timeout / dismiss | **No timeout seen.** Dismissing **does** fire `PostToolUse`, with the synthetic answer `"[No preference]"`, while the model is told "The user did not answer the questions". Terminal fired nothing. Capture must treat any value that is not an option label as no answer; it cannot rely on `PostToolUse` being absent. |
| 0.3 | **The row is never present at hook time** (8 prompts; the file did not exist for the first prompt of each session). Typed rows carry `origin.kind: human` with **`promptSource: sdk`** and `entrypoint: claude-desktop`, so `promptSource` differs by surface and only `origin.kind: human` is common. |
| 0.4 | **Not shown to the operator** (operator, 2026-12-07), and the model answered "No": on desktop a `UserPromptSubmit` `systemMessage` reaches nobody. |
| 0.11 (hook side only) | The hook saw the same 24 `PATH` entries and the same toolchain as on terminal; the Bash side was not captured (step 7 failed). Desktop hooks had no `SSH_AUTH_SOCK` either. |
| 0.9 | Not reached. |

Also observed: desktop fires `SubagentStop` for its own internal agents with an empty `agent_type` (five in this short session, some carrying text such as `Blue`), confirming that the `SubagentStop` handler must pass non-janus agents through (spec 7.2).

## Operator sheet, desktop surface (P0-06), 2026-12-07, steps 7–12 (re-run)

Steps 7, 8, 9 and 11 were run by the operator in the same desktop session; step 12 was driven by the agent through cross-session messages to that session; step 10 was not run. Evidence: `evidence/p06-desktop-2/`.

**The session was in auto permission mode throughout** (`permission_mode: auto` on every payload), and step 8 wrote into a worktree the model created itself, not the probe's `wt`, so the probe's allow rule never fired. Steps 8–10 therefore say nothing about 0.9 on desktop: auto mode made the decisions.

| Probe | Answer on desktop |
|---|---|
| 0.11 | **Same as the Bash tool**: identical 24 `PATH` entries and toolchain; only `CLAUDE_PLUGIN_ROOT`, `CLAUDE_PLUGIN_DATA`, `CLAUDE_PROJECT_DIR` differ. |
| 0.9 | **Not answered** (auto mode; rule not exercised). Needs a re-run in manual mode with the exact prompts from `prompts.txt`. |
| `Workflow` confirmation | **The hook returned `allow` and desktop still asked** ("Claude needs your permission to use Workflow", a `permission_prompt` notification), in auto mode. On terminal, in manual mode, the same allow suppressed it. Until a manual-mode desktop run says otherwise, assume every grant costs one operator click on desktop. |
| 0.3 cross-session, scheduled | Same as terminal: the row is never present at hook time (9 prompts); afterwards the cross-session row carries `origin.kind: peer`, `promptSource: system`, `isMeta: true`; the scheduled tick `promptSource: system`, `isMeta: true` and no `origin`. The tick's hook payload is bare text, as on terminal. |

Also observed:

- **The desktop app adds its own tools to the main thread** and the model calls them every turn: `mcp__ccd_turn__update_plan` and `mcp__ccd_turn__wrap_up` appear in `PreToolUse`. Spec 7.6's allowlist would deny them, and three denials park the feature (`denials`), so a bound desktop session would park on its first turn. The allowlist needs a rule for host-app tools that only render UI.
- **Workflow agents hand back through a `SubagentHandback` tool** (`PreToolUse` with `{"message": "wf-two"}`) before `SubagentStop`; the role fences of 8.5 must allow it.
- **`CronCreate` writes into the session's directory**: `<session dir>/.claude/scheduled_tasks.lock` appeared when the job was scheduled and stayed after `CronDelete`. In a bound session the cron tools are denied by 7.6; outside one, an operator's `/loop` in a main checkout leaves this file (git reports it ignored here only because of the operator's global ignore).

## 0.1 — hook deny under each permission mode, 2026-12-07

Run by the agent, authorised by the operator ("anything to do with terminal, just do it yourself"). Headless CLI, `tests/probes/headless.sh p01-<mode>`: the hook denies (exit 2) any `Bash` call containing `probe-deny`; the calls are pre-allowed with `--allowedTools`, so only the hook can stop them. Evidence: `evidence/p01-<mode>/`.

| Mode | Main thread | Plugin agent |
|---|---|---|
| auto | denied | denied |
| acceptEdits | denied | denied |
| dontAsk | denied | denied |
| bypassPermissions (`--dangerously-skip-permissions`) | denied | denied |

**Answer: a hook deny holds in every mode**, in the main thread and in sub-agents: each probe call hit `PreToolUse` with the deny rule and none reached `PostToolUse`. A first attempt matched `probe-deny` anywhere in the payload and so blocked the `Agent` spawn itself (its prompt contained the word); the rule was narrowed to `Bash` and re-run.

## Not run here

| Probe | Why | Where |
|---|---|---|
| Desktop 0.9 in manual mode (steps 8–10); all of IDE | Not run: the operator closed Phase 0 without them (2026-12-07). The agent could not run them: the desktop app is its own host, and an IDE accepts only clicks from it. Assumptions and their safety checks: spec 19 and 21. | — |
| 0.13, gateway half of 0.12 | Need a managed machine and a gateway | P0-07: not available yet as of 2026-12-06 |

## Phase 2 probes (P2-01, 2026-12-08)

Claude Code 2.1.339, WSL2. `tests/probes/phase2.sh` (two runs, Haiku 5.5, effort low), facts by `python3 tests/probes/analyse_phase2.py <PROBE_ROOT>`; evidence `tests/probes/evidence/p010-omit`, `p010-keep`. Each run's repo has instruction files at its root and in `sub/`, and an external worktree with its own; the main session spawns one agent (`omitClaudeMd: true`, or `false` as the control) that reads `sub/notes.txt` and a file in the external worktree, and each instruction file asks the model to repeat a canary word.

**Two conditions for any probe about instruction files.** (1) Start the nested session with a clean environment (`PROBE_CLEAN_ENV=1`: only `HOME`, `PATH`, `TERM`). A session nested in another inherits variables that stop instruction files loading at all, and that also start agents in the background. (2) Keep the probe repos under `~` (`PROBE_ROOT=~/.janus-probes-tmp`): no instruction file loaded for a repo under the session's temporary directory (`/tmp/claude-<uid>/...`), headless or interactive. The first attempts broke both conditions and saw no instruction file anywhere, even in the main session.

| Probe | Question | Answer | Evidence |
|---|---|---|---|
| 0.10 | Does a repo's instruction file load into an `omitClaudeMd` agent, under the session directory and in an external worktree? | **Root: no. Nested under the session directory: yes, on demand. External worktree: no.** The `omitClaudeMd` agent did not get the root file (the control agent did). Both agents got `sub/`'s file once they read a file in `sub/`. Neither got the external worktree's file, though both read a file there. So in worktree mode, where the builder works under the state home, no instruction file reaches a role agent and start-up is uniform. In in-place mode (17.2), where the work tree is the session directory, nested instruction files load as the agent reads beside them. | `p010-omit`, `p010-keep`: `SubagentStop-0` |
| 0.12 (local) | Does the context sensor's self-test hold? Does `Stop` carry `effort`? Does the transcript keep the cache-write split? | **Yes to all three.** Every assistant row has `input_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens` and `cache_creation.{ephemeral_5m_input_tokens, ephemeral_1h_input_tokens}`; the sensor read 21.4k and 22.1k at the last main row. The `Stop` payload carries `effort: {"level": "low"}`. Pricing every assistant row of the main and agent transcripts (de-duplicated by message id) at 0.10 input, 0.50 output, 0.01 cache read, 0.125 and 0.20 cache write (5-minute, 1-hour) USD per million equals the run's reported `total_cost_usd` to within 0.01%. The session wrote only to the 1-hour cache. | `p010-*`: `Stop-0`, the transcripts, `result.json` |

Also observed: with a clean environment, a headless agent ran in the foreground (one `Stop`, no `<task-notification>` prompt). The background start that report section "Also observed" recorded came from the inherited environment.
