#!/bin/sh
# rehearsal-2.sh — mechanical end-to-end baseline of the janus pipeline after
# bundles A–D. Drives init → requirements → design → build → verify → ship in
# a scratch git repo, simulating operator keystrokes via the real hooks.
# Every check prints PASS/FAIL. No model involved: this validates the
# machinery, not the prose.
set -u

PLUGIN=$(cd "$(dirname "$0")/.." && pwd)
GC="$PLUGIN/hooks/scripts/gate-check.sh"
PB="$PLUGIN/hooks/scripts/prompt-banner.sh"
SS="$PLUGIN/hooks/scripts/session-start.sh"
SN="$PLUGIN/hooks/scripts/stage-nudge.sh"
ST="$PLUGIN/hooks/scripts/state-tool.sh"
STATUS="$PLUGIN/skills/status/scripts/status.sh"
INIT="$PLUGIN/skills/init/scripts/init-state.sh"
. "$PLUGIN/hooks/scripts/janus-lib.sh"

T=$(mktemp -d /tmp/janus-rehearsal.XXXXXX)
export CLAUDE_PLUGIN_ROOT="$PLUGIN" CLAUDE_PROJECT_DIR="$T" JANUS_PROJECT_DIR="$T"
git -C "$T" init -q 2>/dev/null
git -C "$T" config user.email r@r.test; git -C "$T" config user.name rehearsal

pass=0; fail=0; n=0
ok(){ n=$((n+1)); pass=$((pass+1)); echo "PASS $n: $1"; }
no(){ n=$((n+1)); fail=$((fail+1)); echo "FAIL $n: $1"; }
chk(){ if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (want $2, got $3)"; fi; }

SF="$T/.janus/state.json"
AUD="$T/.janus/demo/audit.log"
LOG="$T/.janus/demo/log.md"

gc_w(){ jq -n --arg f "$1" --arg d "$T" '{tool_name:"Write",cwd:$d,tool_input:{file_path:$f,content:"x"}}' | sh "$GC" >/dev/null 2>&1; }
gc_wc(){ jq -n --arg f "$1" --arg c "$2" --arg d "$T" '{tool_name:"Write",cwd:$d,tool_input:{file_path:$f,content:$c}}' | sh "$GC" >/dev/null 2>&1; }
gc_b(){ jq -n --arg c "$1" --arg d "$T" '{tool_name:"Bash",cwd:$d,tool_input:{command:$c}}' | sh "$GC" >/dev/null 2>&1; }
pb_p(){ jq -n --arg p "$1" --arg d "$T" '{prompt:$p,cwd:$d}' | sh "$PB" 2>/dev/null | jq -r '.hookSpecificOutput.additionalContext'; }
ss_r(){ jq -n --arg d "$T" '{cwd:$d}' | sh "$SS" 2>/dev/null | jq -r '.hookSpecificOutput.additionalContext // ""'; }
sn_r(){ jq -n --arg d "$T" '{cwd:$d,stop_hook_active:false}' | sh "$SN" 2>/dev/null; }

echo "=== INIT ==="
sh "$INIT" demo standard "$T" >/dev/null 2>&1; chk "init-state exits 0" 0 $?
janus_state_valid "$SF"; chk "state.json valid" 0 $?
chk "stage=requirements" requirements "$(jq -r .stage "$SF")"
jq -e '.parkAllow | index("scripts/checks/**")' "$SF" >/dev/null; chk "parkAllow seeds scripts/checks/**" 0 $?
grep -q 'state.json' "$T/.janus/.gitignore"; chk ".janus/.gitignore written" 0 $?
sh "$INIT" demo standard "$T" >/dev/null 2>&1; chk "re-init without --force refuses" 1 $?

echo "=== REQUIREMENTS (confirm gate) ==="
B=$(pb_p "hello")
case "$B" in *"REQUIREMENTS"*"confirm"*"approve requirements"*) ok "banner: parked requirements names keystroke";; *) no "banner: parked requirements ($B)";; esac
gc_w "$T/src/Main.java"; chk "src write denied under confirm" 2 $?
gc_w "$T/.janus/demo/requirements.md"; chk "requirements.md write allowed" 0 $?
grep -q ' Write .janus/demo/requirements.md' "$AUD"; chk "write audited" 0 $?
printf '# Requirements — demo\n## FRs\nFR1 store note\nFR2 list notes\n## NFRs\nNFR1 p95<100ms\n' > "$T/.janus/demo/requirements.md"
B=$(pb_p "approve requirements")
case "$B" in *"sign-off recorded: requirements"*) ok "approve requirements records";; *) no "approve requirements ($B)";; esac
[ "$(jq -r .signoffs.requirements.hash "$SF")" != "null" ]; chk "requirements hash stored" 0 $?
L1=$(grep -c 'operator sign-off: requirements' "$LOG")
B=$(pb_p "approve requirements")
case "$B" in *"already signed off: requirements"*) ok "duplicate approve acknowledged (R17)";; *) no "duplicate approve ($B)";; esac
chk "no duplicate log line" "$L1" "$(grep -c 'operator sign-off: requirements' "$LOG")"
(cd "$T" && sh "$ST" advance) >/dev/null 2>&1; chk "advance to design" 0 $?
chk "stage=design" design "$(jq -r .stage "$SF")"

