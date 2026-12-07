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

# A fresh session IS the restart the handoff-pending marker was waiting for.
if [ "$(jq -r '.handoffPending // false' "$SF")" = "true" ]; then
  janus_state_update "$SF" '.handoffPending = false' || true
fi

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

# Mid-build, "next" is the next LEDGER TASK, not the next stage — a fresh
# session reading "next: /janus:verify" at task 1/9 starts verify early.
if [ "$STAGE" = "build" ] && [ -f "$DIR/.janus/$FEATURE/tasks.md" ]; then
  TOTAL=$(grep -cE '^[-*] \[[ xX]\]' "$DIR/.janus/$FEATURE/tasks.md" 2>/dev/null || true)
  DONE=$(grep -cE '^[-*] \[[xX]\]' "$DIR/.janus/$FEATURE/tasks.md" 2>/dev/null || true)
  if [ "${TOTAL:-0}" -gt 0 ] && [ "$DONE" -lt "$TOTAL" ]; then
    GATE_LINE="next: /janus:build (task $((DONE + 1))/$TOTAL)"
  fi
fi

CTX="[janus] pipeline active: feature \"$FEATURE\", stage $STAGE, preset $PRESET. $GATE_LINE. State: .janus/. Details: /janus:status. Stage transitions only via state-tool.sh advance; sign-offs are operator-only."

SNAP="$DIR/.janus/$FEATURE/handoff.md"
if [ -s "$SNAP" ]; then
  CTX="$CTX

[janus] handoff snapshot:
$(head -40 "$SNAP")"

  # Freshness cross-check: the header timestamp is model-written prose and
  # was observed fabricated (~30 min future) in live testing. The mtime is
  # mechanical; when they disagree by >5 min, tell the reader which to trust.
  HDR_TS=$(head -1 "$SNAP" | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z' || true)
  # GNU first: on GNU coreutils `stat -f` means --file-system — it prints
  # filesystem info to stdout and THEN fails, so a BSD-first chain leaves MT
  # multi-line and the arithmetic below aborts the hook. BSD stat rejects -c
  # without printing anything, so this order is safe on both.
  MT=$(stat -c %Y "$SNAP" 2>/dev/null || stat -f %m "$SNAP" 2>/dev/null || echo "")
  case "$MT" in ''|*[!0-9]*) MT="" ;; esac
  if [ -n "$HDR_TS" ] && [ -n "$MT" ]; then
    HE=$(date -u -j -f '%Y-%m-%dT%H:%M:%SZ' "$HDR_TS" +%s 2>/dev/null \
      || date -u -d "$HDR_TS" +%s 2>/dev/null || echo "")
    if [ -n "$HE" ]; then
      D=$((HE - MT)); [ "$D" -lt 0 ] && D=$((-D))
      if [ "$D" -gt 300 ]; then
        MT_ISO=$(date -u -r "$MT" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null \
          || date -u -d "@$MT" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo "$MT")
        CTX="$CTX

[janus] WARNING: handoff header timestamp ($HDR_TS) disagrees with the file's mtime ($MT_ISO) by >5 min — the header was likely composed, not read from a clock. Trust the mtime."
      fi
    fi
  fi
fi

jq -n --arg ctx "$CTX" '{
  hookSpecificOutput: {
    hookEventName: "SessionStart",
    additionalContext: $ctx
  }
}'
exit 0
