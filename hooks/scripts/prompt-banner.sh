#!/bin/sh
# prompt-banner.sh — UserPromptSubmit (§4.5). Two jobs:
#   1. State banner: ≤1 line of additionalContext on every prompt.
#   2. Operator-authenticated sign-off / gate changes: this hook runs off the
#      operator's literal keystrokes, so approvals written here cannot be
#      forged by the model (which never triggers UserPromptSubmit).
# Fail-open: breakage warns loudly and exits 0.
set -u

. "$(dirname "$0")/janus-lib.sh"

INPUT=$(cat 2>/dev/null || true)

if ! janus_have_jq; then
  janus_warn_degraded "jq not found on PATH"
  exit 0
fi

DIR=${CLAUDE_PROJECT_DIR:-$(printf '%s' "$INPUT" | jq -r '.cwd // "."')}
janus_stamp_hooks "$DIR"   # liveness proof for degraded-mode detection
SF=$(janus_state_file "$DIR")
[ -f "$SF" ] || exit 0
if ! janus_state_valid "$SF"; then
  janus_warn_degraded ".janus/state.json failed validation"
  exit 0
fi

PROMPT=$(printf '%s' "$INPUT" | jq -r '.prompt // ""' | tr '\n' ' ')
FEATURE=$(janus_feature "$SF")
NOTE_LINE=""

# --- operator command capture -------------------------------------------------
WORDS=$(printf '%s' "$PROMPT" | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//')
CMD1=$(printf '%s' "$WORDS" | awk '{print tolower($1)}')
ARG2=$(printf '%s' "$WORDS" | awk '{print tolower($2)}')

case "$CMD1" in
  approve|/janus:approve)
    case "$ARG2" in
      requirements|design|verify|ship)
        NOTE=$(printf '%s' "$WORDS" | awk '{$1=""; $2=""; sub(/^  */,""); print}')
        # Content hash of the approved artifact(s) — requirements/design only.
        # Re-approving overwrites the sign-off with a fresh hash; if hashing is
        # unavailable the sign-off is still recorded (hash is advisory only).
        HASH=$(janus_artifact_hash "$DIR" "$FEATURE" "$ARG2" || true)
        # Idempotence: an approve that changes nothing (already signed, same
        # content hash, no new note) is acknowledged, not re-recorded — a
        # duplicate sign-off line in log.md is noise verify may trip on.
        PRIOR_AT=$(janus_signoff_at "$SF" "$ARG2")
        PRIOR_HASH=$(jq -r --arg s "$ARG2" '.signoffs[$s].hash // ""' "$SF")
        if [ "$PRIOR_AT" != "null" ] && [ "$PRIOR_HASH" = "${HASH:-}" ] && [ -z "$NOTE" ]; then
          NOTE_LINE="already signed off: $ARG2 at $PRIOR_AT — unchanged, nothing re-recorded. "
        elif janus_write_signoff "$SF" "$ARG2" "$NOTE" "$HASH"; then
          janus_log_line "$DIR" "$FEATURE" "operator sign-off: $ARG2${NOTE:+ — $NOTE}"
          NOTE_LINE="sign-off recorded: $ARG2 at $(janus_signoff_at "$SF" "$ARG2"). "
        else
          NOTE_LINE="sign-off FAILED to write for $ARG2 — check .janus/state.json. "
        fi ;;
      *)
        NOTE_LINE="approve: unknown stage \"$ARG2\" (expected requirements|design|verify|ship). " ;;
    esac ;;
  gates|/janus:gates)
    # Operator-typed `gates <stage>=<policy>` — the only path that may loosen.
    GS=$(printf '%s' "$ARG2" | cut -d= -f1)
    GP=$(printf '%s' "$ARG2" | cut -d= -f2)
    if [ -n "$GS" ] && [ -n "$GP" ] && [ "$GS" != "$GP" ]; then
      if janus_set_gate "$SF" "$GS" "$GP" 2>/dev/null; then
        janus_log_line "$DIR" "$FEATURE" "operator gate change: $GS=$GP"
        NOTE_LINE="gate updated: $GS=$GP. "
      else
        NOTE_LINE="gate change refused: $GS=$GP (requirements is always confirm; check stage/policy names). "
      fi
    fi ;;
esac

