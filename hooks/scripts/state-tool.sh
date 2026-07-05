#!/bin/sh
# state-tool.sh — the sanctioned path for stage transitions and gate changes.
# Stage skills call this via Bash; models never edit state.json directly
# (gate-check.sh denies that). Gate logic lives here, deterministically.
#
# Usage (run from the project root):
#   state-tool.sh advance                    # move to the next stage, gate permitting
#   state-tool.sh set-stage <stage>          # move BACKWARD only (rework); forward = advance
#   state-tool.sh set-gate <stage> <policy>  # TIGHTEN only; loosening is operator-only
#   state-tool.sh pin <card> <pathRegex> [keywordRegex]  # add a repo-local trigger row
#   state-tool.sh pins                       # list repo pins, flag STALE ones
#   state-tool.sh handoff-pending [clear]    # mark/unmark "snapshot written, /clear pending"
set -eu

. "$(dirname "$0")/janus-lib.sh"

DIR=${JANUS_PROJECT_DIR:-.}
SF=$(janus_state_file "$DIR")
CMD=${1:?usage: state-tool.sh advance | set-stage <stage> | set-gate <stage> <policy> | pin <card> <pathRegex> [keywordRegex] | pins}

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
    # Advisory: warn (never block) when ANY document sign-off no longer
    # matches its artifact — not just the stage being left. A stale design
    # sign-off rode silently through build→verify in live testing, leaving
    # the verify verdict conditional on an amendment the operator had not
    # re-signed. Gate semantics are unchanged.
    for S in requirements design; do
      if janus_signoff_stale "$DIR" "$SF" "$S"; then
        printf '[janus] warning: %s was amended after its sign-off — advancing anyway (operator may re-approve: approve %s).\n' \
          "$S" "$S" >&2
      fi
    done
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
    # Rework invalidates downstream evidence: verify/ship sign-offs carry no
    # content hash (no staleness detection), so moving back to-or-past a stage
    # nulls its sign-off — the evidence must be re-earned, and a cold session
    # can never ship on a verify approval that predates the rework. The
    # requirements/design sign-offs are preserved: their content hashes flag
    # amendment mechanically.
    NULLED=''
    for S in verify ship; do
      SI=$(janus_stage_index "$S")
      if [ "$TI" -le "$SI" ] && [ "$(janus_signoff_at "$SF" "$S")" != "null" ]; then
        NULLED="$NULLED $S"
      fi
    done
    janus_state_update "$SF" --arg s "$TARGET" --arg n "$NULLED" \
      '.stage = $s | .nudged = ""
       | (if ($n | contains("verify")) then .signoffs.verify = null else . end)
       | (if ($n | contains("ship"))   then .signoffs.ship   = null else . end)'
    janus_log_line "$DIR" "$FEATURE" "stage moved back: $STAGE → $TARGET (rework${NULLED:+; sign-offs invalidated:$NULLED})"
    printf '[janus] stage: %s → %s (rework; requirements/design sign-offs preserved%s).\n' \
      "$STAGE" "$TARGET" "${NULLED:+; invalidated:$NULLED — re-earn via the pipeline}"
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

  pin)
    # Repo-local trigger row (.janus/cards/triggers.tsv). Extend semantics:
    # a row whose card name exists in the plugin table ADDS patterns to it,
    # never replaces it. Scope is expressed via pathRegex only — no card
    # directory hierarchy.
    CARD=${2:?usage: state-tool.sh pin <card> <pathRegex> [keywordRegex]}
    PATH_RE=${3:?usage: state-tool.sh pin <card> <pathRegex> [keywordRegex]}
    KW_RE=${4:-}
    case "$CARD" in
      ''|*[!a-z0-9-]*) printf '[janus] card name must be kebab-case ([a-z0-9-]).\n' >&2; exit 1 ;;
    esac
    [ -n "$PATH_RE" ] || { printf '[janus] pathRegex must be non-empty.\n' >&2; exit 1; }
    TAB=$(printf '\t')
    case "$PATH_RE$KW_RE" in *"$TAB"*)
      printf '[janus] regexes must not contain literal tabs (TSV field separator).\n' >&2; exit 1 ;;
    esac
    # Reject a regex that does not compile — a broken row would silently never
    # match in gate-check. grep exits 0/1 on valid patterns, 2 on a bad one.
    RC=0; printf '' | grep -qE -- "$PATH_RE" 2>/dev/null || RC=$?
    [ "$RC" -le 1 ] || { printf '[janus] pathRegex does not compile: %s\n' "$PATH_RE" >&2; exit 1; }
    if [ -n "$KW_RE" ]; then
      RC=0; printf '' | grep -qE -- "$KW_RE" 2>/dev/null || RC=$?
      [ "$RC" -le 1 ] || { printf '[janus] keywordRegex does not compile: %s\n' "$KW_RE" >&2; exit 1; }
    fi
    mkdir -p "$DIR/.janus/cards"
    PT="$DIR/.janus/cards/triggers.tsv"
    # Ensure the table ends in a newline before appending: a prior unterminated
    # row (e.g. a permitted raw Bash write) would otherwise fuse with this pin,
    # corrupting both rows silently.
    if [ -s "$PT" ] && [ -n "$(tail -c1 "$PT")" ]; then printf '\n' >> "$PT"; fi
    printf '%s\t%s\t%s\n' "$CARD" "$PATH_RE" "$KW_RE" >> "$PT"
    janus_audit_line "$DIR" "$FEATURE" "$(date -u +%Y-%m-%dT%H:%M:%SZ) state-tool .janus/cards/triggers.tsv trigger-change pin:$CARD"
    printf '[janus] pin added: %s ← path /%s/%s\n' "$CARD" "$PATH_RE" "${KW_RE:+ kw /$KW_RE/}"
    printf '[janus] append one log.md line saying why this pin exists — verify fails any trigger-change without a justification.\n'
    ;;

  pins)
    PT="$DIR/.janus/cards/triggers.tsv"
    [ -f "$PT" ] || { printf '[janus] no repo pins (.janus/cards/triggers.tsv absent).\n'; exit 0; }
    # STALE = pathRegex matches zero files currently in the repo.
    if git -C "$DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
      FILES=$( { git -C "$DIR" ls-files; git -C "$DIR" ls-files --others --exclude-standard; } 2>/dev/null)
    else
      FILES=$(cd "$DIR" && find . -type f 2>/dev/null | sed 's|^\./||')
    fi
    while IFS="$(printf '\t')" read -r CARD PATH_RE KW_RE || [ -n "$CARD" ]; do
      case "$CARD" in ''|'#'*) continue ;; esac
      MARK=''
      printf '%s\n' "$FILES" | grep -qE -- "$PATH_RE" 2>/dev/null \
        || MARK=' [STALE: pathRegex matches no file in the repo]'
      printf '%s\tpath /%s/%s%s\n' "$CARD" "$PATH_RE" "${KW_RE:+ kw /$KW_RE/}" "$MARK"
    done < "$PT"
    ;;

  handoff-pending)
    # Mid-boundary marker (§5 bulldoze fix): set by the handoff skill right
    # after writing the snapshot; cleared automatically by SessionStart (the
    # /clear happened) or explicitly here when the operator chooses to stay
    # in-session. Advisory, not a gate: the banner shows it and the build
    # skill holds new ledger tasks on it — it never blocks a tool call.
    if [ "${2:-set}" = "clear" ]; then
      janus_state_update "$SF" '.handoffPending = false'
      janus_log_line "$DIR" "$FEATURE" "handoff-pending cleared — continuing in-session (operator direction)"
      printf '[janus] handoff-pending cleared — continuing in-session.\n'
    else
      janus_state_update "$SF" '.handoffPending = true'
      janus_log_line "$DIR" "$FEATURE" "handoff written — restart pending (/clear)"
      printf '[janus] handoff-pending set — operator: /clear when ready (SessionStart re-orients automatically).\n'
    fi
    ;;

  *)
    printf '[janus] unknown command "%s".\n' "$CMD" >&2
    exit 1
    ;;
esac
