# Operating janus

The day-to-day reference: how gates behave, what happens when approved artifacts change, how sessions stay paced and recover, and what the hooks actually enforce. If you haven't run a feature through the pipeline yet, start with the [README](README.md)'s walkthrough.

## Gate semantics

Each stage has an exit gate with one of four policies:

| Policy | On stage exit without sign-off |
|--------|-------------------------------|
| `off` | No gate — proceed. |
| `remind` | One logged nudge, then proceed. |
| `park` | Block writes outside safe paths (docs, tests, `.janus/` files); wait silently for the operator to type `approve <stage>`. |
| `confirm` | Block and actively engage the operator in conversation until they sign off. |

The policies are ordered `off < remind < park < confirm`. The model is free to tighten a gate mid-feature, but it can't loosen one: loosening only happens when you literally type `gates <stage>=<policy>`, and a hook applies that before the model sees your message. The `requirements` gate is a hard floor at `confirm` — no preset or command can lower it, and neither can any request that routes through the model.

Sign-offs can't be forged for a similar reason: the approval never passes through the model at all.

<img src="assets/signoff-flow.svg" alt="Sign-off flow: you type approve design as a plain message; the UserPromptSubmit hook writes your sign-off and artifact hash to state.json; only then does the model's turn begin, with its own writes to sign-offs denied by PreToolUse." width="560">

## Amending after sign-off

Sign-offs store a content hash of what you approved: `requirements.md` for requirements, `design.md` plus `tasks.md` for design. If the artifact changes afterward — new scope arriving mid-build is the usual reason — the banner and `/janus:status` flag it until you either re-approve or revert.

<img src="assets/amend-loop.svg" alt="The amend loop: a signed artifact gets edited, the banner shows amended since sign-off, and it returns to signed either when you type approve stage or when the edit is reverted." width="700">

Ticking ledger checkboxes doesn't count as an amendment. The design hash normalizes checkbox state before comparing, so a normal build loop — even one interrupted by `/clear` — never trips the flag. Only real ledger edits do: task text added, changed, or removed.

The flag is advisory. It never blocks anything; its job is to make silent drift impossible. The build skill leans on it when scope arrives mid-build: the new item is appended to `requirements.md` under an `Amended` line, the flag comes up, you re-approve, and the addition becomes a ledger task of its own instead of quietly dissolving into work already in flight.

There are two staleness mechanisms, and that's deliberate. Both answer the same question — does this sign-off still describe reality? — just for different kinds of approval:

| Sign-off | It approves | Goes stale when | What happens |
|----------|-------------|-----------------|--------------|
| `requirements`, `design` | a **document** (content hash stored at approval) | the artifact is edited afterward (checkbox ticks exempt) | banner, status, the end-of-turn nudge, and every later stage `advance` all name it until you re-approve or revert |
| `verify`, `ship` | **evidence** of behavior (nothing meaningful to hash) | rework — `set-stage` moves back to-or-past the stage | sign-off nulled mechanically; re-earned through re-verify |

Deferring scope has a fixed vocabulary, so downstream stages can parse it instead of guessing. A deferred ledger task keeps its line, re-marked `- [~]` with an indented `deferred: <why> — follow-up: <pointer>`, and its requirement's coverage line in `design.md` flips to `deferred:`. Verify then reports the requirement as deferred rather than failed, and ship hands its review pass the recorded deferrals up front, so they come back as accepted risk instead of scope re-litigated from scratch. Only you can defer. And when something is built but its evidence has to wait, `deferred-verification:` marks exactly that — verify reports *built, evidence deferred* instead of treating the capability as cut.

## How build stays in sync with you

Under `standard`/`strict`, four behaviors keep the model paced to your attention instead of ahead of it (`prototype` runs autonomously):

