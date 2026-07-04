#!/bin/sh
# statusline.sh — optional statusline segment: `feature ▸ STAGE ⏸ gate`.
# Plugins cannot own the statusline; /janus:init offers (and asks) to wire this
# into the operator's user settings. Reads the statusline stdin JSON for the
# project dir; prints nothing when janus is not initialized.
set -eu

. "$(dirname "$0")/janus-lib.sh"

janus_have_jq || exit 0
INPUT=$(cat 2>/dev/null || true)
DIR=$(printf '%s' "$INPUT" | jq -r '.workspace.project_dir // .workspace.current_dir // .cwd // empty' 2>/dev/null || true)
[ -n "$DIR" ] || DIR=$(pwd)
SF=$(janus_state_file "$DIR")
[ -f "$SF" ] || exit 0
janus_state_valid "$SF" || { printf '[janus] state invalid'; exit 0; }

FEATURE=$(janus_feature "$SF")
STAGE=$(janus_stage "$SF")
UPPER=$(printf '%s' "$STAGE" | tr '[:lower:]' '[:upper:]')
POLICY=$(janus_gate_policy "$SF" "$STAGE")
SIGNED=$(janus_signoff_at "$SF" "$STAGE")

if [ "$SIGNED" = "null" ] && { [ "$POLICY" = "park" ] || [ "$POLICY" = "confirm" ]; }; then
  printf '%s ▸ %s ⏸ %s' "$FEATURE" "$UPPER" "$POLICY"
else
  printf '%s ▸ %s' "$FEATURE" "$UPPER"
fi
