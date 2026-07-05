#!/bin/sh
# stage-nudge.sh — Stop hook (§4.5). Forward pressure without nagging:
# when the current stage's artifact looks complete but its gate is pending,
# emit exactly ONE reminder per stage (deduped via a `nudged` marker in
# state.json). Parked ≠ nagged (D5/D7). Loop-guarded via stop_hook_active.
set -u

. "$(dirname "$0")/janus-lib.sh"

INPUT=$(cat 2>/dev/null || true)

janus_have_jq || exit 0

# Loop guard: never re-block a stop that a stop hook already blocked.
[ "$(printf '%s' "$INPUT" | jq -r '.stop_hook_active // false')" = "true" ] && exit 0

DIR=${CLAUDE_PROJECT_DIR:-$(printf '%s' "$INPUT" | jq -r '.cwd // "."')}
janus_stamp_hooks "$DIR"   # liveness proof for degraded-mode detection
SF=$(janus_state_file "$DIR")
[ -f "$SF" ] || exit 0
janus_state_valid "$SF" || exit 0

FEATURE=$(janus_feature "$SF")
STAGE=$(janus_stage "$SF")
POLICY=$(janus_gate_policy "$SF" "$STAGE")
SIGNED=$(janus_signoff_at "$SF" "$STAGE")
FDIR="$DIR/.janus/$FEATURE"

REASON=""
if [ "$STAGE" = "build" ] && [ -f "$FDIR/tasks.md" ]; then
  TOTAL=$(grep -cE '^[-*] \[[ xX]\]' "$FDIR/tasks.md" 2>/dev/null || true)
  DONE=$(grep -cE '^[-*] \[[xX]\]' "$FDIR/tasks.md" 2>/dev/null || true)
  if [ "${TOTAL:-0}" -gt 0 ] && [ "$DONE" -ge "$TOTAL" ]; then
    REASON="[janus] all $TOTAL ledger tasks are done — tell the operator the next step is /janus:verify (and that /janus:handoff + /clear is cheap to do first). Do not start new work."
  fi
elif [ "$SIGNED" = "null" ] && { [ "$POLICY" = "park" ] || [ "$POLICY" = "confirm" ]; }; then
  ARTIFACT_READY=yes
  case "$STAGE" in
    requirements) [ -s "$FDIR/requirements.md" ] || ARTIFACT_READY=no ;;
    design)       { [ -s "$FDIR/design.md" ] && [ -s "$FDIR/tasks.md" ]; } || ARTIFACT_READY=no ;;
  esac
  if [ "$ARTIFACT_READY" = "yes" ]; then
    REASON="[janus] the $STAGE gate ($POLICY) is awaiting operator sign-off — remind the operator once that they can approve with \"approve $STAGE\", then stop. No further nagging: parked means the operator decides when."
  fi
fi

[ -n "$REASON" ] || exit 0

# Name EVERY pending keystroke: a stale document sign-off pending re-sign is
# part of the same reminder — otherwise the nudge and the banner pull in
# different directions (live run: nudge said "approve verify" while the
# banner showed design stale, and the operator typed only one of the two).
STALE=""
for S in requirements design; do
  janus_signoff_stale "$DIR" "$SF" "$S" && STALE="$STALE $S"
done
if [ -n "$STALE" ]; then
  REASON="$REASON Also pending: stale sign-off re-approval —$STALE (operator re-signs with \"approve <stage>\")."
fi

# Dedupe: one nudge per stage.
MARK=$(jq -r '.nudged // ""' "$SF")
[ "$MARK" = "$STAGE" ] && exit 0
janus_state_update "$SF" --arg s "$STAGE" '.nudged = $s' || exit 0

jq -n --arg r "$REASON" '{decision: "block", reason: $r}'
exit 0
