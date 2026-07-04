---
name: gates
description: View or change janus gate policies for the current feature — tighten a gate, or show the operator how to loosen one. Use when the user asks about gates, wants more or less rigor on a stage, or says "gates".
argument-hint: "[<stage> <policy>]"
---

Gate policies control what happens when a stage ends without operator sign-off.
Read state, never edit `.janus/state.json` directly.

## 1. Always start by showing the current table

Run:

```
sh "${CLAUDE_PLUGIN_ROOT}/skills/status/scripts/status.sh"
```

Show the gate/policy/sign-off portion verbatim. (Fallback if that script is
unavailable: `jq '{stage, preset, gates, signoffs}' .janus/state.json` and
render it as a table.)

If no change was requested, also show the preset reference table and stop:

| Stage        | prototype | standard | strict  |
|--------------|-----------|----------|---------|
| requirements | confirm   | confirm  | confirm |
| design       | remind    | park     | confirm |
| verify       | remind    | park     | confirm |
| ship         | park      | park     | confirm |

Policy meanings: `off` = no gate · `remind` = one logged nudge, then proceed ·
`park` = block writes outside safe paths, wait silently for sign-off ·
`confirm` = block and engage the operator in conversation.
Strictness order: `off < remind < park < confirm`.

## 2. Tightening (raising strictness) — do it freely

Run (never hand-edit state.json):

```
sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" set-gate <stage> <policy>
```

Show its output. It logs the change to log.md itself.

## 3. Loosening (lowering strictness) — you must NOT do it

Never run set-gate to loosen (the script refuses anyway), never edit
state.json, and never claim a gate was loosened. Loosening happens only off
the operator's literal keystrokes — a hook applies it before any model sees
the prompt. Tell the operator to type, as a plain message:

```
gates <stage>=<policy>
```

e.g. `gates verify=remind`. Then stop and wait; do not proceed as if it
already happened. On their next prompt the banner reflects the new policy.

## 4. The requirements floor

`requirements` is always `confirm` — a hard floor. No preset, no command, and
no operator request routed through you may lower it. If asked, state the floor
and refuse; do not attempt the change by any path.

If any script refuses a change, surface its message verbatim and stop — never
work around it.

End by naming the next concrete action: the current stage's `/janus:<stage>`
command, or `approve <stage>` if a gate is awaiting sign-off.