- **You start each task.** After a task is ticked, the model ends its turn and names the next one. Grant a batch ("run through T8") and it runs — though any scope change, deferral, or handoff along the way re-arms the per-task stop, because answering a scope question is not the same thing as ordering the work.
- **Surprising failures pause for you.** The first check failure the model didn't predict stops the solo debug loop. It shows you the raw output and logs, lists its hypotheses with a confidence on each, and invites you in — you may know the gotcha cold.
- **Session boundaries are marked.** `/janus:handoff` sets a mechanical "awaiting `/clear`" flag: the banner shows it, and no new ledger task starts until you `/clear` or explicitly say continue. A question you ask in between gets answered, not treated as a green light to resume.
- **The running instance is yours to probe.** From the walking skeleton on, there's a live instance, and it's treated as a first-class artifact. Each tick's eval card names the exact probe command. The model won't invite you to test something against a process that predates it — it refreshes first, or hands you `sh scripts/checks/t1.sh` so you can. Your instance runs without auto-reload, so half-written code never reaches you mid-task, and any restart that would kill your sessions gets announced before it happens. The handoff snapshot records where the instance listens and how to refresh it, so it survives `/clear`.

## Time-boxed sessions

Some sessions run against a clock — a spike, a live demo, a pairing hour. The support for them grew out of two things that kept showing up in testing:

- **The model has no mechanical sense of scale.** Left to prose alone it will assert compliance while well over a limit, and it never notices wall-clock time at all. So the banner carries both signals: an elapsed clock (`· ⏱ 47m`) on every prompt, and a `⚠ req 164L>150L` flag when `requirements.md` outgrows its ceiling. The ceiling is 120 lines plus 10 per core FR (150 at the default core of three), and it scales because the core set is yours to size — a wide core legitimately needs more lines. The cure for overage is trimming prose, not quietly cutting scope.
- **Verification is the most expensive stage.** When the clock matters, `/janus:verify demo` reorders it around you instead of shrinking it. The system boots — via the walking skeleton's `scripts/checks/t1.sh`, never an improvised command — and the first thing printed is a one-screen checklist: requirement, copy-paste probe command, expected output. You're interacting within seconds while the model runs its own suite in the background, and the evidence block merges both result sets, each row labeled by who exercised it. A row neither of you exercised is reported UNVERIFIED, never PASS, and the audit-integrity checks always run in full. On a re-verify after a fix, only failed rows and touched code re-run; earlier passes carry forward with their timestamps.

## Parallel features: one worktree each

One pipeline per checkout — there is deliberately no multi-feature state schema. Hooks resolve state from the working directory, so each git worktree gets its own `state.json`, banner, and audit trail, and a parked gate in one worktree never blocks writes in another.

Merging back is clean by construction. `init` writes a `.janus/.gitignore` for the two files that must never merge: `state.json`, which answers "which feature, what stage, which gates" for this checkout only, and the `.hooks-observed` liveness stamp. Feature artifact directories are disjoint paths. `surfaces.md` stays tracked on purpose — two branches disagreeing about the system's surfaces is a real conflict a human should resolve. And since state is untracked, it never arrives via git either: a fresh worktree starts with its own `/janus:init` (a few seconds), and a merge can't overwrite the receiving checkout's state.

## What the hooks do

All enforcement is deterministic shell (`hooks/hooks.json`), keyed off `.janus/state.json`, which only hooks may write:

- **PreToolUse** (`gate-check.sh`): denies writes outside safe paths while a `park`/`confirm` gate is unsatisfied; denies `Edit`/`Write` to `state.json` and `audit.log`, plus best-effort matching of shell write routes to them (redirection, `sed -i`, `mv`/`cp`/`rm`); blocks `git commit/push/merge/tag` under a parked gate; and appends an unforgeable audit line per write, tagged with matched domains and test-assertion changes.
- **UserPromptSubmit** (`prompt-banner.sh`): injects the one-line stage banner into every prompt — feature, stage, ledger position, elapsed wall-clock, plus any advisory flags — and applies operator keystrokes (`approve <stage>`, `gates <stage>=<policy>`) before the model runs. The model never triggers this event, which is what makes sign-offs unforgeable. Sign-offs carry a content hash of the approved artifacts; a duplicate approve is acknowledged, not re-recorded.
- **Stop** (`stage-nudge.sh`): an end-of-turn nudge when the stage's exit condition is pending, naming every waiting keystroke — stale re-signs included — exactly once.
- **SessionStart** (`session-start.sh`): re-orients a fresh session from the feature's `handoff.md`, so `/clear` costs one keystroke instead of an hour of context rebuilding; clears the handoff boundary marker; and cross-checks the snapshot's header timestamp against the file's mtime, flagging one that was composed rather than read.

