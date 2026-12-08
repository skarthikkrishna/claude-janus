#!/bin/sh
# Live P5-09 / P6-07: a real feature through a real interactive terminal session (tmux),
# driven by answering janus's cards. Spends tokens (operator-approved cap).
#
#   feature_live.sh start <name> [repos...]   workspace with the repos (default: app),
#                                             registered, checks approved; claude in tmux
#   feature_live.sh report <name>             ledger summary, spend, main-session context
#   feature_live.sh stop <name>               end tmux, drop this run's leases
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
plugin=$(dirname "$(dirname "$here")")
name=${2:-run}
root=$HOME/.janus-probes-tmp/live-$name
tmux_name=janus-$name

case ${1:-} in
start)
  shift 2
  repos=${*:-app}
  tmux kill-session -t "$tmux_name" 2>/dev/null || true
  rm -rf "$root"; mkdir -p "$root/src"; root=$(cd "$root" && pwd -P)
  printf '[user]\n\tname = Live Operator\n\temail = live@example.invalid\n[init]\n\tdefaultBranch = main\n' > "$root/gitconfig"
  export JANUS_HOME="$root/janus" GIT_CONFIG_GLOBAL="$root/gitconfig" GIT_CONFIG_NOSYSTEM=1
  for r in $repos; do
    git init -q --bare -b main "$root/remotes/$r.git"
    git init -q -b main "$root/src/$r"
    PYTHONPATH="$plugin/lib" python3 "$here/feature_live_files.py" "$r" "$root/src/$r"
    (cd "$root/src/$r" && git add -A && git commit -q -m init && git remote add origin "$root/remotes/$r.git" \
       && git push -q origin main && git fetch -q origin && git remote set-head origin main)
  done
  PYTHONPATH="$plugin/lib" python3 - "$root/src" $repos <<'PY'
import sys
from janus import checks, paths, store, workspace
home = paths.state_home("default")
workspace.start_registration(home, [sys.argv[1]], network=False)
ws = workspace.commit(home)
for r in ws["repos"]:
    r["fetch"]["enabled"] = True
store.write_json(home.workspace_json, "workspace", ws)
for rid in sys.argv[2:]:
    checks.stage(home, rid, [checks.make(rid, "test", ["python3", "-m", "unittest", "discover", "-s", "tests", "-t", "."])])
    checks.approve(home, rid, checks.proposal_hash(home, rid))
print("registered:", [r["id"] for r in ws["repos"]])
PY
  first=$(echo $repos | cut -d' ' -f1)
  tmux new-session -d -s "$tmux_name" -x 220 -y 55 -c "$root/src/$first" \
    env -i HOME="$HOME" USER="${USER:-}" PATH="$PATH" TERM=xterm-256color LANG="${LANG:-C.UTF-8}" \
    JANUS_HOME="$JANUS_HOME" GIT_CONFIG_GLOBAL="$GIT_CONFIG_GLOBAL" GIT_CONFIG_NOSYSTEM=1 \
    claude --plugin-dir "$plugin" --model "${LIVE_MODEL:-haiku}" \
      --setting-sources project --strict-mcp-config
  echo "tmux $tmux_name in $root/src/$first"
  ;;
report)
  JANUS_HOME="$root/janus" PYTHONPATH="$plugin/lib" python3 - "$root" <<'PY'
import glob, json, os, sys
from janus import ledger, machine, meter, paths
home = paths.state_home("default")
for f in sorted(glob.glob(str(home.path / "features" / "*" / "ledger.jsonl"))):
    slug = os.path.basename(os.path.dirname(f))
    L = ledger.Ledger(home.feature(slug), fold=machine.FOLD)
    st = L.view().state
    evs = L.events()
    print(json.dumps({"feature": slug, "stage": st["stage"], "size": st.get("size"),
                      "slice": st.get("slice"), "tasks_done": st.get("tasks_done"),
                      "ship": st.get("ship"), "park": st.get("park"),
                      "grants": [e["data"] for e in evs if e["ev"] in ("grant_given", "grant_ended")],
                      "workflows": [e["data"] for e in evs if e["ev"] == "workflow_started"],
                      "rotation": [e["session"] for e in evs if e["ev"] in ("rotation_required", "lease_transferred")]},
                     indent=1))
rows = meter.month_rows(home)
tot = {}
for r in rows:
    tot[r.get("role")] = tot.get(r.get("role"), 0) + (r.get("usd") or 0)
print("spend by role:", {k: round(v, 3) for k, v in tot.items()}, "total", round(sum(tot.values()), 3))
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
*) echo "usage: feature_live.sh start|report|stop <name> [repos...]" >&2; exit 2 ;;
esac
