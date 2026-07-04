---
name: status
description: Show the current janus pipeline state — feature, stage, gate policies, pending sign-offs — plus everything this harness can do. Use when the user asks where they are in the pipeline or what janus can do.
---

Read-only. No arguments, no side effects, no questions.

Run:

```
sh "${CLAUDE_PLUGIN_ROOT}/skills/status/scripts/status.sh"
```

Show its output verbatim (it prints feature, stage, the gate/policy/sign-off
table, and the next action), then append this capability index:

| Command | What it does |
|---------|--------------|
| `/janus:init` | Initialize the pipeline for a feature (choose preset) |
| `/janus:status` | This view — state, gates, capabilities |
| `/janus:requirements` | Structured FR/NFR/entities/API elicitation → requirements.md |
| `/janus:design` | Architecture + decision log + task ledger → design.md, tasks.md |
| `/janus:build` | Implement one ledger task at a time, with done-when evidence |
| `/janus:verify` | Tests + end-to-end evidence against requirements |
| `/janus:ship` | Pre-flight for commit/PR: diff summary, log reconciliation |
| `/janus:gates` | View or change gate policies (loosening is operator-only) |
| `/janus:handoff` | Snapshot session context so /clear and model swaps are cheap |
| `approve <stage>` | Operator-typed sign-off — the only way to satisfy park/confirm gates |

Commands not yet installed in this version of the plugin: say so plainly
rather than inventing behavior.

The script decides the enforcement mode mechanically (from the hook-written
liveness stamp `.janus/.hooks-observed`) and prints either
"enforcement: hooks active" or a loud ADVISORY-ONLY warning block. Relay that
block verbatim — never soften, summarize, or omit it, and never claim hooks
are active when the script says otherwise.
