---
name: handoff
description: Snapshot session context into handoff.md so /clear and model swaps are cheap. Use for "handoff", "wrap up", or at session boundaries.
---

Write a session snapshot a **fresh session can act on with zero memory of this
one**. Division of labor is fixed: this skill writes the snapshot; the
*operator* types `/clear` (one keystroke); the SessionStart hook re-orients the
fresh session from the snapshot automatically. Never suggest any other restore
mechanism, and never try to clear context yourself — you can't.

## Gather (read only these)

- `jq -r '.feature, .stage' .janus/state.json` — feature slug and stage.
- `.janus/<feature>/tasks.md` — checkbox positions: last ticked, first unticked.
- What you already know from this session. Do **not** re-read requirements.md,
  design.md, log.md, or audit.log — the snapshot carries session context, not
  copies of artifacts the fresh session can open itself.

## Write `.janus/<feature>/handoff.md`

**Overwrite** the file — one file, latest snapshot only, no history (log.md and
audit.log are the history). **Hard ceiling: 40 lines** — SessionStart injects
only the first 40, so line 41 is invisible to the next session. When over,
cut oldest "done" items first; never cut in-flight or open questions.

Exactly these four sections:

```
# handoff: <feature> · <stage> · <ISO8601 timestamp>

## Done
- <completed ledger tasks by number/name; decisions made this session, one line each>

## In-flight
- Task: <current ledger task line, verbatim from tasks.md>
- State: <what's implemented vs not; failing/passing checks with the command>
- Gate: <pending gate + policy, if parked/awaiting sign-off>
- Gotchas: <harness/probe quirks that will bite re-running checks — e.g. "a
  bare `printf | nc` FIN-closes on EOF; hold the receiver open" — omit if none>
- Instance: <operator's running instance, if one is live — where it listens,
  which ticked task it includes, refresh: <command, usually
  sh scripts/checks/t1.sh> — omit if none>

## Next
- <the single next concrete action, then any queued follow-ups>
- Prereqs: see `.janus/env.md` <if it exists — boot commands, env vars; never
  copy its contents here>

## Open questions
- <unresolved decisions or blockers awaiting the operator; "none" if none>
```

The header timestamp is READ, never composed: run
`date -u +%Y-%m-%dT%H:%M:%SZ` and paste its output. SessionStart cross-checks
the header against the file's mtime and warns the next session when they
disagree by more than 5 minutes — a composed timestamp gets flagged.

**Open questions are operator-owned.** Writing a question here classifies it
as awaiting the operator — no session (this one included) answers it itself
afterward. It resolves only off an explicit operator disposition, or an
operator instruction that unambiguously subsumes it; either way the log.md
line says which. If subsumption is arguable, it isn't subsumption — ask.

## Self-containment rule (the point of the file)

Convert every relative reference into a statement that stands alone — the
reader has **no** memory of this conversation:

- "the bug from earlier" → "off-by-one in `RateWindow.advance()`
  (`limiter/window.go:88`): timestamps on the bucket boundary count twice;
  repro: `go test ./limiter -run TestBoundary`"
- "the approach we discussed" → "denormalize follower counts onto the profile
  row; rejected join-at-read for the p99 budget (decision in log.md)"
- "that flaky query" → "`orders_daily` rollup double-counts late events when
  the backfill overlaps the live window — see task 4's done-when"

Ban from the file: "as discussed", "the earlier issue", "continue where we
left off", bare pronouns pointing at conversation history. Name files, tasks,
commands, symptoms.

## Integrity

Never claim or record approval; report gate state as-is — a handoff changes
nothing about the pipeline.

No unqualified victory claims: if log.md carries corrected-check or VERIFY
notes for any task, "all done-when checks passed" is banned — write
"passed (see log.md notes for T<n>…)" so the next session inherits the
caveat, not the gloss.

## Then

Mark the boundary (the banner will show `⏸ awaiting /clear`, and build holds
new ledger tasks until `/clear` or an explicit operator "continue"):

```
sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" handoff-pending
```

Tell the operator: **snapshot written — type `/clear` when ready; the
SessionStart hook re-orients the fresh session automatically.** (Same snapshot
serves a model swap or a machine move — anything that reads the repo picks it
up.) End by naming the next action: `/clear`, or if they're staying in-session,
the next ledger task or pending `approve <stage>`. A substantive prompt
arriving before the `/clear` does not resume the build loop — see the build
skill's cadence rule; answer it, then point back at the boundary.
