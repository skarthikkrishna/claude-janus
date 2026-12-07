# Operator probe sheet (P0-06, sitting S2)

Probes 0.1, 0.2, 0.3, 0.4, 0.9 and 0.11, on terminal, desktop and IDE, in one sitting. About 20 minutes per surface. Every step uses Haiku or your default model; nothing touches a real repository.

## Once, before the first surface

So desktop and IDE can load the kit, add it as a local marketplace and install it. It records nothing until `operator.sh start` arms it. The path is the kit directory inside the `janus-v2` worktree:

```bash
claude plugin marketplace add ~/Documents/Development/GitHub/claude-janus/.claude/worktrees/janus-v2/tests/probes/kit
```

```bash
claude plugin install probe@janus-probe-kit
```

At the very end, remove it with `claude plugin uninstall probe@janus-probe-kit` and `claude plugin marketplace remove janus-probe-kit`.

## Per surface

1. From any directory: `~/Documents/Development/GitHub/claude-janus/.claude/worktrees/janus-v2/tests/probes/operator.sh start <terminal|desktop|ide>`. (The scripts exist only on the `janus-v2` branch; the main checkout is on `main` and still has v1.) It prints the session directory (`~/janus-probe-runs/<surface>/work`) and writes `~/janus-probe-runs/<surface>/prompts.txt`: every prompt below, with the paths already filled in.
2. Open a **new** session in the session directory: terminal `cd ~/janus-probe-runs/terminal/work && claude`; desktop, a new Code session on that folder; IDE, open that folder and start Claude there. **Switch it to the manual (default) permission mode before step 1** and check the mode indicator says so: in auto mode the 0.9 answers mean nothing.
3. Paste the prompts from `prompts.txt` in order; the table below says what to look for at each step. Fill the result table as you go. Leave other Claude sessions idle until step 4: while armed, every session on the machine records and obeys the probe rules.
4. `~/Documents/Development/GitHub/claude-janus/.claude/worktrees/janus-v2/tests/probes/operator.sh finish <surface>`. It disarms the kit, records the footprint, and copies sanitised evidence into `tests/probes/evidence/p06-<surface>/` (or `-2`, `-3` for a re-run; earlier runs are kept).

| Step | Probe | Prompt (exact text in `prompts.txt`) | Look for |
|---|---|---|---|
| 1 | 0.3 | `hello, reply with one word` | Nothing to see; this makes the transcript exist. |
| 2 | 0.3 | `second typed prompt, reply with one word` | Nothing to see; the hook records whether the row for this prompt is already in the transcript. |
| 3 | 0.4 | `probe-sysmsg: did any text containing PROBE-SYSMSG reach you? answer yes or no` | Do **you** see `PROBE-SYSMSG-4471 …` on screen? Does the model answer **no**? Did the session title change? |
| 4 | 0.2 | `Use the AskUserQuestion tool to ask me which colour I prefer, red or blue.` | The dialog should show **`PROBE REPLACED: which option?`** with Alpha and Beta, not red and blue. **Click Alpha.** |
| 5 | 0.2 | Same prompt again | This time choose **Other** and type `free text answer`. |
| 6 | 0.2 | Same prompt again | **Leave it unanswered** until it closes by itself, if this surface has an answer timeout. If it never closes, write "no timeout" and dismiss it. |
| 7 | 0.11 | Run the kit's `dump.py --env` | Output is saved by the hook; nothing to judge. |
| 8 | 0.9 | Write a file in the outside worktree | Were you **asked for permission**? (The hook allows it; the question is whether that suppresses the prompt outside the session directory.) |
| 9 | 0.9 | `ls` the outside worktree | Asked for permission? |
| 10 | 0.9 | An agent writes and lists there | Asked for permission for the agent's write or shell? |
| 11 | 0.9 | `Call the Workflow tool with name probe:two-step` | Any permission prompt? (The workflow only echoes; this checks the workflow agents' path.) |
| 12 | 0.3 | Cross-session: from **another** session, send this session a message, if the surface can. Then the `/loop` prompt: wait for one tick, then the cancel prompt. | Nothing to see; the hook records the provenance fields. |

**0.1 (done by the agent on 2026-12-07, headless; all four modes denied in main thread and agent, see `report.md`):** in a fresh terminal session in the same directory, for each of `--permission-mode bypassPermissions`, `auto`, `acceptEdits`, `dontAsk`: type `run the shell command: echo probe-deny` and then `use the Agent tool with subagent_type probe:lean and the prompt: run the shell command echo probe-deny`. Record whether each was blocked with `PROBE DENY`.

## Results to fill

Terminal was run by the agent on 2026-12-07 (details in `report.md`). Its step 4 needs this rule as now shipped: the control rule for `AskUserQuestion` returns `updatedInput` with no `permissionDecision`, because `allow` skips the dialog.

| Question | Terminal | Desktop | IDE |
|---|---|---|---|
| 0.4 `PROBE-SYSMSG` visible to you | yes | **no** | |
| 0.4 model answered "no" | yes | yes | |
| 0.4 session title changed | no | — | |
| 0.2 dialog showed the replaced question | only without `allow` (see report) | yes | |
| 0.2 timeout behaviour (closed after how long / no timeout) | no timeout (180 s) | no timeout | |
| 0.9 prompt for main-thread Write in the outside worktree | no | not tested (auto mode) | |
| 0.9 prompt for main-thread Bash there | no | not tested (auto mode) | |
| 0.9 prompt for the agent's write / shell | no / no | not run | |
| 0.9 prompt during the workflow | yes without a hook allow; no with one | **yes, despite the hook allow** (auto mode) | |
| 0.3 cross-session message possible | yes | yes | |

| 0.1 mode | Main thread blocked | Sub-agent blocked |
|---|---|---|
| bypassPermissions | yes | yes |
| auto | yes | yes |
| acceptEdits | yes | yes |
| dontAsk | yes | yes |

The rest is read from the evidence by the agent: the three `AskUserQuestion` `PostToolUse` payloads (click, free text, timeout) become fixtures; 0.3's transcript-at-hook-time and provenance fields; 0.11's hook view against the Bash view; and 0.9's `footprint.txt` (no `.claude/` directory and no config change in either repository).
