#!/bin/sh
# init-state.sh — stamp janus state into a target repo.
# Usage: init-state.sh <feature-slug> <preset> [project-dir] [--force]
# Writes .janus/state.json and the feature's artifact directory. Deterministic:
# the model supplies two answers; this script produces the state.
set -eu

LIB="$(dirname "$0")/../../../hooks/scripts/janus-lib.sh"
. "$LIB"

SLUG=${1:?usage: init-state.sh <feature-slug> <preset> [project-dir] [--force]}
PRESET=${2:?preset required: prototype | standard | strict}
if [ "${3:-}" = "--force" ]; then
  DIR=.
  FORCE=--force
else
  DIR=${3:-.}
  FORCE=${4:-}
fi

if ! janus_have_jq; then
  printf '[janus] init requires jq (not found on PATH).\n' >&2
  exit 1
fi

case "$SLUG" in
  *[!a-z0-9-]* | -* | *-)
    printf '[janus] feature slug must be kebab-case: lowercase letters, digits, hyphens.\n' >&2
    exit 1 ;;
esac

GATES=$(janus_preset_gates "$PRESET") || {
  printf '[janus] unknown preset "%s" — expected prototype | standard | strict.\n' "$PRESET" >&2
  exit 1
}

SF=$(janus_state_file "$DIR")
if [ -f "$SF" ] && [ "$FORCE" != "--force" ]; then
  printf '[janus] already initialized: feature "%s", stage %s. Pass --force to start over.\n' \
    "$(janus_feature "$SF")" "$(janus_stage "$SF")" >&2
  exit 1
fi

mkdir -p "$DIR/.janus/$SLUG"
janus_ensure_gitignore "$DIR"
jq -n --arg feature "$SLUG" --arg preset "$PRESET" --argjson gates "$GATES" \
  --argjson started "$(date +%s)" '{
  version: 1,
  feature: $feature,
  stage: "requirements",
  preset: $preset,
  startedAt: $started,
  gates: $gates,
  signoffs: { requirements: null, design: null, verify: null, ship: null },
  parkAllow: [".janus/**", "**/*.md", "**/*test*", "**/*spec*", "scripts/checks/**"]
}' > "$SF"

janus_state_valid "$SF" || {
  printf '[janus] internal error: generated state failed validation.\n' >&2
  exit 1
}

printf '[janus] initialized: feature "%s", preset %s, stage requirements.\n' "$SLUG" "$PRESET"
printf '[janus] gates: %s\n' "$(jq -c .gates "$SF")"
printf '[janus] next: /janus:requirements\n'
