#!/bin/sh
# P0-04: capture the baseline payload fixtures for the installed Claude Code.
# Spends tokens (economy tier, capped per run). Output:
#   tests/fixtures/payloads/<claude --version>/<scenario>/
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(cd "$here/../.." && pwd -P)
kit="$here/kit"
version=$(claude --version | awk '{print $1}')
dest="$root/tests/fixtures/payloads/$version"
export PROBE_ROOT=${PROBE_ROOT:-${TMPDIR:-/tmp}/janus-probes}
only=${1:-}

scenario() {  # name prompt [claude args...]
  name=$1
  if [ -n "$only" ] && [ "$only" != "$name" ]; then return 0; fi
  shift
  "$kit/run.sh" "baseline-$name" "$@" >/dev/null || true
  python3 "$kit/sanitise.py" "$PROBE_ROOT/baseline-$name/out" "$dest/$name"
  echo "$name: $(cat "$dest/$name/exit.txt") $(ls "$dest/$name" | grep -c 'meta.json') payloads"
}

scenario main-tools \
  "Do these in order, one tool call each: 1) run the shell command: echo main-tools  2) read README.md  3) write a new file notes.txt containing the line alpha  4) edit notes.txt so the line reads beta. Then reply done." \
  --allowedTools "Bash(echo *)" Read Write Edit &

scenario plugin-agent \
  "Use the Agent tool exactly once with subagent_type probe:lean and the prompt: run the shell command echo from-agent. Do not run it yourself. When it returns, reply with what it said." \
  --allowedTools "Bash(echo *)" Agent &

scenario workflow \
  "Call the Workflow tool with name set to probe:two-step and args set to the string wf. Then wait. When you are told the workflow completed, reply with the word finished followed by what the two agents returned." \
  --allowedTools "Bash(echo *)" Workflow &

scenario parallel \
  "In a single message, make three Bash tool calls in parallel: echo p1, echo p2, echo p3. Then reply done." \
  --allowedTools "Bash(echo *)" &

scenario slash-probe "/probe hello" &

wait
echo "$dest"
