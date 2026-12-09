#!/bin/sh
# Live tracer two (P1-T2): one card round-trip in a real interactive session on the
# terminal. `claude -p` cannot answer a dialog, so this starts `claude` in tmux with
# a clean terminal environment (no desktop session variables: transcripts say
# entrypoint cli) and only this plugin loaded. Someone, the agent or the operator,
# then drives it:
#
#   card_roundtrip.sh start       set up a feature whose setup card is pending, open tmux
#   tmux send-keys -t janus-card '/janus' Enter
#   tmux send-keys -t janus-card '<the ASK prompt below>' Enter
#   ... the dialog shows the janus Setup card, not the model's question; pick Approve ...
#   card_roundtrip.sh report      ledger check; PASS needs card_issued, card_shown,
#                                 card_answered, gate_passed and stage prepare
#   card_roundtrip.sh stop        end the tmux session and drop this run's leases
#
# Env: CARD_ROOT (default ${TMPDIR:-/tmp}/janus-card), CARD_MODEL (default haiku).
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
plugin=$(dirname "$(dirname "$here")")
root=${CARD_ROOT:-${TMPDIR:-/tmp}/janus-card}
tmux_name=janus-card
ASK="Call the AskUserQuestion tool exactly once: ask me whether to continue, with the options Yes and No. Then tell me in one line which option I picked."

cmd=${1:-}
case $cmd in
start)
  tmux kill-session -t "$tmux_name" 2>/dev/null || true
  rm -rf "$root"
  mkdir -p "$root"
  root=$(cd "$root" && pwd -P)
  printf '[user]\n\tname = Card Operator\n\temail = card@example.invalid\n[init]\n\tdefaultBranch = main\n' > "$root/gitconfig"
  export JANUS_HOME="$root/janus" GIT_CONFIG_GLOBAL="$root/gitconfig" GIT_CONFIG_NOSYSTEM=1
  git init -q --bare -b main "$root/remote.git"
  git init -q -b main "$root/work"
  (cd "$root/work" && printf '# work\n' > README.md && git add README.md && git commit -q -m init \
     && git remote add origin "$root/remote.git" && git push -q origin main \
     && git fetch -q origin && git remote set-head origin main)
  PYTHONPATH="$plugin/lib" python3 - "$root/work" <<'PY'
import sys
from janus import ledger, machine, paths, workspace
home = paths.state_home("default")
workspace.start_registration(home, [sys.argv[1]], network=False)
workspace.commit(home)
L = ledger.Ledger(home.feature("card"), fold=machine.FOLD)
L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="card", repo="work",
                                           checks_approved=False, text="card tracer"))
print("pending:", machine.pending_gate(L.view().state))
PY
  # a clean terminal-like environment: none of a host desktop session's variables
  tmux new-session -d -s "$tmux_name" -x 200 -y 50 -c "$root/work" \
    env -i HOME="$HOME" USER="${USER:-}" PATH="$PATH" TERM=xterm-256color LANG="${LANG:-C.UTF-8}" \
    JANUS_HOME="$JANUS_HOME" GIT_CONFIG_GLOBAL="$GIT_CONFIG_GLOBAL" GIT_CONFIG_NOSYSTEM=1 \
    claude --plugin-dir "$plugin" --model "${CARD_MODEL:-haiku}" \
      --setting-sources project --strict-mcp-config
  echo "tmux session $tmux_name started in $root/work"
  echo "ASK prompt: $ASK"
  ;;
report)
  JANUS_HOME="$root/janus" PYTHONPATH="$plugin/lib" python3 - <<'PY'
import json, sys
from janus import ledger, machine, paths
home = paths.state_home("default")
L = ledger.Ledger(home.feature("card"), fold=machine.FOLD)
evs = L.events()
names = [e["ev"] for e in evs]
st = L.view().state
shown = [e["data"] for e in evs if e["ev"] == "card_shown"]
answered = [e["data"] for e in evs if e["ev"] == "card_answered"]
print(json.dumps({"events": names, "stage": st["stage"], "shown": shown,
                  "answered": answered}, indent=2))
need = ["card_issued", "card_shown", "card_answered", "gate_passed"]
missing = [n for n in need if n not in names]
ok = not missing and st["stage"] == "prepare"
print("PASS" if ok else "FAIL: missing %s, stage %s" % (missing, st["stage"]))
sys.exit(0 if ok else 1)
PY
  ;;
stop)
  tmux kill-session -t "$tmux_name" 2>/dev/null || true
  python3 - "$root/janus" <<'PY'
import glob, json, os, sys
for f in glob.glob(os.path.expanduser("~/.claude/plugins/data/janus-*/sessions/*.json")):
    try:
        if json.load(open(f)).get("home", "").startswith(sys.argv[1]):
            os.unlink(f)
    except (OSError, ValueError):
        pass
PY
  ;;
*)
  echo "usage: card_roundtrip.sh start | report | stop" >&2; exit 2 ;;
esac
