---
name: init
description: Initialize the janus stage-gated pipeline in the current repo — creates .janus/state.json for a new feature. Use when the user wants to start a gated feature or says "init janus".
argument-hint: "[feature-slug] [preset]"
---

Initialize janus state in the current repository. Be fast: this must work as a
cold start on a greenfield repo in under a minute.

Ask the operator **exactly two things**, and only the ones not already given as
arguments — never ask anything else:

1. **Feature slug** — short kebab-case name for the feature (e.g. `rate-limiter`).
2. **Preset** — show this table and let them pick:

   | Stage        | prototype | standard | strict  |
   |--------------|-----------|----------|---------|
   | requirements | confirm   | confirm  | confirm |
   | design       | remind    | park     | confirm |
   | verify       | remind    | park     | confirm |
   | ship         | park      | park     | confirm |

   Policies: `off` = no gate · `remind` = one logged nudge, then proceed ·
   `park` = block writes outside safe paths, wait silently for operator approval ·
   `confirm` = block and engage the operator in conversation. The requirements
   gate is always `confirm` — a hard floor no preset or command may lower.

Then run (never hand-write state.json yourself):

```
sh "${CLAUDE_PLUGIN_ROOT}/skills/init/scripts/init-state.sh" <feature-slug> <preset>
```

If it reports the repo is already initialized, show the operator the current
feature/stage and ask before re-running with `--force`.

Then check enforcement mechanically — as a **separate, later Bash call**
(never chained onto the init command; the check reads this session's own hook
activity, which only exists after `.janus/` does):

```
sh "${CLAUDE_PLUGIN_ROOT}/skills/init/scripts/env-check.sh" . --stanza
```

If it prints `DEGRADED`, it has already appended a short advisory stanza to
the project CLAUDE.md. Relay its ADVISORY-ONLY warning block to the operator
verbatim — never soften, summarize, or omit it, and never pretend hooks are
active.

After success, offer (don't just do it) to append this stanza to the project's
CLAUDE.md — the only prose footprint janus leaves:

```
## janus
This repo uses the janus stage-gated pipeline (requirements → design → build →
verify → ship). State lives in .janus/. Run /janus:status to see the current
feature, stage, and pending gates. Stage transitions require operator sign-off
("approve <stage>") — never edit .janus/state.json signoffs directly.
```

End by naming the next action: `/janus:requirements`.
