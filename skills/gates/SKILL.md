---
name: gates
description: View or change janus gate policies — tighten freely; loosening is operator-only. Use for "gates" or more/less rigor on a stage.
argument-hint: "[<stage> <policy>]"
---

Gate policies control what happens when a stage ends without operator sign-off.

## 1. Always start by showing the current table

Run:

```
sh "${CLAUDE_PLUGIN_ROOT}/skills/status/scripts/status.sh"
```

Show the gate/policy/sign-off portion verbatim. (Fallback if that script is
unavailable: `jq '{stage, preset, gates, signoffs}' .janus/state.json` and
render it as a table.)

If no change was requested, also show the preset table and policy meanings
from `${CLAUDE_PLUGIN_ROOT}/skills/init/SKILL.md` (the single source), then
stop. Strictness order: `off < remind < park < confirm`.

## 2. Tightening (raising strictness) — do it freely

Run:

```
sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" set-gate <stage> <policy>
```

Show its output. It logs the change to log.md itself.

## 3. Loosening (lowering strictness) — operator-only

Loosening is applied off the operator's literal keystrokes by a hook; never
claim a gate was loosened. Tell the operator to type, as a plain message:
`gates <stage>=<policy>` (e.g. `gates verify=remind`), then stop and wait —
do not proceed as if it already happened.

## 4. The requirements floor

`requirements` is always `confirm` — a hard floor. If asked to lower it, state
the floor and refuse; do not attempt the change by any path.

If any script refuses a change, surface its message verbatim and stop. The
same goes for a gate denial you believe is a false positive: it is still the
operator's call — surface it, say why you think it misfired, and wait. Never
rename, relocate, or re-route work so it fits parkAllow; an allowlist dodge
is a gate bypass even when the deny was wrong.

End by naming the next concrete action: the current stage's `/janus:<stage>`
command, or `approve <stage>` if a gate is awaiting sign-off.