echo "=== DESIGN (park gate) ==="
printf '# Design — demo\ncoverage: FR1 task1; FR2 task2; NFR1 task1\nimpact: cli affected\n' > "$T/.janus/demo/design.md"
printf -- '- [ ] t1 store\n      guards: FR1\n      files: src/Store.java\n      done-when: sh scripts/checks/t1.sh → PASS\n- [ ] t2 list\n      guards: —\n      files: src/List.java\n      done-when: java -cp . List → notes printed\n' > "$T/.janus/demo/tasks.md"
gc_w "$T/scripts/checks/t1.sh"; chk "check script writable under park (R25)" 0 $?
mkdir -p "$T/scripts/checks"; printf 'echo "PASS: stored"\n' > "$T/scripts/checks/t1.sh"
gc_w "$T/src/Main.java"; chk "src write denied under design park" 2 $?
gc_b 'python3 - <<PY
def f(p):  # A(7070) -> B(7071)
    return p > 7070
PY'; chk "heredoc arrow/parens allowed (R14)" 0 $?
gc_b "grep -q '<expected line>' /tmp/out.txt"; chk "quoted <> allowed (R13)" 0 $?
gc_b 'echo hi > src/App.java'; chk "real redirect denied under park" 2 $?
gc_b 'git commit -m wip'; chk "git commit denied under park" 2 $?
B=$(pb_p "gates requirements=park")
case "$B" in *"refused"*) ok "requirements floor holds via keystroke path";; *) no "requirements floor ($B)";; esac
(cd "$T" && sh "$ST" set-gate design remind) >/dev/null 2>&1; chk "state-tool refuses loosening" 1 $?
B=$(pb_p "approve design")
case "$B" in *"sign-off recorded: design"*) ok "approve design records";; *) no "approve design ($B)";; esac
H=$(jq -r .signoffs.design.hash "$SF")
case "$H" in *.*) ok "design hash is two-part (design.md . tasks.md)";; *) no "design hash format ($H)";; esac
sed -i '' 's/^- \[ \] t1/- [x] t1/' "$T/.janus/demo/tasks.md" 2>/dev/null || sed -i 's/^- \[ \] t1/- [x] t1/' "$T/.janus/demo/tasks.md"
janus_signoff_stale "$T" "$SF" design; chk "checkbox tick does NOT stale design (R7)" 1 $?
printf -- '- [ ] t3 NEW extra task\n      guards: —\n      files: x\n      done-when: y\n' >> "$T/.janus/demo/tasks.md"
janus_signoff_stale "$T" "$SF" design; chk "real ledger edit DOES stale design" 0 $?
B=$(pb_p "status?")
case "$B" in *"design amended since sign-off"*) ok "banner flags stale design";; *) no "banner stale flag ($B)";; esac
B=$(pb_p "approve design")
case "$B" in *"sign-off recorded: design"*) ok "re-approve after edit records fresh (not 'already signed')";; *) no "re-approve stale ($B)";; esac
(cd "$T" && sh "$ST" advance) >/dev/null 2>&1; chk "advance to build" 0 $?

