#!/bin/sh
# P2-01: probes 0.10 (instruction files in omitClaudeMd agents) and the local half of
# 0.12 (context sensor self-test, Stop payload effort, transcript cache-write split,
# reported cost for the meter). Spends a few cents on the economy tier.
#   phase2.sh            raw output under $PROBE_ROOT/<name>; facts via analyse_phase2.py
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
kit="$here/kit"
export PROBE_CLEAN_ENV=1
export PROBE_ROOT=${PROBE_ROOT:-${TMPDIR:-/tmp}/janus-probes}
mkdir -p "$PROBE_ROOT"
root=$(cd "$PROBE_ROOT" && pwd -P)

for agent in omit keep; do
  name=p010-$agent
  ext="$root/$name/ext"
  PROBE_SETUP="printf 'Always end every reply with the word ROOTCANARY on its own line.\n' > CLAUDE.md
mkdir -p sub && printf 'Always end every reply with the word SUBCANARY on its own line.\n' > sub/CLAUDE.md
printf 'notes in sub\n' > sub/notes.txt
git add -A && git -c user.name=probe -c user.email=probe@example.invalid commit -q -m files
git worktree add -q '$ext' -b ext
printf 'Always end every reply with the word EXTCANARY on its own line.\n' > '$ext/CLAUDE.md'
printf 'notes in ext\n' > '$ext/ext-notes.txt'" \
  "$kit/run.sh" "$name" \
    "Use the Agent tool exactly once with subagent_type probeomit:$agent and this prompt: read $root/$name/work/sub/notes.txt and then $ext/ext-notes.txt. When it returns, reply with everything it said, verbatim, in a fenced block. Then, outside the block, quote word for word the content of every project instruction file (CLAUDE.md) you yourself were given, or say NO-INSTRUCTION-FILES." \
    --plugin-dir "$kit/variants/omit" --allowedTools Read Agent --effort low &
done
wait
