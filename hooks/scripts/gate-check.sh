#!/bin/sh
# gate-check.sh — PreToolUse enforcement core (§4.4).
# Exit 2 denies the tool call (harness-enforced, works even in dangerous mode).
# Fail-open policy: any breakage here must warn loudly and exit 0, never brick.
set -u

. "$(dirname "$0")/janus-lib.sh"

INPUT=$(cat 2>/dev/null || true)

if ! janus_have_jq; then
  janus_warn_degraded "jq not found on PATH"
  exit 0
fi

DIR=${CLAUDE_PROJECT_DIR:-$(printf '%s' "$INPUT" | jq -r '.cwd // "."')}
janus_stamp_hooks "$DIR"   # liveness proof for degraded-mode detection
SF=$(janus_state_file "$DIR")
[ -f "$SF" ] || exit 0
if ! janus_state_valid "$SF"; then
  janus_warn_degraded ".janus/state.json failed validation"
  exit 0
fi

TOOL=$(printf '%s' "$INPUT" | jq -r '.tool_name // ""')
FEATURE=$(janus_feature "$SF")
STAGE=$(janus_stage "$SF")
POLICY=$(janus_gate_policy "$SF" "$STAGE")
SIGNED=$(janus_signoff_at "$SF" "$STAGE")

BLOCKING=no
if [ "$SIGNED" = "null" ] && { [ "$POLICY" = "park" ] || [ "$POLICY" = "confirm" ]; }; then
  BLOCKING=yes
fi

deny() { printf '[janus] deny: %s\n' "$1" >&2; exit 2; }