echo "=== BUILD (no gate) ==="
B=$(pb_p "next")
case "$B" in *"BUILD (task 2/3)"*) ok "banner shows task 2/3";; *) no "banner build position ($B)";; esac
gc_w "$T/src/Main.java"; chk "src write allowed in build" 0 $?
jq -n --arg d "$T" --arg f "$T/src/auth/login.java" '{tool_name:"Write",cwd:$d,tool_input:{file_path:$f,content:"session logic"}}' | sh "$GC" >/dev/null 2>&1
grep -q 'src/auth/login.java.*domain:auth' "$AUD"; chk "auth path write gets domain:auth tag" 0 $?
jq -n --arg d "$T" --arg f "$T/src/StoreTest.java" '{tool_name:"Edit",cwd:$d,tool_input:{file_path:$f,old_string:"assertEquals(2, n)",new_string:"assertEquals(3, n)"}}' | sh "$GC" >/dev/null 2>&1
grep -q 'StoreTest.java test-file assertion-change' "$AUD"; chk "test edit flags assertion-change" 0 $?
A1=$(wc -l < "$AUD")
gc_w "/private/tmp/claude-501/somewhere/probe_spec.py"; chk "outside-repo write allowed" 0 $?
chk "outside-repo write NOT audited (R14)" "$A1" "$(wc -l < "$AUD")"
(cd "$T" && sh "$ST" pin caching 'hotpath/.*') >/dev/null 2>&1; chk "repo pin added" 0 $?
grep -q 'trigger-change pin:caching' "$AUD"; chk "pin audited as trigger-change" 0 $?
jq -n --arg d "$T" --arg f "$T/hotpath/loop.java" '{tool_name:"Write",cwd:$d,tool_input:{file_path:$f,content:"plain code"}}' | sh "$GC" >/dev/null 2>&1
grep -q 'hotpath/loop.java.*domain:caching' "$AUD"; chk "pinned path tags via repo row" 0 $?

echo "=== HANDOFF BOUNDARY (Bundle B) ==="
(cd "$T" && sh "$ST" handoff-pending) >/dev/null 2>&1; chk "handoff-pending sets" 0 $?
B=$(pb_p "one more thing")
case "$B" in *"awaiting /clear"*) ok "banner shows awaiting /clear";; *) no "banner handoff-pending ($B)";; esac
printf '# handoff: demo · build · 2099-01-01T00:00:00Z\n\n## Done\n- t1\n' > "$T/.janus/demo/handoff.md"
O=$(ss_r)
case "$O" in *"disagrees with the file"*) ok "composed handoff timestamp flagged";; *) no "timestamp flag ($O)";; esac
chk "SessionStart cleared handoff-pending" false "$(jq -r '.handoffPending' "$SF")"
case "$O" in *"next: /janus:build (task 2/3)"*) ok "session-start names next TASK mid-build";; *) no "session-start next-task ($O)";; esac
printf '# handoff: demo · build · %s\n\n## Done\n- t1\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$T/.janus/demo/handoff.md"
O=$(ss_r)
case "$O" in *"disagrees"*) no "honest timestamp not flagged";; *"## Done"*) ok "honest timestamp not flagged";; *) no "honest timestamp: hook emitted no snapshot — crashed? ($O)";; esac

echo "=== BUILD DONE → NUDGE + STALE ADVANCE (Bundle B) ==="
printf 'deferred: FR2 coverage note\n' >> "$T/.janus/demo/design.md"   # stale the design again
perl -pi -e 's/^- \[ \] /- [x] /' "$T/.janus/demo/tasks.md"            # tick everything
O=$(sn_r)
case "$O" in *"/janus:verify"*) ok "stop-nudge fires when ledger done";; *) no "stop-nudge fire ($O)";; esac
case "$O" in *"stale sign-off re-approval — design"*) ok "nudge names stale design re-sign (R18)";; *) no "nudge stale line ($O)";; esac
O=$(sn_r); chk "second nudge silent (dedupe)" "" "$O"
ERR=$( (cd "$T" && sh "$ST" advance) 2>&1 >/dev/null ); RC_STAGE=$(jq -r .stage "$SF")
case "$ERR" in *"design was amended after its sign-off"*) ok "advance build→verify warns stale design (R18)";; *) no "advance stale warn ($ERR)";; esac
chk "advanced to verify anyway (warn≠block)" verify "$RC_STAGE"
B=$(pb_p "approve design accepting deferral bookkeeping")
case "$B" in *"sign-off recorded: design"*) ok "operator re-signs design post-deferral";; *) no "re-sign ($B)";; esac