# --- banner -------------------------------------------------------------------
STAGE=$(janus_stage "$SF")
UPPER=$(printf '%s' "$STAGE" | tr '[:lower:]' '[:upper:]')
POLICY=$(janus_gate_policy "$SF" "$STAGE")
SIGNED=$(janus_signoff_at "$SF" "$STAGE")
NEXT=$(janus_next_stage "$STAGE")

if [ "$STAGE" = "build" ] && [ -f "$DIR/.janus/$FEATURE/tasks.md" ]; then
  TOTAL=$(grep -cE '^[-*] \[[ xX]\]' "$DIR/.janus/$FEATURE/tasks.md" 2>/dev/null || true)
  DONE=$(grep -cE '^[-*] \[[xX]\]' "$DIR/.janus/$FEATURE/tasks.md" 2>/dev/null || true)
  if [ "${TOTAL:-0}" -gt 0 ] && [ "$DONE" -ge "$TOTAL" ]; then
    BANNER="$FEATURE ▸ BUILD (tasks $DONE/$TOTAL done) — next: /janus:verify"
  elif [ "${TOTAL:-0}" -gt 0 ]; then
    BANNER="$FEATURE ▸ BUILD (task $((DONE + 1))/$TOTAL) — one ledger task at a time"
  else
    BANNER="$FEATURE ▸ BUILD — tasks.md has no tasks; revisit /janus:design"
  fi
elif [ "$SIGNED" = "null" ] && { [ "$POLICY" = "park" ] || [ "$POLICY" = "confirm" ]; }; then
  BANNER="$FEATURE ▸ $UPPER ⏸ ${POLICY} (awaiting sign-off) — operator: approve $STAGE"
elif [ -n "$NEXT" ]; then
  BANNER="$FEATURE ▸ $UPPER — next: /janus:$NEXT"
else
  BANNER="$FEATURE ▸ $UPPER — pipeline complete"
fi

# Mid-boundary marker: handoff snapshot written, /clear pending. Build holds
# new ledger tasks while this shows (skill rule); the operator clears it by
# /clear (SessionStart) or by telling the model to continue in-session.
if [ "$(jq -r '.handoffPending // false' "$SF")" = "true" ]; then
  BANNER="$BANNER ⏸ handoff written — awaiting /clear (no new ledger tasks; operator may say continue)"
fi

# Advisory stale markers (requirements/design only): a signed stage whose
# artifact hash no longer matches its sign-off. Display-only — no gate change.
for S in requirements design; do
  if janus_signoff_stale "$DIR" "$SF" "$S"; then
    BANNER="$BANNER ⚠ $S amended since sign-off — operator: approve $S (re-sign) or revert"
  fi
done

# Advisory ceiling flag (requirements stage only): the model has no mechanical
# line-count sense and will assert compliance while over. Ceiling scales with
# the operator-set core size: 120 + 10 per core FR (150 at the default 3).
RF="$DIR/.janus/$FEATURE/requirements.md"
if [ "$STAGE" = "requirements" ] && [ -f "$RF" ]; then
  RLINES=$(wc -l < "$RF" | tr -d '[:space:]')
  # Core size = distinct FRn tokens above "Below the line" (NFRs masked out).
  CORE=$(awk 'tolower($0) ~ /below the line/ {exit} {print}' "$RF" 2>/dev/null \
    | sed 's/NFR[0-9][0-9]*//g' | grep -oE 'FR[0-9]+' | sort -u | wc -l | tr -d '[:space:]')
  [ "${CORE:-0}" -ge 3 ] || CORE=3
  CEIL=$((120 + 10 * CORE))
  case "$RLINES" in *[!0-9]*|'') ;; *)
    [ "$RLINES" -gt "$CEIL" ] && BANNER="$BANNER ⚠ req ${RLINES}L>${CEIL}L — trim prose, not scope"
  esac
fi

# Elapsed wall-clock since init — the signal a time-boxed session dies without.
STARTED=$(jq -r '.startedAt // empty' "$SF")
case "$STARTED" in
  ''|*[!0-9]*) ;;
  *)
    MINS=$(( ($(date +%s) - STARTED) / 60 ))
    if [ "$MINS" -ge 60 ]; then ELAPSED="$((MINS / 60))h$((MINS % 60))m"; else ELAPSED="${MINS}m"; fi
    BANNER="$BANNER · ⏱ $ELAPSED"
    ;;
esac

jq -n --arg ctx "[janus] ${NOTE_LINE}${BANNER}" '{
  hookSpecificOutput: {
    hookEventName: "UserPromptSubmit",
    additionalContext: $ctx
  }
}'
exit 0