Hooks fail open, loudly. If a dependency like `jq` is missing, the hook prints a prominent stderr warning and steps aside rather than bricking your session — a disabled guardrail is never silent.

## Degraded mode (no hooks)

Detection is mechanical, never a model self-report. Every hook re-stamps a liveness file on each prompt and tool call; if the stamp is missing or more than ten minutes old, hooks aren't running, and `/janus:status` prints a loud, boxed **ADVISORY-ONLY** warning the model must relay verbatim.

Everything still works except the guarantees. The full pipeline, skills, and artifacts function without hooks — but parked stages, the requirements floor, and operator-only sign-offs become conventions the model is asked to honor rather than denials it can't bypass, and the audit log loses its unforgeable property. The env check can stamp a short advisory into the project's CLAUDE.md so future sessions know. To restore enforcement, run `bootstrap.sh` and start a new session from the project root.

## Troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| I typed `approve design` and nothing changed | It must be a plain message starting exactly with `approve <stage>` — not a slash command, not embedded in a sentence. Check `/janus:status`: the sign-off column shows a timestamp when it took. |
| The model refuses to edit my source files | A `park`/`confirm` gate is unsatisfied — this is the harness working. The banner names the gate; type `approve <stage>` when you're ready, or `/janus:gates` to see the table. |
| `/janus:*` commands don't exist | The plugin didn't load. Copy-mode installs need a trusted workspace + one `/reload-plugins`; headless/untrusted sessions need `claude --plugin-dir /path/to/this/repo`. Check with `claude plugin list`. |
| Status says ADVISORY ONLY but I installed hooks | Hooks haven't stamped the liveness file in this project yet (or >10 min ago). Start a fresh session from the project root; if it persists, the environment can't run hooks — see Degraded mode. |
| Banner shows `⚠ amended since sign-off` | Someone (you or the model) edited an approved artifact. Read the change, then `approve <stage>` to re-sign — or revert the edit. |
| `[janus] WARNING: jq not found` | Install `jq`. Until then enforcement is inactive (loudly — never silently). |
| I need to undo a stage | Rework is built in: `state-tool.sh set-stage <earlier-stage>` (backward only). Moving back to-or-past `verify` invalidates the verify/ship sign-offs — the evidence must be re-earned. Forward movement always goes through the gates. |
| Where's the resume command? | Deliberately absent. After `/clear`, SessionStart re-orients from `handoff.md` automatically, and routine build bookkeeping (ticking checkboxes) doesn't stale the design sign-off — so the happy-path restart costs zero keystrokes. If the banner *does* show `⚠ amended` after a restart, something real changed; the re-approve is the guardrail working, and no command will ever clear it for you. |
| The model stops after every build task | The `standard`/`strict` cadence — you start each task. Grant a batch ("run through T8") to let it run; any scope change re-arms the stop. |
| Banner shows `⏸ handoff written — awaiting /clear` | A snapshot was taken and the session boundary is open. Type `/clear`, or tell the model to continue in-session (it clears the marker, logged). |
| The model says a done-when check itself is broken | By design it must stop and show you the failing literal check plus its proposed fix — you ack before it ticks (plumbing tasks tagged `guards: —` it may fix solo, logged). |
| My project isn't a git repo | init warns at setup: verify's test-diff check degrades to an audit-log substitute and ship can't diff or commit. `git init` fixes all three. |
