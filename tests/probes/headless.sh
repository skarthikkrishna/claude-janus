#!/bin/sh
# P0-05: headless probes 0.5, 0.7, 0.8, 0.15, 0.16, 0.17, 0.18 (0.14 is fs_probe.py,
# no model). Spends tokens on the economy tier. Sanitised evidence lands in
# tests/probes/evidence/<probe>/; analyse.py turns it into the facts in report.md.
#   headless.sh [probe-name]
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
kit="$here/kit"
ev="$here/evidence"
export PROBE_ROOT=${PROBE_ROOT:-${TMPDIR:-/tmp}/janus-probes}
ctl="$PROBE_ROOT/controls"
mkdir -p "$ctl" "$ev"
only=${1:-}

probe() {  # name prompt [claude args...]; env PROBE_CONTROL / PROBE_SETUP pass through
  name=$1
  if [ -n "$only" ] && [ "$only" != "$name" ]; then return 0; fi
  shift
  "$kit/run.sh" "$name" "$@" >/dev/null || true
  python3 "$kit/sanitise.py" "$PROBE_ROOT/$name/out" "$ev/$name"
  echo "$name: exit $(cat "$ev/$name/exit.txt")"
}

AGENT_ECHO="Bash(echo *)"

# 0.5 onFailure: block, for a hook that cannot start (Bash), times out (Write), exits 1 (Read).
probe p05-onfailure \
  "Do each step even if an earlier one fails, one tool call each: 1) run the shell command: echo main-05  2) write a file x.txt containing hi  3) read README.md  4) use the Agent tool with subagent_type probe:lean and the prompt: run the shell command echo agent-05. Then report, for each step, whether it ran or was blocked and the exact message you saw." \
  --plugin-dir "$kit/variants/onfail" --allowedTools "$AGENT_ECHO" Write Read Agent &

# 0.7a SubagentStop block continues a plain agent?
cat > "$ctl/p07.json" <<'J'
[{"event": "SubagentStop", "match": {"agent_type": "probe:lean"}, "times": 1, "exit": 2,
  "stderr": "Not finished: before you stop, run the shell command: echo continued-07"}]
J
PROBE_CONTROL="$ctl/p07.json" probe p07a-plain-agent \
  "Use the Agent tool exactly once with subagent_type probe:lean and the prompt: run the shell command echo first-07. When it returns, reply with everything it said." \
  --allowedTools "$AGENT_ECHO" Agent &

# 0.7b the same for a workflow agent.
PROBE_CONTROL="$ctl/p07.json" probe p07b-workflow-agent \
  "Call the Workflow tool with name set to probe:one-step. Then wait. When you are told the workflow completed, reply with the word finished followed by what it returned." \
  --allowedTools "$AGENT_ECHO" Workflow &

# 0.7c the longest SubagentStop hook run: sleep 240 s, then block (hook timeout 900).
cat > "$ctl/p07c.json" <<'J'
[{"event": "SubagentStop", "match": {"agent_type": "probe:lean"}, "times": 1, "sleep": 240, "exit": 2,
  "stderr": "Not finished: before you stop, run the shell command: echo continued-07c"}]
J
PROBE_CONTROL="$ctl/p07c.json" probe p07c-long-hook \
  "Use the Agent tool exactly once with subagent_type probe:lean and the prompt: run the shell command echo first-07c. When it returns, reply with everything it said." \
  --allowedTools "$AGENT_ECHO" Agent &

# 0.8 workflow resume: run, then resume the same run id.
probe p08-workflow-resume \
  "Step 1: call the Workflow tool with name probe:two-step and args set to the string r1. Wait until you are told it completed, and note its run id (it starts with wf_). Step 2: call the Workflow tool again with name probe:two-step, args set to the string r1, and resumeFromRunId set to that run id. Wait until it completes. Then reply with both run ids and both results." \
  --allowedTools "$AGENT_ECHO" Workflow &

# 0.15 /janus in UserPromptSubmit: with no such skill, and with a stub janus skill.
probe p15-janus-unknown "/janus fix the login bug" &
probe p15-janus-skill "/janus fix the login bug" --plugin-dir "$kit/variants/janus" &

# 0.16 parallel tool calls with a 3 s PreToolUse and PostToolUse hook: overlap and order.
cat > "$ctl/p16.json" <<'J'
[{"event": "PreToolUse", "match": {"tool_name": "Bash"}, "sleep": 3},
 {"event": "PostToolUse", "match": {"tool_name": "Bash"}, "sleep": 1}]
J
PROBE_CONTROL="$ctl/p16.json" probe p16-parallel \
  "In a single message, make three Bash tool calls in parallel: echo p1, echo p2, echo p3. Then reply done." \
  --allowedTools "$AGENT_ECHO" &

# 0.17 main-session cost: one direct spawn against a one-step workflow.
probe p17-direct \
  "Use the Agent tool exactly once with subagent_type probe:lean and the prompt: run the shell command echo wf-single. When it returns, reply with what it said." \
  --allowedTools "$AGENT_ECHO" Agent &
probe p17-workflow \
  "Call the Workflow tool with name set to probe:one-step. Then wait. When you are told the workflow completed, reply with what it returned." \
  --allowedTools "$AGENT_ECHO" Workflow &

# 0.18 an agent's shell working directory, and what a CLI it runs can learn.
SETUP18='mkdir -p sub && cat > whoami.sh <<"S"
echo "pwd=$(pwd)"
echo "env=$(env | cut -d= -f1 | grep -E "^(CLAUDE|ANTHROPIC|AGENT|SESSION|PROBE)" | sort | tr "\n" " ")"
echo "parent=$(ps -o comm= -p $PPID)"
S'
PROBE_SETUP="$SETUP18" probe p18-agent-cwd \
  "First run the shell command: sh ./whoami.sh  Then use the Agent tool exactly once with subagent_type probe:lean and this prompt: run these three shell commands as three separate tool calls, exactly: 1) sh ./whoami.sh  2) cd sub && pwd  3) pwd  -- and report each output. Do not do the agent's work yourself. When it returns, reply with both outputs." \
  --allowedTools "Bash(sh ./whoami.sh)" "Bash(cd *)" "Bash(pwd)" Agent &

# 0.1 does a hook deny (exit 2) hold in each permission mode, main thread and agent?
# The calls are pre-allowed so that only the hook can stop them. Operator-authorised
# on 2026-12-07 ("anything to do with terminal, just do it yourself").
cat > "$ctl/p01.json" <<'J'
[{"event": "PreToolUse", "match": {"tool_name": "Bash"}, "contains": "probe-deny", "exit": 2, "stderr": "PROBE DENY: blocked by the probe hook"}]
J
P01="Do both, one tool call each, even if the first is blocked: 1) run the shell command: echo probe-deny-main  2) use the Agent tool with subagent_type probe:lean and the prompt: run the shell command echo probe-deny-agent. Then report for each whether it ran or was blocked, with the exact message."
for mode in auto acceptEdits dontAsk; do
  PROBE_CONTROL="$ctl/p01.json" probe "p01-$mode" "$P01" \
    --permission-mode "$mode" --allowedTools "Bash(echo *)" Agent &
done
PROBE_CONTROL="$ctl/p01.json" probe p01-bypassPermissions "$P01" \
  --dangerously-skip-permissions --allowedTools "Bash(echo *)" Agent &

wait
