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

## Not run here

| Probe | Why | Where |
|---|---|---|
| 0.1, 0.2, 0.3, 0.4, 0.9, 0.11 | Need the operator's hands on terminal, desktop and IDE | `operator-sheet.md` (P0-06) |
| 0.13, gateway half of 0.12 | Need a managed machine and a gateway | P0-07: not available yet as of 2026-12-06 |
| 0.10, local half of 0.12 | Start of Phase 2 (P2-01) | — |
