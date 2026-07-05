#!/bin/sh
# status.sh — render current janus state. Read-only, no side effects.
# Usage: status.sh [project-dir]
set -eu

LIB="$(dirname "$0")/../../../hooks/scripts/janus-lib.sh"
. "$LIB"

DIR=${1:-.}
SF=$(janus_state_file "$DIR")

if ! janus_have_jq; then
  printf '[janus] jq not found — cannot read state. Install jq; enforcement is degraded without it.\n'
  exit 0
fi

if [ ! -f "$SF" ]; then
  printf '[janus] not initialized in this repo. Run /janus:init to start.\n'
  exit 0
fi

if ! janus_state_valid "$SF"; then
  printf '[janus] WARNING: %s exists but failed validation — fix or re-run /janus:init --force.\n' "$SF"
  jq . "$SF" 2>/dev/null || printf '(unparseable JSON)\n'
  exit 0
fi

FEATURE=$(janus_feature "$SF")
STAGE=$(janus_stage "$SF")
PRESET=$(janus_preset "$SF")

printf 'feature : %s\n' "$FEATURE"
printf 'stage   : %s\n' "$STAGE"
printf 'preset  : %s\n' "$PRESET"
printf '\n%-14s %-9s %s\n' 'gate' 'policy' 'sign-off'
for s in requirements design verify ship; do
  at=$(janus_signoff_at "$SF" "$s")
  [ "$at" = "null" ] && at='—'
  stale=''
  case "$s" in requirements|design)
    janus_signoff_stale "$DIR" "$SF" "$s" && stale=' ⚠ amended since sign-off — re-approve or revert' ;;
  esac
  printf '%-14s %-9s %s%s\n' "$s" "$(janus_gate_policy "$SF" "$s")" "$at" "$stale"
done

if [ -f "$DIR/.janus/cards/triggers.tsv" ]; then
  printf '\nrepo pins (.janus/cards/triggers.tsv — extend the plugin trigger table):\n'
  JANUS_PROJECT_DIR="$DIR" sh "$(dirname "$0")/../../../hooks/scripts/state-tool.sh" pins 2>/dev/null \
    || printf '(could not list pins)\n'
fi

# Enforcement mode — decided mechanically from the hook-written liveness
# stamp, never from model memory. Hooks stamp .janus/.hooks-observed on every
# prompt/tool call; if the stamp is missing or stale, hooks are not running.
printf '\n'
if OBS=$(janus_hooks_observed "$DIR"); then
  printf 'enforcement: hooks active (last observed %s)\n' "$OBS"
else
  janus_advisory_box
fi

GATE=$(janus_gate_policy "$SF" "$STAGE")
AT=$(janus_signoff_at "$SF" "$STAGE")
printf '\n'
if [ "$AT" = "null" ] && { [ "$GATE" = "park" ] || [ "$GATE" = "confirm" ]; }; then
  printf 'exit gate: %s ⏸ %s — operator approval required: type "approve %s"\n' "$STAGE" "$GATE" "$STAGE"
else
  NEXT=$(janus_next_stage "$STAGE")
  [ -n "${NEXT:-}" ] && printf 'next: /janus:%s\n' "$NEXT" || printf 'pipeline complete for "%s".\n' "$FEATURE"
fi
