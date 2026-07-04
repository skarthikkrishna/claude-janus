---
name: handoff
description: Snapshot session context into the feature's handoff file so /clear, model swaps, and machine moves are cheap. Use before the operator clears context, when a session is getting long or drifting, at task-cluster or stage boundaries, or when the user says "handoff", "wrap up", or "I'm switching machines/models".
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

## Next
- <the single next concrete action, then any queued follow-ups>

## Open questions
- <unresolved decisions or blockers awaiting the operator; "none" if none>
```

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

- Never write to state.json, never claim or record approval — sign-offs come
  only from the operator typing `approve <stage>`.
- Report gate state as-is; a handoff changes nothing about the pipeline.

## Then

Tell the operator: **snapshot written — type `/clear` when ready; the
SessionStart hook re-orients the fresh session automatically.** (Same snapshot
serves a model swap or a machine move — anything that reads the repo picks it
up.) End by naming the next action: `/clear`, or if they're staying in-session,
the next ledger task or pending `approve <stage>`.