# Make a tool path project-relative for parkAllow matching and audit lines.
# Lexically normalize FIRST (resolve `.`/`..`, collapse `//`) so a traversal
# path like `src/../.janus/state.json` or `$DIR//.janus/state.json` cannot slip
# past the Rule-2 literal case-match — both resolve to `.janus/state.json`, and
# the OS would write there regardless. No filesystem access: the target may not
# exist yet (Write creates it), so this is a pure lexical resolution.
rel_path() {
  _p=$1
  case "$_p" in /*) ;; *) _p="$DIR/$_p" ;; esac
  _out=""
  _rest=$_p
  while [ -n "$_rest" ]; do
    _seg=${_rest%%/*}
    case "$_rest" in */*) _rest=${_rest#*/} ;; *) _rest="" ;; esac
    case "$_seg" in
      ''|.) ;;
      ..)   _out=${_out%/*} ;;
      *)    _out="$_out/$_seg" ;;
    esac
  done
  [ -n "$_out" ] || _out=/
  case "$_out" in
    "$DIR"/*) printf '%s\n' "${_out#"$DIR"/}" ;;
    "$DIR")   printf '.\n' ;;
    *)        printf '%s\n' "$_out" ;;
  esac
}

case "$TOOL" in
  Edit|Write|NotebookEdit)
    FP=$(printf '%s' "$INPUT" | jq -r '.tool_input.file_path // .tool_input.notebook_path // ""')
    [ -n "$FP" ] || exit 0
    REL=$(rel_path "$FP")

    # Paths outside the project root (rel_path leaves them absolute) are out
    # of scope on both counts: the park gate protects this repo's tree, and
    # audit.log exists for verify's write-vs-ledger reconciliation — logging
    # scratchpad/user-memory writes only forces verify to improvise verdicts
    # for paths no task could ever declare.
    case "$REL" in /*) exit 0 ;; esac

    # Rule 2: state.json and audit.log are hook-managed — the model never
    # writes them. This is what makes sign-offs and the audit trail unforgeable.
    case "$REL" in
      .janus/state.json)
        deny "sign-offs and gates are operator-only. The operator types \"approve <stage>\" or \"gates <stage>=<policy>\". Stage transitions: sh \"\$CLAUDE_PLUGIN_ROOT/hooks/scripts/state-tool.sh\" advance" ;;
      .janus/*/audit.log)
        deny "audit.log is hook-written and append-only — it is the tamper-proof record verify checks against" ;;
    esac

    # Rule 3: unsatisfied park/confirm gate blocks writes outside parkAllow.
    if [ "$BLOCKING" = "yes" ] && ! janus_park_allows "$SF" "$REL"; then
      deny "gate ${STAGE}=${POLICY} is not signed off — \"$REL\" is outside parkAllow (safe prep: docs, tests, .janus files). The operator approves with: approve ${STAGE}"
    fi

    # Rule 4: append the unforgeable audit line.
    TS=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    LINE="$TS $TOOL $REL"
    # Case-insensitive: CamelCase conventions (StoreTest.java, FooSpec.kt)
    # must tag too — verify's assertion-change recall rides on this.
    RELL=$(printf '%s' "$REL" | tr '[:upper:]' '[:lower:]')
    IS_TEST=no
    case "$RELL" in *test*|*spec*) IS_TEST=yes; LINE="$LINE test-file" ;; esac
    if [ "$TOOL" = "Edit" ] && [ "$IS_TEST" = "yes" ]; then
      OLD=$(printf '%s' "$INPUT" | jq -r '.tool_input.old_string // ""')
      if [ -n "$OLD" ] && printf '%s' "$OLD" | grep -qE 'assert|expect\(|toBe|toEqual|should\.|XCTAssert'; then
        LINE="$LINE assertion-change"
      fi
    fi
    # Tamper flag: editing the repo pin table is permitted but always audited;
    # verify demands a log.md justification for every trigger-change entry.
    case "$REL" in .janus/cards/triggers.tsv) LINE="$LINE trigger-change" ;; esac
    # Domain tags come from the plugin table PLUS the repo-local pin table
    # (.janus/cards/triggers.tsv). Extend semantics: a repo row with a card
    # name that also exists in the plugin table adds patterns, never replaces
    # them — a path is tagged if it matches EITHER row (tag emitted once).
    CONTENT=$(printf '%s' "$INPUT" | jq -r '.tool_input.new_string // .tool_input.content // .tool_input.new_source // ""')
    for TRIGGERS in "${CLAUDE_PLUGIN_ROOT:-$(dirname "$0")/../..}/cards/triggers.tsv" "$DIR/.janus/cards/triggers.tsv"; do
      [ -f "$TRIGGERS" ] || continue
      while IFS="$(printf '\t')" read -r CARD PATH_RE KW_RE || [ -n "$CARD" ]; do
        case "$CARD" in ''|'#'*) continue ;; esac
        case " $LINE " in *" domain:$CARD "*) continue ;; esac
        # `--` is mandatory: a pathRegex/keywordRegex beginning with `-` would
        # otherwise be parsed by grep as options (ugrep reads `-v…` as invert),
        # silently inverting every match. Validation in state-tool.sh uses `--`
        # too, so a leading-dash pin must be interpreted identically here.
        if printf '%s' "$REL" | grep -qE -- "$PATH_RE" 2>/dev/null; then
          LINE="$LINE domain:$CARD"
        elif [ -n "${KW_RE:-}" ] && printf '%s' "$CONTENT" | grep -qE -- "$KW_RE" 2>/dev/null; then
          LINE="$LINE domain:$CARD"
        fi
      done < "$TRIGGERS"
    done
    janus_audit_line "$DIR" "$FEATURE" "$LINE"
    ;;

  Bash)
    CMD=$(printf '%s' "$INPUT" | jq -r '.tool_input.command // ""')
    [ -n "$CMD" ] || exit 0

    # Rule 2 (best-effort for shell): block obvious attempts to rewrite the
    # hook-managed files or to call the lib's state-mutating functions.
    if printf '%s' "$CMD" | grep -qE '(>|>>)[[:space:]]*"?[^ ;|&]*state\.json|(sed[[:space:]]+-i|mv|cp|rm)[[:space:]][^;|&]*state\.json'; then
      deny "state.json is hook-managed — use \"\$CLAUDE_PLUGIN_ROOT/hooks/scripts/state-tool.sh\"; sign-offs are operator-only (approve <stage>)"
    fi
    if printf '%s' "$CMD" | grep -qE '(>|>>)[[:space:]]*"?[^ ;|&]*audit\.log|(sed[[:space:]]+-i|mv|cp|rm)[[:space:]][^;|&]*audit\.log'; then
      deny "audit.log is hook-written and append-only"
    fi
    if printf '%s' "$CMD" | grep -qE 'janus_write_signoff|janus_state_update|janus_set_gate|janus_preset_gates'; then
      deny "janus state-mutating functions are hook-only — sign-offs come from the operator typing \"approve <stage>\""
    fi
    if printf '%s' "$CMD" | grep -qE '\brm[[:space:]][^;|&]*\.janus\b'; then
      deny "refusing to delete .janus state"
    fi

    # Tamper flag (best-effort for shell): a write-shaped command aimed at the
    # repo pin table is permitted but audited as trigger-change (§5.8 protocol).
    if printf '%s' "$CMD" | grep -qE '(>|>>|tee([[:space:]]+-a)?[[:space:]]|sed[[:space:]]+-i)[^;|&]*triggers\.tsv'; then
      janus_audit_line "$DIR" "$FEATURE" "$(date -u +%Y-%m-%dT%H:%M:%SZ) Bash .janus/cards/triggers.tsv trigger-change"
    fi

    # Rule 3 (best-effort): while a gate blocks, deny shell writes to
    # non-parkAllow targets and history-publishing git commands.
    if [ "$BLOCKING" = "yes" ]; then
      if printf '%s' "$CMD" | grep -qE '\bgit[[:space:]]+(commit|push|merge|tag)\b'; then
        deny "gate ${STAGE}=${POLICY} is not signed off — no commits/pushes while a gate is parked. The operator approves with: approve ${STAGE}"
      fi
      # Strip heredoc BODIES first: they are program text, not shell — a
      # Python `-> B(7071)` inside one otherwise reads as a redirect (the
      # live false positive that pushed a model into allowlist-gaming). The
      # opener line is kept, so a real redirect on it (cmd <<EOF > out.txt)
      # is still seen. Then strip quoted strings: a literal < or > inside a
      # quoted argument (e.g. grep -q '<expected line>' out.txt) is data,
      # not a redirect. Then drop `->`/`=>` arrows (code text; a genuine
      # `foo->bar` shell redirect is vanishingly rare — best-effort accepts
      # the miss). Redirects whose TARGET is itself quoted are missed too;
      # accepted — Bash matching is best-effort by design, Write/Edit is the
      # strong path.
      STRIPPED=$(printf '%s\n' "$CMD" | awk '
        indoc { if ($0 ~ ("^[[:space:]]*" tag "$")) indoc = 0; next }
        {
          if (match($0, /<<-?[[:space:]]*["'\'']?[A-Za-z_][A-Za-z_0-9]*/)) {
            tag = substr($0, RSTART, RLENGTH)
            sub(/^<<-?[[:space:]]*["'\'']?/, "", tag)
            indoc = 1
          }
          print
        }' | sed -E "s/'[^']*'//g; s/\"[^\"]*\"//g; s/[-=]>/ /g")
      # A target containing ( or ) cannot be a real unquoted shell redirect
      # target (syntax error) — it is code text; drop it, never deny on it.
      TARGETS=$(printf '%s' "$STRIPPED" | grep -oE '(>|>>)[[:space:]]*"?[^ ;|&"]+|tee([[:space:]]+-a)?[[:space:]]+"?[^ ;|&"]+|sed[[:space:]]+-i[^;|&]*[[:space:]]"?[^ ;|&"]+$' \
        | sed -E 's/^(>>?|tee([[:space:]]+-a)?|sed[[:space:]]+-i[^ ]*)[[:space:]]*"?//; s/"$//' \
        | grep -vE '[()]|^(/dev/null|&[0-9]|/tmp/|/private/tmp/)' || true)
      for T in $TARGETS; do
        RT=$(rel_path "$T")
        # Outside the project root: the park gate protects this repo's tree.
        case "$RT" in /*) continue ;; esac
        if ! janus_park_allows "$SF" "$RT"; then
          deny "gate ${STAGE}=${POLICY} is not signed off — shell write to \"$RT\" is outside parkAllow. The operator approves with: approve ${STAGE}"
        fi
      done
    fi
    ;;
esac

exit 0
