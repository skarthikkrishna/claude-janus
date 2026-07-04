#!/bin/sh
# session-start.sh — SessionStart (§4.5). Compact orientation (≤300 tokens):
# feature, stage, pending gate, next action, plus the handoff snapshot if one
# exists. This replaces the always-loaded-CLAUDE.md pattern entirely.
set -u

. "$(dirname "$0")/janus-lib.sh"

INPUT=$(cat 2>/dev/null || true)

janus_have_jq || exit 0
DIR=${CLAUDE_PROJECT_DIR:-$(printf '%s' "$INPUT" | jq -r '.cwd // "."')}
janus_stamp_hooks "$DIR"   # liveness proof for degraded-mode detection
SF=$(janus_state_file "$DIR")
[ -f "$SF" ] || exit 0
janus_state_valid "$SF" || { janus_warn_degraded ".janus/state.json failed validation"; exit 0; }

FEATURE=$(janus_feature "$SF")
STAGE=$(janus_stage "$SF")
PRESET=$(janus_preset "$SF")
POLICY=$(janus_gate_policy "$SF" "$STAGE")
SIGNED=$(janus_signoff_at "$SF" "$STAGE")
NEXT=$(janus_next_stage "$STAGE")

if [ "$SIGNED" = "null" ] && { [ "$POLICY" = "park" ] || [ "$POLICY" = "confirm" ]; }; then
  GATE_LINE="exit gate: $STAGE=$POLICY ⏸ awaiting operator sign-off (\"approve $STAGE\")"
elif [ -n "$NEXT" ]; then
  GATE_LINE="next: /janus:$NEXT"
else
  GATE_LINE="pipeline complete"
fi

CTX="[janus] pipeline active: feature \"$FEATURE\", stage $STAGE, preset $PRESET. $GATE_LINE. State: .janus/. Details: /janus:status. Stage transitions only via state-tool.sh advance; sign-offs are operator-only."

SNAP="$DIR/.janus/$FEATURE/handoff.md"
if [ -s "$SNAP" ]; then
  CTX="$CTX

[janus] handoff snapshot:
$(head -40 "$SNAP")"
fi

jq -n --arg ctx "$CTX" '{
  hookSpecificOutput: {
    hookEventName: "SessionStart",
    additionalContext: $ctx
  }
}'
exit 0
