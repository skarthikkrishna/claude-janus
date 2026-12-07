#!/bin/sh
# Bundle B smoke tests: R18 (advance/nudge/session-start staleness + next-task
# signals) and R19's mechanical half (handoff header vs mtime cross-check).
set -u

PLUGIN=$(cd "$(dirname "$0")/.." && pwd)
ST="$PLUGIN/hooks/scripts/state-tool.sh"
SN="$PLUGIN/hooks/scripts/stage-nudge.sh"
SS="$PLUGIN/hooks/scripts/session-start.sh"
export CLAUDE_PLUGIN_ROOT="$PLUGIN"

T=$(mktemp -d)
export CLAUDE_PROJECT_DIR="$T"
export JANUS_PROJECT_DIR="$T"
mkdir -p "$T/.janus/feat"

pass=0; fail=0
ok() { pass=$((pass+1)); echo "PASS: $1"; }
no() { fail=$((fail+1)); echo "FAIL: $1"; }

mkstate() { # $1 stage, $2 design signoff json, $3 verify signoff json, $4 nudged
cat > "$T/.janus/state.json" <<EOF
{
  "version": 1, "feature": "feat", "stage": "$1", "preset": "standard",
  "gates": {"requirements":"confirm","design":"park","verify":"park","ship":"park"},
  "signoffs": {"requirements":null,"design":${2:-null},"verify":${3:-null},"ship":null},
  "parkAllow": [".janus/**","**/*.md","**/*test*","**/*spec*"],
  "nudged": "${4:-}"
}
EOF
}

# Design artifacts + a signed design hash, then amend design.md to go stale.
printf '# design v1\n' > "$T/.janus/feat/design.md"
printf -- '- [ ] t1\n- [ ] t2\n- [x] t0\n' > "$T/.janus/feat/tasks.md"
. "$PLUGIN/hooks/scripts/janus-lib.sh"
H=$(janus_artifact_hash "$T" feat design)
SIGNED_DESIGN="{\"at\":\"2026-07-05T17:00:00Z\",\"hash\":\"$H\"}"
printf 'amended line\n' >> "$T/.janus/feat/design.md"   # now stale

# 1. advance build->verify warns about stale DESIGN (previously silent)
mkstate build "$SIGNED_DESIGN" null ""
ERR=$( (cd "$T" && sh "$ST" advance) 2>&1 >/dev/null )
echo "$ERR" | grep -q 'design was amended after its sign-off' \
  && ok "advance build->verify warns on stale design" \
  || no "advance build->verify warns on stale design (got: $ERR)"
[ "$(jq -r .stage "$T/.janus/state.json")" = "verify" ] \
  && ok "advance still advanced (warn, never block)" || no "advance still advanced"

# 2. advance with fresh design: no warning
printf '# design v1\n' > "$T/.janus/feat/design.md"
H2=$(janus_artifact_hash "$T" feat design)
mkstate build "{\"at\":\"2026-07-05T17:00:00Z\",\"hash\":\"$H2\"}" null ""
ERR=$( (cd "$T" && sh "$ST" advance) 2>&1 >/dev/null )
echo "$ERR" | grep -q 'amended after its sign-off' \
  && no "no warning when design fresh" || ok "no warning when design fresh"

# 3. stage-nudge at parked verify includes the stale re-sign line
printf 'amended again\n' >> "$T/.janus/feat/design.md"
mkstate verify "$SIGNED_DESIGN" null ""
OUT=$(jq -n --arg d "$T" '{cwd:$d, stop_hook_active:false}' | sh "$SN" 2>/dev/null)
echo "$OUT" | grep -q 'approve verify' && ok "nudge names the gate keystroke" || no "nudge names the gate keystroke"
echo "$OUT" | grep -q 'stale sign-off re-approval — design' \
  && ok "nudge also names stale design re-sign" || no "nudge also names stale design re-sign (got: $OUT)"

# 4. session-start mid-build says next task, not next stage
mkstate build null null ""
OUT=$(jq -n --arg d "$T" '{cwd:$d}' | sh "$SS" 2>/dev/null)
echo "$OUT" | grep -q 'next: /janus:build (task 2/3)' \
  && ok "session-start mid-build names task 2/3" || no "session-start mid-build names task 2/3 (got: $(echo "$OUT" | head -3))"
