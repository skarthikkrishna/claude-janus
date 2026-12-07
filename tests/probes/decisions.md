# Decision record per platform fork (P0-09)

Status: **partial**, 2026-12-06. The headless rows are decided from `report.md`. The rows waiting on the operator sitting (P0-06) are open, and so is P0-09 as a whole: it closes when every P1-blocking row below has a side.

One entry per row of spec 19. "Dead" means spec text that no longer applies; "Task" means the conditional work in P1-23 (a)–(e) or elsewhere that this turns on or strikes.

| Probe | Blocks | Side | Dead | Task | Status |
|---|---|---|---|---|---|
| 0.1 bypass and other modes | soft | — | — | — | open: P0-06 (operator alone) |
| 0.2 `AskUserQuestion` replacement, answer payloads | P1 | — | — | P1-23(b) verify mode: open | open: P0-06 |
| 0.3 transcript row at `UserPromptSubmit`, provenance per surface | P3 | — | — | — | open: P0-06. Headless: on a fresh session's first prompt the transcript file did not exist at hook time, so "absent means not operator" (7.4) must not stop a first `/janus`; binding needs no provenance (7.2). |
| 0.4 `systemMessage` operator-only | soft | — | — | — | open: P0-06 |
| 0.5 `onFailure: "block"` | soft | **Default (confirmed).** Blocks for an unstartable, timed-out or exit-1 `PreToolUse` hook, in the main thread and in agents. | None. | None. | decided |
| 0.7 `SubagentStop` block continues; hook duration | P1 | **Default: in-hook checks, in-context retry.** Continues plain and workflow agents; a 240 s hook was honoured under `timeout: 900`. | Spec 19 "other side" (detached checks, retry as a new attempt). | **P1-23(c) struck** for check time boxes up to 180 s (240 s tested, minus the 60 s margin of 7.1). Re-probe before a check time box above 180 s is approved. | decided |
| 0.8 workflow `args`, payloads, wake, resume | P1 | **Default: args verified** (`args` arrives verbatim in `PreToolUse(Workflow)`). | Spec 19 "other side" (runner role). | **Spec change needed in 7.6:** a resume arrives as `{scriptPath, resumeFromRunId, args}` with no `name`, and `script`/`scriptPath` can carry any script. Proposed rule: allow `Workflow` only with `name: janus:slice` and the grant's args, and deny any call carrying `script`, `scriptPath` or `resumeFromRunId` unless the run id is the grant's own recorded run and `scriptPath` is the copy the platform wrote for it. Agents replayed from the journal fire no hooks, so resumed work must be re-derived from the journal, not from hook events. | decided; 7.6 wording for the operator to accept |
| 0.9 hook allow outside session directories; no repo writes | P1 | — | — | P1-23(d) added-directory mode: open | open: P0-06 |
| 0.10 instruction files in `omitClaudeMd` agents | P2 | — | — | — | not run: P2-01 |
| 0.11 hook environment = Bash environment on GUI surfaces | P1 | — | — | P1-23(a) environment capture: open | open: P0-06. Headless (nested in desktop): hooks saw no `SSH_AUTH_SOCK` or `GPG_TTY`; same as the Bash tool there, to be compared per surface. |
| 0.12 context sensor; gateway usage | P2 | — | — | — | not run: local half P2-01; gateway half P0-07 |
| 0.13 managed policy | P7 (reported before P2) | — | — | — | not available yet as of 2026-12-06 (P0-07) |
| 0.14 locking and atomic rename | P1 | **Default.** `flock`, `lockf`, `os.replace` and `O_APPEND` are sound on ext4 under `~`. | None. | P1-01's refusal of a state home under `/mnt/c` is now evidence-backed: 9p lost about 3 in 4 concurrent appends and is case-insensitive. | decided |
| 0.15 `/janus` in `UserPromptSubmit` | P1 | **Default: bind there.** Arrives verbatim with or without a `janus` skill. | Spec 19 "other side" (bind by `janus open`). | **P1-23(e) struck.** Note for P1-06: with no skill installed the line also reaches the model as a plain prompt, so the hook must block or answer it, not rely on the skill. | decided |
| 0.16 parallel tool calls | soft | **Default: `transact()` makes order irrelevant.** Hooks for parallel calls run concurrently in separate processes. | None. | None. | decided |
| 0.17 one-step workflow vs direct spawn | P1 | **Proposed: default (two drivers).** A one-step workflow cost the main session about 1.0k tokens more than a direct spawn (35,798 vs 34,776 final context, one sample each, Haiku main). Over a 12-task stepwise run that is about 12k of extra conductor context. | If the operator prefers one driver: the direct-spawn path in P5-04 and its fork lines. | P5-04 keeps the stepwise driver. | proposed; operator to confirm |
| 0.18 agent shell directory; caller identity | P1 | **Default: `cd` prefix rule (D13); denials, not caller-specific output.** An agent's shell starts in the session directory and `cd` does not persist between calls; agent and main-thread environments carry the same variable names. | Spec 19 "other side" (relax the rule). | None. | decided |

Spec 19 carries a pointer to this file; its rows are rewritten in place when P0-09 closes.
