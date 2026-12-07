#!/bin/sh
# janus hook shim (spec 7.1). Every hook event lands here as: shim.sh <Event>.
# Unbound sessions exit 0 without starting Python. The pass test is conservative
# on purpose: a false positive costs one Python start, a false negative loses
# enforcement. POSIX sh, no forks on the exit path apart from reading stdin.
event=${1:-}
input=$(cat)

pass=
case $event in
  UserPromptSubmit)
    case $input in *'/janus'*) pass=1 ;; esac ;;
esac
if [ -z "$pass" ]; then
  case $input in
    *'janus order'*|*'janus prepare'*|*'janus commit'*|*'janus ship'*|\
    *'janus clean'*|*'janus leave'*|*'janus recover'*|*'janus restore'*|\
    *'.janus/'*|*'JANUS_HOME'*) pass=1 ;;
  esac
fi
if [ -z "$pass" ] && [ -n "${JANUS_HOME:-}" ]; then
  case $input in *"$JANUS_HOME"*) pass=1 ;; esac
fi
if [ -z "$pass" ] && [ -n "${CLAUDE_PLUGIN_DATA:-}" ]; then
  case $input in
    *'"session_id"'*)
      sid=${input#*'"session_id"'}
      sid=${sid#*\"}
      sid=${sid%%\"*}
      case $sid in
        ''|*[!A-Za-z0-9_-]*) ;;
        *) [ -f "$CLAUDE_PLUGIN_DATA/sessions/$sid.json" ] && pass=1 ;;
      esac ;;
  esac
fi
[ -n "$pass" ] || exit 0

root=${CLAUDE_PLUGIN_ROOT:-$(cd "$(dirname "$0")/.." && pwd -P)}
PYTHONPATH="$root/lib${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH
printf '%s' "$input" | exec "${JANUS_PYTHON:-python3}" -m janus.hook "$event"
