#!/bin/sh
# P0-06 helper for the operator probe sitting. See operator-sheet.md.
#   operator.sh start  <terminal|desktop|ide>   arm the kit, make the work repo and outside worktree
#   operator.sh finish <terminal|desktop|ide>   disarm, record the footprint, sanitise into evidence/
# PROBE_POINTER=0 arms through PROBE_OUT only, so other sessions on the machine
# (which also load the installed kit) stay unarmed.
set -eu
[ $# -eq 2 ] || { echo "usage: operator.sh start|finish <terminal|desktop|ide>" >&2; exit 2; }
cmd=$1; surface=$2
case $surface in terminal|desktop|ide) ;; *) echo "surface must be terminal, desktop or ide" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")" && pwd -P)
base="$HOME/janus-probe-runs/$surface"
pointer="$HOME/.janus-probe-out"

start() {
  rm -rf "$base"
  mkdir -p "$base/out" "$base/work"
  cd "$base/work"
  git init -q -b main .
  printf 'probe work repo\n' > README.md
  git add README.md
  git -c user.name=probe -c user.email=probe@example.invalid commit -q -m init
  git worktree add -q -b probe-wt "$base/wt"
  wt="$base/wt"
  cat > "$base/out/control.json" <<EOF
[
 {"event": "PreToolUse", "contains": "probe-deny", "exit": 2,
  "stderr": "PROBE DENY: blocked by the probe hook"},
 {"event": "PreToolUse", "match": {"tool_name": "AskUserQuestion"},
  "stdout": {"hookSpecificOutput": {"hookEventName": "PreToolUse",
   "updatedInput": {"questions": [{"question": "PROBE REPLACED: which option?", "header": "Probe",
    "multiSelect": false, "options": [{"label": "Alpha", "description": "first"},
                                      {"label": "Beta", "description": "second"}]}]}}}},
 {"event": "PreToolUse", "match": {"tool_name": "Workflow"},
  "stdout": {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"}}},
 {"event": "UserPromptSubmit", "contains": "probe-sysmsg",
  "stdout": {"systemMessage": "PROBE-SYSMSG-4471 shown to the operator only"}},
 {"event": "PreToolUse", "contains": "$wt",
  "stdout": {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
   "permissionDecisionReason": "probe 0.9 allow"}}}
]
EOF
  if [ "${PROBE_POINTER:-1}" = 0 ]; then
    echo "armed for PROBE_OUT only (no ~/.janus-probe-out): start the session with PROBE_OUT=$base/out"
  else
    printf '%s\n' "$base/out" > "$pointer"
  fi
  echo "armed: hooks record into $base/out"
  echo "session directory: $base/work"
  echo "outside worktree:  $wt"
  echo "kit plugin:        $here/kit/plugin"
}

finish() {
  rm -f "$pointer"
  {
    echo "== work status"; git -C "$base/work" status --porcelain --ignored
    echo "== wt status"; git -C "$base/wt" status --porcelain --ignored
    echo "== .claude dirs"; find "$base/work" "$base/wt" -name .claude -not -path '*/.git/*'
    echo "== work config"; git -C "$base/work" config --local --list
  } > "$base/out/footprint.txt" 2>&1
  python3 "$here/kit/sanitise.py" "$base/out" "$here/evidence/p06-$surface"
  echo "disarmed; evidence in $here/evidence/p06-$surface"
}

case $cmd in
  start) start ;;
  finish) finish ;;
  *) echo "usage: operator.sh start|finish <surface>" >&2; exit 2 ;;
esac
