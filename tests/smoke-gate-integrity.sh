#!/bin/sh
# Bundle A smoke tests: R14 (gate-check false positives + repo scoping) and
# R17 (sign-off idempotence). Each check prints PASS/FAIL explicitly.
set -u

PLUGIN=$(cd "$(dirname "$0")/.." && pwd)
GC="$PLUGIN/hooks/scripts/gate-check.sh"
PB="$PLUGIN/hooks/scripts/prompt-banner.sh"
export CLAUDE_PLUGIN_ROOT="$PLUGIN"

T=$(mktemp -d)
export CLAUDE_PROJECT_DIR="$T"
mkdir -p "$T/.janus/feat" "$T/src"

state() { # $1 = stage, $2 = design signoff json (null or object)
cat > "$T/.janus/state.json" <<EOF
{
  "version": 1, "feature": "feat", "stage": "$1", "preset": "standard",
  "startedAt": $(date +%s),
  "gates": {"requirements":"confirm","design":"park","verify":"park","ship":"park"},
  "signoffs": {"requirements":null,"design":${2:-null},"verify":null,"ship":null},
  "parkAllow": [".janus/**","**/*.md","**/*test*","**/*spec*"]
}
EOF
}

pass=0; fail=0
ck() { # $1 = name, $2 = expected exit, $3 = actual exit
  if [ "$2" = "$3" ]; then pass=$((pass+1)); echo "PASS: $1"
  else fail=$((fail+1)); echo "FAIL: $1 (expected exit $2, got $3)"; fi
}

bash_input() { jq -n --arg c "$1" --arg d "$T" '{tool_name:"Bash", cwd:$d, tool_input:{command:$c}}'; }
write_input() { jq -n --arg f "$1" --arg d "$T" '{tool_name:"Write", cwd:$d, tool_input:{file_path:$f, content:"x"}}'; }

# ---- gate parked (verify, unsigned) ----
state verify null

# 1. THE live false positive: python heredoc containing an arrow + parens
CMD='python3 - <<PY
import socket
def probe(port):  # A(7070) -> B(7071)
    if port > 7070:
        return "B(7071)"
probe(7071)
PY'
bash_input "$CMD" | sh "$GC" >/dev/null 2>&1; ck "heredoc arrow/parens not a redirect" 0 $?

# 2. real redirect to repo source still denied
bash_input 'echo hi > src/App.java' | sh "$GC" >/dev/null 2>&1; ck "real redirect to src denied" 2 $?

# 3. quoted angle brackets still fine (R13 regression)
bash_input "grep -q '<expected line>' /tmp/a.out" | sh "$GC" >/dev/null 2>&1; ck "quoted <> allowed" 0 $?

# 4. bare arrow in echo text not a redirect
bash_input 'echo map a -> b(1) done' | sh "$GC" >/dev/null 2>&1; ck "bare -> with parens allowed" 0 $?

# 5. heredoc OPENER line real redirect still denied
bash_input 'cat <<EOF > src/App.java
hello
EOF' | sh "$GC" >/dev/null 2>&1; ck "redirect on heredoc opener denied" 2 $?

# 6. redirect INSIDE heredoc body ignored
bash_input 'cat <<EOF
echo hi > src/App.java
EOF' | sh "$GC" >/dev/null 2>&1; ck "redirect inside heredoc body ignored" 0 $?

# 7. tee to repo file denied; 8. tee to /tmp allowed
bash_input 'echo x | tee src/App.java' | sh "$GC" >/dev/null 2>&1; ck "tee to src denied" 2 $?
bash_input 'echo x | tee /tmp/x.out' | sh "$GC" >/dev/null 2>&1; ck "tee to /tmp allowed" 0 $?

# 9. absolute redirect outside repo allowed (scratchpad shape)
bash_input "echo x > /private/tmp/claude-501/whatever/xnode_spec.py" | sh "$GC" >/dev/null 2>&1; ck "abs outside-repo redirect allowed" 0 $?
bash_input "echo x > /Users/krishna/elsewhere/notes.txt" | sh "$GC" >/dev/null 2>&1; ck "abs outside-repo (non-tmp) redirect allowed" 0 $?

