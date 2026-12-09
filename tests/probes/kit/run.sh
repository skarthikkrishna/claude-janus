#!/bin/sh
# Headless probe runner. Spends tokens: needs the operator's standing consent (P0-01).
#   run.sh <name> <prompt> [claude args...]
# Env: PROBE_ROOT (default ${TMPDIR:-/tmp}/janus-probes), PROBE_CONTROL (control.json
# to install), PROBE_MODEL (default haiku), PROBE_BUDGET (USD, default 0.50),
# PROBE_SETUP (sh snippet run inside the work repo before the session), PROBE_CLEAN_ENV=1
# (start claude with only HOME, PATH, TERM: a session nested in another inherits
# variables that, among other things, stop instruction files from loading).
# Raw output stays in $PROBE_ROOT/<name>/out; sanitise.py copies it into tests/.
set -eu
[ $# -ge 2 ] || { echo "usage: run.sh <name> <prompt> [claude args...]" >&2; exit 2; }
name=$1; prompt=$2; shift 2
kit=$(cd "$(dirname "$0")" && pwd -P)
root=${PROBE_ROOT:-${TMPDIR:-/tmp}/janus-probes}
run="$root/$name"
rm -rf "$run"
mkdir -p "$run/work" "$run/out"
run=$(cd "$run" && pwd -P)
cd "$run/work"
git init -q -b main .
printf 'probe work repo\n' > README.md
git add README.md
git -c user.name=probe -c user.email=probe@example.invalid commit -q -m init
if [ -n "${PROBE_SETUP:-}" ]; then sh -c "$PROBE_SETUP"; fi
if [ -n "${PROBE_CONTROL:-}" ]; then cp "$PROBE_CONTROL" "$run/out/control.json"; fi
claude --version > "$run/out/version.txt" 2>/dev/null || true
printf '%s\n' "$prompt" > "$run/out/prompt.txt"
printf '%s\n' "$*" > "$run/out/args.txt"
start=$(date +%s)
set +e
launch() {
  if [ "${PROBE_CLEAN_ENV:-0}" = 1 ]; then
    env -i "HOME=$HOME" "PATH=$PATH" "TERM=${TERM:-xterm}" "PROBE_OUT=$run/out" "$@"
  else
    PROBE_OUT="$run/out" "$@"
  fi
}
launch claude -p "$prompt" \
  --plugin-dir "$kit/plugin" \
  --model "${PROBE_MODEL:-haiku}" \
  --output-format json \
  --setting-sources project \
  --strict-mcp-config \
  --max-budget-usd "${PROBE_BUDGET:-0.50}" \
  "$@" > "$run/out/result.json" 2> "$run/out/stderr.txt" < /dev/null
rc=$?
set -e
echo "$rc $(( $(date +%s) - start ))" > "$run/out/exit.txt"
echo "$run/out (exit $rc)"
