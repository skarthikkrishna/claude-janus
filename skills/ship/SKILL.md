---
name: ship
description: Ship checkpoint — pre-flight a commit/PR/deploy with a diff summary, log-vs-design reconciliation, and optional code/security review, then commit and push only after the ship gate is satisfied. Use when verify is done, or when the user asks to commit, push, open a PR, ship, release, or deploy.
argument-hint: "[commit | pr | deploy]"
---

Read `.janus/state.json` with `jq` first (never edit it). If `stage` is `verify`, run:

```
sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" advance
```

If it refuses, surface its message verbatim and stop — never work around a gate.
If `stage` is earlier than `verify`, say so and point at the current stage's
command instead; ship has nothing to pre-flight yet.

## Pre-flight (always, before any commit/PR/deploy)

Inputs: the git diff, `.janus/<feature>/log.md`, and the decision entries of
`.janus/<feature>/design.md`. Read nothing else.

1. **Diff summary.** `git status` + `git diff --stat` (include staged). Summarize
   in a few lines: files touched, nature of change, anything unexpected (files
   outside the feature's scope, generated artifacts, secrets-shaped strings).
2. **Reconcile log.md against design.md.** Every divergence recorded in `log.md`
   must correspond to what was actually built, and every decision in `design.md`
   must match the diff. A mismatch found here is handled by direction:
   - built-as-designed but undocumented → append one line to `log.md` now;
   - built *contrary* to a design decision with no log entry → that is silent
     divergence; surface it to the operator, do not paper over it.
3. **Offer a review pass.** Offer the built-in `/code-review` (or
   `/security-review` when the diff touches auth, secrets, input handling, or
   network boundaries) — this catches what build's reuse-before-create rule
   missed. Run it if accepted; include its findings in the evidence below.
   Real defects found → rework:
   `sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" set-stage build`,
   then end by naming the failing item as the next ledger task.

Present the result as one compact **pre-flight evidence block**: diff summary,
reconciliation outcome, review findings (or "review declined"). Actual command
output, never "looks clean".

## Gate check — then commit/push/PR

Read the ship gate: `jq -r '.gates.ship, .signoffs.ship.at' .janus/state.json`.

- **`park` or `confirm`, not signed off:** present the pre-flight evidence
  block, then stop at: `Next: approve ship`. Wait indefinitely — silence is
  never consent. Never claim, simulate, or record the approval yourself; the
  sign-off exists only when the operator literally types `approve ship`. Under
  `confirm`, walk the operator through the evidence and answer questions; under
  `park`, present once and wait without nagging. While parked you may do safe
  prep only (draft the commit message, the PR description) — no push, no PR,
  no deploy, no working around a denied write.
- **`remind`, not signed off:** append one line to `log.md`
  ("ship gate=remind not signed off — proceeded") and continue.
- **`off`, or signed off:** continue.

Once the gate is satisfied:

1. Commit. The message references the feature slug (traceability into git
   history): `<slug>: <what changed>`, e.g. `retry-queue: dedupe re-enqueued
   jobs on consumer restart`. Never commit `.janus/state.json` sign-off edits
   as your own change; `.janus/` files may be committed as-is if the repo
   tracks them.
2. Push / open the PR / run the deploy step the operator asked for — nothing
   more. PR description = the pre-flight evidence block plus the top-3 FRs it
   satisfies (one line each, from the verify evidence already in hand).

End by reporting what shipped (commit hash, PR URL) and naming the next
action: `/janus:handoff` to snapshot, or `/janus:init` for the next feature.