echo "=== VERIFY (park gate) ==="
B=$(pb_p "verifying")
case "$B" in *"VERIFY"*"park"*"approve verify"*) ok "banner: parked verify";; *) no "banner verify ($B)";; esac
gc_b 'echo x | tee src/App.java'; chk "tee to src denied under verify park" 2 $?
gc_b 'echo x | tee /tmp/probe.out'; chk "tee to /tmp allowed" 0 $?
gc_w "/private/tmp/claude-501/sess/xnode_spec.py"; chk "scratchpad probe allowed, no rename needed" 0 $?
gc_w "$T/src/FooTest.java"; chk "CamelCase test file park-allowed (case-insensitive)" 0 $?
jq -n --arg d "$T" --arg f "$T/src/FooTest.java" '{tool_name:"Edit",cwd:$d,tool_input:{file_path:$f,old_string:"assertEquals(1,x)",new_string:"assertEquals(2,x)"}}' | sh "$GC" >/dev/null 2>&1
grep -q 'src/FooTest.java test-file assertion-change' "$AUD" && ok "CamelCase test edit tags assertion-change" || no "CamelCase assertion-change tag"
B=$(pb_p "approve verify")
case "$B" in *"sign-off recorded: verify"*) ok "approve verify records";; *) no "approve verify ($B)";; esac

echo "=== REWORK INVALIDATION (R12 regression) ==="
(cd "$T" && sh "$ST" set-stage build) >/dev/null 2>&1; chk "set-stage backward ok" 0 $?
chk "verify sign-off nulled by rework" null "$(jq -r .signoffs.verify.at "$SF")"
chk "requirements sign-off preserved" 0 $([ "$(jq -r .signoffs.requirements.at "$SF")" != "null" ]; echo $?)
chk "nudged cleared on rework" "" "$(jq -r .nudged "$SF")"
(cd "$T" && sh "$ST" advance) >/dev/null 2>&1
chk "re-advance to verify" verify "$(jq -r .stage "$SF")"

echo "=== OPERATOR LOOSENING + SHIP ==="
B=$(pb_p "gates verify=remind")
case "$B" in *"gate updated: verify=remind"*) ok "operator keystroke loosens verify";; *) no "loosen ($B)";; esac
OUT=$( (cd "$T" && sh "$ST" advance) 2>&1 )
case "$OUT" in *"proceeding (remind policy)"*) ok "remind gate proceeds with logged skip";; *) no "remind proceed ($OUT)";; esac
grep -q 'gate verify=remind not signed off — proceeded' "$LOG" && ok "remind skip recorded in log.md" || no "remind skip log line"
chk "stage=ship" ship "$(jq -r .stage "$SF")"
gc_b 'git commit -m release'; chk "git commit denied under ship park" 2 $?
B=$(pb_p "approve ship")
case "$B" in *"sign-off recorded: ship"*) ok "approve ship records";; *) no "approve ship ($B)";; esac
gc_b 'git commit -m release'; chk "git commit allowed after ship sign-off" 0 $?

echo "=== STATUS + DEGRADED DETECTION ==="
O=$(sh "$STATUS" "$T" 2>/dev/null)
case "$O" in *"feature : demo"*"ship"*) ok "status renders state";; *) no "status ($O)";; esac
case "$O" in *ADVISORY*) no "status: hooks active (no advisory box)";; *) ok "status: hooks active (no advisory box)";; esac
printf '%s %s\n' 100 1970-01-01T00:00:00Z > "$T/.janus/.hooks-observed"
O=$(sh "$STATUS" "$T" 2>/dev/null)
case "$O" in *"ADVISORY ONLY"*) ok "stale stamp triggers ADVISORY box";; *) no "degraded detection ($O)";; esac

echo "===================="
echo "TOTAL: pass=$pass fail=$fail (of $n)"
echo "scratch repo: $T (left in place for inspection)"
[ "$fail" = 0 ]
