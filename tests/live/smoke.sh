#!/bin/sh
# Live smoke (spec 20), grown tracer by tracer. Spends tokens on the economy tier;
# runs nested `claude -p` sessions with only this plugin loaded
# (--setting-sources project --strict-mcp-config), under the operator's standing
# consent for nested runs (spec 21).
#
# Tracer one (P1-T1): /janus binds; the main session spawns janus:builder with a
# hard-wired token; the builder takes its order through `janus order`, edits one
# file in a hand-made worktree and writes status.json. No cards, checks or
# reconcile. Pass: the ledger shows bound, order_released, order_completed.
#
# Tracer two (P1-T2), the card round-trip, needs a dialog answered, which `claude -p`
# cannot do: it is tests/live/card_roundtrip.sh, an interactive session in tmux.
#
# Env: SMOKE_ROOT (default ${TMPDIR:-/tmp}/janus-smoke), SMOKE_MODEL (main session,
# default haiku), SMOKE_BUDGET (USD per session, default 1.00), SMOKE_PATH_BIN=1 puts
# the plugin's bin/ on PATH for the nested session (to tell whether the platform does).
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
plugin=$(dirname "$(dirname "$here")")
root=${SMOKE_ROOT:-${TMPDIR:-/tmp}/janus-smoke}
rm -rf "$root"
mkdir -p "$root/out"
root=$(cd "$root" && pwd -P)
out="$root/out"

export JANUS_HOME="$root/janus"
export GIT_CONFIG_GLOBAL="$root/gitconfig" GIT_CONFIG_NOSYSTEM=1
printf '[user]\n\tname = Smoke Operator\n\temail = smoke@example.invalid\n[init]\n\tdefaultBranch = main\n' > "$GIT_CONFIG_GLOBAL"

# a repository with a remote, the way an operator's would be
git init -q --bare -b main "$root/remote.git"
git init -q -b main "$root/work"
cd "$root/work"
printf '# work\n\nA small repository for the janus smoke run.\n' > README.md
git add README.md
git commit -q -m init
git remote add origin "$root/remote.git"
git push -q origin main
git fetch -q origin
git remote set-head origin main

# state: workspace, a small feature already in build, a hand-made worktree
PYTHONPATH="$plugin/lib" python3 - "$root/work" <<'PY'
import os, sys
from janus import gitx, ledger, machine, paths, workspace
work = sys.argv[1]
home = paths.state_home("default")
workspace.start_registration(home, [work], network=False)
workspace.commit(home)
L = ledger.Ledger(home.feature("tracer"), fold=machine.FOLD)
L.transact(lambda st: machine.intake_small(
    st, feature_id="f1", slug="tracer", repo="work", checks_approved=True,
    text="In README.md, change the first line from '# work' to '# work (tracer ok)'. Change nothing else."))
L.transact(lambda st: machine.prepared(st, repo="work", ok=True))
gitx.worktree_add(work, home.worktree("tracer", "work"), "feature/tracer", "origin/main")
print("token", L.view().state["authorised"])
PY

sid=$(python3 -c 'import uuid; print(uuid.uuid4())')
echo "$sid" > "$out/session_id"
claude --version > "$out/version.txt" 2>/dev/null || true
path=$PATH
[ "${SMOKE_PATH_BIN:-0}" = 1 ] && path="$plugin/bin:$PATH"

session() {  # name prompt [claude args...]; the prompt comes first so that a
  # variadic option such as --allowedTools cannot swallow it, and no "--" is used
  # (it would turn every later option, --plugin-dir included, into a positional)
  name=$1; prompt=$2; shift 2
  start=$(date +%s)
  set +e
  PATH=$path claude -p "$prompt" "$@" \
    --plugin-dir "$plugin" \
    --model "${SMOKE_MODEL:-haiku}" \
    --output-format json \
    --setting-sources project \
    --strict-mcp-config \
    --max-budget-usd "${SMOKE_BUDGET:-1.00}" \
    > "$out/$name.json" 2> "$out/$name.stderr" < /dev/null
  rc=$?
  set -e
  echo "$name: exit $rc in $(( $(date +%s) - start ))s"
}

session bind "/janus" --session-id "$sid"
session spawn "Use the Agent tool exactly once, with subagent_type janus:builder and the prompt exactly: f1.s0.t01.b1 . Wait for it to finish, then reply with one line saying whether it finished." \
  --resume "$sid" --allowedTools Agent

# what happened (and drop this run's leases: plugin data is shared machine-wide)
PYTHONPATH="$plugin/lib" python3 - "$out" <<'PY'
import json, os, sys
from janus import drafts, ledger, machine, orders, paths
out = sys.argv[1]
home = paths.state_home("default")
L = ledger.Ledger(home.feature("tracer"), fold=machine.FOLD)
evs = [(e["ev"], e["actor"], e["data"]) for e in L.events()]
names = [e[0] for e in evs]
wt = home.worktree("tracer", "work")
first = open(os.path.join(wt, "README.md")).readline().rstrip("\n")
status = drafts.read_status("builder", orders.draft_dir(home, "f1.s0.t01.b1"))[0]
report = {"events": names, "readme_first_line": first, "status_json": status,
          "order_file": orders.order_file(home, "f1.s0.t01.b1").exists()}
for name in ("bind", "spawn"):
    try:
        r = json.load(open(os.path.join(out, name + ".json")))
        report[name] = {k: r.get(k) for k in ("is_error", "num_turns", "total_cost_usd",
                                              "duration_ms", "result")}
    except (OSError, ValueError) as e:
        report[name] = {"error": str(e)}
json.dump(report, open(os.path.join(out, "report.json"), "w"), indent=2)
print(json.dumps(report, indent=2))
import glob
for f in glob.glob(os.path.expanduser("~/.claude/plugins/data/janus-*/sessions/*.json")):
    try:
        if json.load(open(f)).get("home", "").startswith(os.environ["JANUS_HOME"]):
            os.unlink(f)
    except (OSError, ValueError):
        pass
need = ["bound", "order_released", "order_completed"]
missing = [n for n in need if n not in names]
print("PASS" if not missing else "FAIL: missing %s" % missing)
sys.exit(1 if missing else 0)
PY