# 10. Write tool: outside-repo path allowed AND not audited
: > "$T/.janus/feat/audit.log"
write_input "/private/tmp/claude-501/sess/xnode_spec.py" | sh "$GC" >/dev/null 2>&1; ck "Write outside repo allowed" 0 $?
[ -s "$T/.janus/feat/audit.log" ] && ck "outside-repo Write NOT audited" empty nonempty || ck "outside-repo Write NOT audited" empty empty

# 11. Write tool: repo src denied while parked; .md allowed + audited
write_input "$T/src/App.java" | sh "$GC" >/dev/null 2>&1; ck "Write repo src denied while parked" 2 $?
write_input "$T/notes.md" | sh "$GC" >/dev/null 2>&1; ck "Write repo .md allowed while parked" 0 $?
grep -q ' Write notes.md' "$T/.janus/feat/audit.log" && ck "repo write audited" y y || ck "repo write audited" y n

# 12. state.json protection intact
write_input "$T/.janus/state.json" | sh "$GC" >/dev/null 2>&1; ck "state.json Write denied" 2 $?
bash_input 'echo {} > .janus/state.json' | sh "$GC" >/dev/null 2>&1; ck "state.json shell write denied" 2 $?

# 13. no blocking gate (build stage): src write allowed + audited
state build null
write_input "$T/src/App.java" | sh "$GC" >/dev/null 2>&1; ck "Write src allowed when not gated" 0 $?
grep -q ' Write src/App.java' "$T/.janus/feat/audit.log" && ck "src write audited" y y || ck "src write audited" y n

# ---- R17 idempotence (prompt-banner) ----
printf '# design\n' > "$T/.janus/feat/design.md"
printf -- '- [ ] t1\n' > "$T/.janus/feat/tasks.md"
state design null
prompt() { jq -n --arg p "$1" --arg d "$T" '{prompt:$p, cwd:$d}'; }

OUT1=$(prompt "approve design" | sh "$PB" 2>/dev/null)
echo "$OUT1" | grep -q 'sign-off recorded: design' && ck "first approve records" y y || ck "first approve records" y n
AT1=$(jq -r '.signoffs.design.at' "$T/.janus/state.json")
L1=$(grep -c 'operator sign-off: design' "$T/.janus/feat/log.md")

sleep 1
OUT2=$(prompt "approve design" | sh "$PB" 2>/dev/null)
echo "$OUT2" | grep -q 'already signed off: design' && ck "duplicate approve acknowledged, not re-recorded" y y || ck "duplicate approve acknowledged, not re-recorded" y n
AT2=$(jq -r '.signoffs.design.at' "$T/.janus/state.json")
[ "$AT1" = "$AT2" ] && ck "timestamp unchanged on duplicate" y y || ck "timestamp unchanged on duplicate" y n
L2=$(grep -c 'operator sign-off: design' "$T/.janus/feat/log.md")
[ "$L1" = "$L2" ] && ck "no duplicate log line" y y || ck "no duplicate log line" y n

# content edit -> re-approve records fresh
printf 'changed\n' >> "$T/.janus/feat/design.md"
OUT3=$(prompt "approve design" | sh "$PB" 2>/dev/null)
echo "$OUT3" | grep -q 'sign-off recorded: design' && ck "re-approve after edit records fresh" y y || ck "re-approve after edit records fresh" y n
AT3=$(jq -r '.signoffs.design.at' "$T/.janus/state.json")
[ "$AT3" != "$AT1" ] && ck "fresh timestamp after edit" y y || ck "fresh timestamp after edit" y n

# approve with a note always records
OUT4=$(prompt "approve design accepting the FR6 deferral" | sh "$PB" 2>/dev/null)
echo "$OUT4" | grep -q 'sign-off recorded: design' && ck "approve-with-note records" y y || ck "approve-with-note records" y n

# verify (no hash): first records, duplicate acknowledged
state verify null
OUT5=$(prompt "approve verify" | sh "$PB" 2>/dev/null)
echo "$OUT5" | grep -q 'sign-off recorded: verify' && ck "approve verify records" y y || ck "approve verify records" y n
OUT6=$(prompt "approve verify" | sh "$PB" 2>/dev/null)
echo "$OUT6" | grep -q 'already signed off: verify' && ck "duplicate approve verify acknowledged" y y || ck "duplicate approve verify acknowledged" y n

echo "----"
echo "pass=$pass fail=$fail"
rm -rf "$T"
[ "$fail" = 0 ]