echo "$OUT" | grep -q 'next: /janus:verify' && no "no early verify pointer" || ok "no early verify pointer"

# 5. session-start with all tasks ticked falls back to next stage
printf -- '- [x] t1\n- [x] t2\n' > "$T/.janus/feat/tasks.md"
OUT=$(jq -n --arg d "$T" '{cwd:$d}' | sh "$SS" 2>/dev/null)
echo "$OUT" | grep -q 'next: /janus:verify' \
  && ok "ledger done -> next: verify" || no "ledger done -> next: verify"

# 6. handoff header timestamp cross-check: composed future timestamp flagged
printf '# handoff: feat · build · 2099-01-01T00:00:00Z\n\n## Done\n- x\n' > "$T/.janus/feat/handoff.md"
OUT=$(jq -n --arg d "$T" '{cwd:$d}' | sh "$SS" 2>/dev/null)
echo "$OUT" | grep -q 'disagrees with the file' \
  && ok "composed handoff timestamp flagged" || no "composed handoff timestamp flagged"

# 7. honest timestamp: no flag
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
printf '# handoff: feat · build · %s\n\n## Done\n- x\n' "$NOW" > "$T/.janus/feat/handoff.md"
OUT=$(jq -n --arg d "$T" '{cwd:$d}' | sh "$SS" 2>/dev/null)
if echo "$OUT" | grep -q 'disagrees with the file'; then no "honest timestamp not flagged"
elif echo "$OUT" | grep -q '## Done'; then ok "honest timestamp not flagged"
else no "honest timestamp: hook emitted no snapshot (crashed?)"; fi

# 8. headerless/odd handoff: fail open, snapshot still injected
printf 'no header here\njust text\n' > "$T/.janus/feat/handoff.md"
OUT=$(jq -n --arg d "$T" '{cwd:$d}' | sh "$SS" 2>/dev/null)
echo "$OUT" | grep -q 'handoff snapshot' && ok "handoff w/o timestamp still injected" || no "handoff w/o timestamp still injected"
echo "$OUT" | grep -q 'disagrees' && no "no false flag w/o timestamp" || ok "no false flag w/o timestamp"

# ---- handoff-pending marker lifecycle ----
PB="$PLUGIN/hooks/scripts/prompt-banner.sh"
mkstate build null null ""
printf -- '- [ ] t1\n' > "$T/.janus/feat/tasks.md"

(cd "$T" && sh "$ST" handoff-pending) >/dev/null 2>&1
[ "$(jq -r '.handoffPending' "$T/.janus/state.json")" = "true" ] \
  && ok "handoff-pending set" || no "handoff-pending set"
grep -q 'restart pending' "$T/.janus/feat/log.md" \
  && ok "marker set logged" || no "marker set logged"

OUT=$(jq -n --arg d "$T" '{prompt:"what is left?", cwd:$d}' | sh "$PB" 2>/dev/null)
echo "$OUT" | grep -q 'awaiting /clear' \
  && ok "banner shows awaiting /clear" || no "banner shows awaiting /clear"

OUT=$(jq -n --arg d "$T" '{cwd:$d}' | sh "$SS" 2>/dev/null)
[ "$(jq -r '.handoffPending' "$T/.janus/state.json")" = "false" ] \
  && ok "SessionStart clears marker" || no "SessionStart clears marker"

(cd "$T" && sh "$ST" handoff-pending) >/dev/null 2>&1
(cd "$T" && sh "$ST" handoff-pending clear) >/dev/null 2>&1
[ "$(jq -r '.handoffPending' "$T/.janus/state.json")" = "false" ] \
  && ok "explicit clear works" || no "explicit clear works"
grep -q 'continuing in-session' "$T/.janus/feat/log.md" \
  && ok "clear logged" || no "clear logged"

OUT=$(jq -n --arg d "$T" '{prompt:"hi", cwd:$d}' | sh "$PB" 2>/dev/null)
echo "$OUT" | grep -q 'awaiting /clear' \
  && no "banner clean after clear" || ok "banner clean after clear"

# state stays valid with the extra field
janus_state_valid "$T/.janus/state.json" \
  && ok "state.json still validates with handoffPending" || no "state.json still validates with handoffPending"

echo "----"
echo "pass=$pass fail=$fail"
rm -rf "$T"
[ "$fail" = 0 ]
