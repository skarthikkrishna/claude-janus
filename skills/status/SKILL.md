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

Also state the enforcement mode: if the janus hooks are active, say
"enforcement: hooks active"; if you cannot confirm they are (e.g. this plugin's
hooks are not loaded in this environment), say "ENFORCEMENT: advisory only in
this environment" — never pretend hooks are active when they aren't.
