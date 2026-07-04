#!/bin/sh
# env-check.sh — mechanical enforcement-mode check (degraded mode, D6).
# Usage: env-check.sh [project-dir] [--stanza]
#
# Reads the hook-written liveness stamp (.janus/.hooks-observed): every janus
# hook re-stamps it on each prompt/tool call, so in a hook-active session the
# stamp is seconds old by the time this script runs. Missing/stale stamp =>
# hooks are not running here => enforcement is advisory-only.
#
# With --stanza, a degraded result also appends a short advisory stanza to the
# project CLAUDE.md (idempotent — skipped if the marker line already exists).
#
# Exit codes: 0 = hooks active, 3 = degraded, 1 = usage/state error.
set -eu

LIB="$(dirname "$0")/../../../hooks/scripts/janus-lib.sh"
. "$LIB"

DIR=.
STANZA=no
for a in "$@"; do
  case "$a" in
    --stanza) STANZA=yes ;;
    -*) printf 'usage: env-check.sh [project-dir] [--stanza]\n' >&2; exit 1 ;;
    *) DIR=$a ;;
  esac
done

if [ ! -d "$DIR/.janus" ]; then
  printf '[janus] no .janus/ in %s — run init first.\n' "$DIR" >&2
  exit 1
fi

if OBS=$(janus_hooks_observed "$DIR"); then
  printf 'hooks: active (last observed %s)\n' "$OBS"
  exit 0
fi

printf 'DEGRADED: no janus hook observed in this project — enforcement is advisory-only in this environment.\n'
janus_advisory_box

if [ "$STANZA" = "yes" ]; then
  CM="$DIR/CLAUDE.md"
  MARK='<!-- janus:advisory -->'
  if [ -f "$CM" ] && grep -qF "$MARK" "$CM" 2>/dev/null; then
    printf 'advisory stanza: already present in %s\n' "$CM"
  else
    [ -f "$CM" ] && [ -s "$CM" ] && printf '\n' >> "$CM"
    cat >> "$CM" <<'EOF'
<!-- janus:advisory -->
## janus (ADVISORY MODE — hooks not active)
This repo uses the janus stage-gated pipeline, but its enforcement hooks are
NOT running in this environment, so gates are advisory only. Honor them in
prose: while a gate is unsatisfied, write nothing outside .janus/, docs, and
tests; never edit .janus/state.json signoffs — only the operator literally
typing "approve <stage>" counts. Run /janus:status at session start and
repeat its enforcement warning verbatim. Remove this stanza once hooks run.
EOF
    printf 'advisory stanza: appended to %s\n' "$CM"
  fi
fi
exit 3
