#!/bin/sh
# state-tool.sh — the sanctioned path for stage transitions and gate changes.
# Stage skills call this via Bash; models never edit state.json directly
# (gate-check.sh denies that). Gate logic lives here, deterministically.
#
# Usage (run from the project root):
#   state-tool.sh advance                    # move to the next stage, gate permitting
#   state-tool.sh set-stage <stage>          # move BACKWARD only (rework); forward = advance
#   state-tool.sh set-gate <stage> <policy>  # TIGHTEN only; loosening is operator-only
set -eu

. "$(dirname "$0")/janus-lib.sh"

DIR=${JANUS_PROJECT_DIR:-.}
SF=$(janus_state_file "$DIR")
CMD=${1:?usage: state-tool.sh advance | set-stage <stage> | set-gate <stage> <policy>}

if ! janus_have_jq; then
  printf '[janus] state-tool requires jq (not found on PATH).\n' >&2
  exit 1
fi
[ -f "$SF" ] || { printf '[janus] no .janus/state.json here — run /janus:init first.\n' >&2; exit 1; }
janus_state_valid "$SF" || { printf '[janus] state.json failed validation — fix it before transitioning.\n' >&2; exit 1; }

FEATURE=$(janus_feature "$SF")
STAGE=$(janus_stage "$SF")

case "$CMD" in
  advance)
    NEXT=$(janus_next_stage "$STAGE")
    if [ -z "$NEXT" ]; then
      printf '[janus] already at ship — pipeline complete for "%s".\n' "$FEATURE"
      exit 0
    fi
    POLICY=$(janus_gate_policy "$SF" "$STAGE")
    SIGNED=$(janus_signoff_at "$SF" "$STAGE")
    case "$POLICY" in
      park|confirm)
        if [ "$SIGNED" = "null" ]; then
          printf '[janus] blocked: gate %s=%s awaiting operator sign-off. The operator types: approve %s\n' \
            "$STAGE" "$POLICY" "$STAGE" >&2
          exit 1
        fi ;;
      remind)
        if [ "$SIGNED" = "null" ]; then
          janus_log_line "$DIR" "$FEATURE" "gate $STAGE=remind not signed off — proceeded (skip logged)"
          printf '[janus] note: %s not signed off — proceeding (remind policy); skip recorded in log.md.\n' "$STAGE"
        fi ;;
    esac
    janus_state_update "$SF" --arg s "$NEXT" '.stage = $s'
    printf '[janus] stage: %s → %s. Next: /janus:%s\n' "$STAGE" "$NEXT" "$NEXT"
    ;;

  set-stage)
    TARGET=${2:?usage: state-tool.sh set-stage <stage>}
    TI=$(janus_stage_index "$TARGET"); CI=$(janus_stage_index "$STAGE")
    [ -n "$TI" ] || { printf '[janus] unknown stage "%s".\n' "$TARGET" >&2; exit 1; }
    if [ "$TI" -ge "$CI" ]; then
      printf '[janus] set-stage only moves backward (rework). Forward transitions go through "advance" so gates apply.\n' >&2
      exit 1
    fi
    janus_state_update "$SF" --arg s "$TARGET" '.stage = $s'
    janus_log_line "$DIR" "$FEATURE" "stage moved back: $STAGE → $TARGET (rework)"
    printf '[janus] stage: %s → %s (rework; earlier sign-offs are preserved).\n' "$STAGE" "$TARGET"
    ;;

  set-gate)
    GS=${2:?usage: state-tool.sh set-gate <stage> <policy>}
    GP=${3:?usage: state-tool.sh set-gate <stage> <policy>}
    CUR=$(janus_gate_policy "$SF" "$GS")
    rank() { case "$1" in off) echo 0;; remind) echo 1;; park) echo 2;; confirm) echo 3;; *) echo -1;; esac; }
    NEW_R=$(rank "$GP"); CUR_R=$(rank "$CUR")
    [ "$NEW_R" -ge 0 ] || { printf '[janus] unknown policy "%s".\n' "$GP" >&2; exit 1; }
    if [ "$NEW_R" -lt "$CUR_R" ]; then
      printf '[janus] refused: loosening a gate is operator-only. The operator types: gates %s=%s\n' "$GS" "$GP" >&2
      exit 1
    fi
    janus_set_gate "$SF" "$GS" "$GP" || exit 1
    janus_log_line "$DIR" "$FEATURE" "gate tightened: $GS $CUR → $GP"
    printf '[janus] gate %s: %s → %s.\n' "$GS" "$CUR" "$GP"
    ;;

  *)
    printf '[janus] unknown command "%s".\n' "$CMD" >&2
    exit 1
    ;;
esac
