# janus-lib.sh — shared state helpers for janus hooks and skill scripts.
# POSIX sh + jq. Source this; do not execute.
#
# Fail-open policy: if jq is missing or state.json is unreadable, callers must
# print a LOUD warning to stderr and exit 0 — a broken hook must never brick a
# session, and a disabled guardrail must never be silent.

JANUS_STAGES="requirements design build verify ship"
JANUS_GATED_STAGES="requirements design verify ship"
JANUS_POLICIES="off remind park confirm"
JANUS_PRESETS="prototype standard strict"

janus_have_jq() { command -v jq >/dev/null 2>&1; }

janus_warn_degraded() { # $1 = reason
  printf '[janus] WARNING: %s — gate enforcement is INACTIVE for this action.\n' "$1" >&2
}

# The loud, boxed advisory-only warning for degraded mode (no hooks running).
# Shared by /janus:status and the init-time env check so the two never drift.
janus_advisory_box() {
  cat <<'EOF'
!!==========================================================================!!
!!  ENFORCEMENT: ADVISORY ONLY IN THIS ENVIRONMENT                          !!
!!                                                                          !!
!!  No janus hook has run recently in this project (.janus/.hooks-observed  !!
!!  is missing or stale). Gates are NOT mechanically enforced here: parked  !!
!!  stages and operator-only sign-offs rely entirely on the model choosing  !!
!!  to honor them. Do not treat gate state as guaranteed.                   !!
!!  To restore enforcement: run bootstrap.sh from the plugin repo, then     !!
!!  start a new session from the project root.                              !!
!!==========================================================================!!
EOF
}

janus_state_file() { # $1 = project dir
  printf '%s/.janus/state.json' "${1:?project dir required}"
}

# Structural validation of state.json. Exits 0 iff valid (includes the D3
# floor: gates.requirements must be "confirm").
janus_state_valid() { # $1 = state file
  jq -e '
    .version == 1
    and (.feature | type == "string" and length > 0)
    and (.stage | IN("requirements","design","build","verify","ship"))
    and (.preset | IN("prototype","standard","strict"))
    and (.gates | type == "object")
    and ([.gates.requirements, .gates.design, .gates.verify, .gates.ship]
         | all(IN("off","remind","park","confirm")))
    and (.gates.requirements == "confirm")
    and (.signoffs | type == "object")
    and ([.signoffs.requirements, .signoffs.design, .signoffs.verify, .signoffs.ship]
         | all(. == null or (type == "object" and (.at | type == "string"))))
    and (.parkAllow | type == "array" and all(type == "string"))
  ' "$1" >/dev/null 2>&1
}

janus_get() { # $1 = state file, $2 = jq filter; prints raw result
  jq -r "$2" "$1"
}

janus_stage() { janus_get "$1" '.stage'; }
janus_feature() { janus_get "$1" '.feature'; }
janus_preset() { janus_get "$1" '.preset'; }

janus_gate_policy() { # $1 = state file, $2 = stage; prints policy or "off"
  jq -r --arg s "$2" '.gates[$s] // "off"' "$1"
}

# Prints the sign-off timestamp for a stage, or "null" if not signed off.
janus_signoff_at() { # $1 = state file, $2 = stage
  jq -r --arg s "$2" '.signoffs[$s].at // "null"' "$1"
}

janus_next_stage() { # $1 = current stage; prints next stage or nothing
  case "$1" in
    requirements) printf 'design\n' ;;
    design)       printf 'build\n' ;;
    build)        printf 'verify\n' ;;
    verify)       printf 'ship\n' ;;
    ship)         ;;
  esac
}

janus_stage_index() { # $1 = stage; prints 0..4, empty if unknown
  case "$1" in
    requirements) printf '0\n' ;;
    design)       printf '1\n' ;;
    build)        printf '2\n' ;;
    verify)       printf '3\n' ;;
    ship)         printf '4\n' ;;
  esac
}

# --- enforcement liveness ----------------------------------------------------
# Hooks are the only writers of .janus/.hooks-observed; its freshness is the
# mechanical proof that enforcement is active. Skills never write it — in an
# environment where hooks don't run, the stamp goes stale and status/init
# report degraded mode. Never decided by model memory.

JANUS_HOOKS_TTL=${JANUS_HOOKS_TTL:-600}   # seconds; a live session re-stamps on every prompt/tool call

# Per-checkout state must never merge across worktrees/branches: state.json is
# per-checkout pipeline state and .hooks-observed is rewritten constantly —
# both are add/add conflict factories on merge. Artifact dirs and surfaces.md
# stay tracked (their conflicts are real content conflicts worth resolving).
# Only creates the file when ABSENT — an operator who wants these tracked
# empties the file rather than deleting it, and we respect the edit.
janus_ensure_gitignore() { # $1 = project dir; no-op unless .janus/ exists
  [ -d "$1/.janus" ] || return 0
  [ -f "$1/.janus/.gitignore" ] && return 0
  printf '%s\n' \
    '# janus: per-checkout state — never merged across worktrees. To track anyway, empty this file (do not delete it).' \
    '.hooks-observed' \
    'state.json' > "$1/.janus/.gitignore" 2>/dev/null || true
}

janus_stamp_hooks() { # $1 = project dir; no-op unless .janus/ exists
  [ -d "$1/.janus" ] || return 0
  janus_ensure_gitignore "$1"
  printf '%s %s\n' "$(date +%s)" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    > "$1/.janus/.hooks-observed" 2>/dev/null || true
}

# Exit 0 iff a janus hook stamped within the TTL; prints the ISO timestamp.
janus_hooks_observed() { # $1 = project dir
  _hb="$1/.janus/.hooks-observed"
  [ -f "$_hb" ] || return 1
  read -r _ep _iso < "$_hb" 2>/dev/null || return 1
  case "$_ep" in '' | *[!0-9]*) return 1 ;; esac
  _now=$(date +%s)
  [ $((_now - _ep)) -le "$JANUS_HOOKS_TTL" ] || return 1
  printf '%s\n' "${_iso:-$_ep}"
}

# Append one timestamped line to the feature's log.md (traceability).
janus_log_line() { # $1 = project dir, $2 = feature, $3 = message
  mkdir -p "$1/.janus/$2"
  printf -- '- %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$3" >> "$1/.janus/$2/log.md"
}

# Append one line to the feature's hook-written audit.log (§4.4).
janus_audit_line() { # $1 = project dir, $2 = feature, $3 = line (already formatted)
  mkdir -p "$1/.janus/$2"
  printf '%s\n' "$3" >> "$1/.janus/$2/audit.log"
}

# Atomic state.json rewrite: $1 = state file, rest = jq args ending in filter.
# Usage: janus_state_update "$sf" --arg s design '.stage = $s'
janus_state_update() {
  _sf=$1; shift
  _tmp="${_sf}.tmp.$$"
  if jq "$@" "$_sf" > "$_tmp" 2>/dev/null && jq -e . "$_tmp" >/dev/null 2>&1; then
    mv "$_tmp" "$_sf"
  else
    rm -f "$_tmp"
    return 1
  fi
}

# Record an operator sign-off. ONLY the operator-keystroke hook path may call
# this (§4.5) — never expose it to the model. Re-approving overwrites the
# whole sign-off object (fresh timestamp, fresh hash) — the keystroke is the
# authority. $4 (optional) = content hash of the approved artifact(s).
janus_write_signoff() { # $1 = state file, $2 = stage, $3 = optional note, $4 = optional hash
  _now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  janus_state_update "$1" --arg s "$2" --arg at "$_now" --arg note "${3:-}" --arg h "${4:-}" \
    '.signoffs[$s] = ({at: $at}
      + (if $note == "" then {} else {note: $note} end)
      + (if $h == "" then {} else {hash: $h} end))'
}

# --- sign-off content hash (advisory staleness detection) ---------------------
# What is hashed: requirements → requirements.md; design → design.md AND
# tasks.md, each file cksum'd SEPARATELY and the per-file values joined with
# "." in that order (a missing file hashes as empty input). One hash over the
# concatenated bytes would be blind to content moved across the file boundary
# — including deleting tasks.md after appending its bytes to design.md.
# Per-file value = POSIX cksum, formatted "<crc>-<bytes>".
# tasks.md is hashed with checkbox STATE normalized ([x]/[X]/[~] → [ ]): the
# build loop must tick boxes, and a tick is bookkeeping, not a design
# amendment — only real ledger edits (task text added/changed/removed,
# deferral justification lines) may diverge the design hash. Without this,
# every handoff+/clear restart opened with a spurious re-approve.
# The hash lives inside the signoff object; it is DISPLAY-ONLY (banner/status
# staleness markers) and never gates anything. If cksum is missing, warn
# loudly and return 1 — callers write the sign-off without a hash (fail open).
janus_artifact_hash() { # $1 = project dir, $2 = feature, $3 = stage (requirements|design)
  if ! command -v cksum >/dev/null 2>&1; then
    printf '[janus] WARNING: cksum not found — sign-off staleness detection is INACTIVE.\n' >&2
    return 1
  fi
  case "$3" in
    requirements) set -- "$1/.janus/$2/requirements.md" ;;
    design)       set -- "$1/.janus/$2/design.md" "$1/.janus/$2/tasks.md" ;;
    *) return 1 ;;
  esac
  _out=''
  for _f in "$@"; do
    case "$_f" in
      */tasks.md) _c=$(sed -E 's/^([-*][[:space:]]+)\[[xX~]\]/\1[ ]/' "$_f" 2>/dev/null | cksum | awk '{print $1 "-" $2}') ;;
      *)          _c=$(cat "$_f" 2>/dev/null | cksum | awk '{print $1 "-" $2}') ;;
    esac
    _out="${_out}${_out:+.}${_c}"
  done
  printf '%s\n' "$_out"
}

# Exit 0 iff the stage is signed off WITH a hash and the current artifact
# content no longer matches it (i.e. amended since sign-off). Signed without
# a hash, unsigned, or hashing unavailable → 1 (not stale; advisory only) —
# but "unavailable" must never be silent: if a hash is stored and cksum has
# since vanished, warn loudly (once per process) that detection is inactive.
janus_signoff_stale() { # $1 = project dir, $2 = state file, $3 = stage
  _h=$(jq -r --arg s "$3" '.signoffs[$s].hash // ""' "$2" 2>/dev/null) || return 1
  [ -n "$_h" ] || return 1
  if ! command -v cksum >/dev/null 2>&1; then
    if [ -z "${_JANUS_CKSUM_WARNED:-}" ]; then
      _JANUS_CKSUM_WARNED=1
      printf '[janus] WARNING: cksum not found — sign-off staleness detection is INACTIVE.\n' >&2
    fi
    return 1
  fi
  _cur=$(janus_artifact_hash "$1" "$(janus_feature "$2")" "$3" 2>/dev/null) || return 1
  [ "$_cur" != "$_h" ]
}

# Change a gate policy. Refuses to lower gates.requirements below confirm (D3).
janus_set_gate() { # $1 = state file, $2 = stage, $3 = policy
  case " $JANUS_POLICIES " in *" $3 "*) ;; *) return 1 ;; esac
  case " $JANUS_GATED_STAGES " in *" $2 "*) ;; *) return 1 ;; esac
  if [ "$2" = "requirements" ] && [ "$3" != "confirm" ]; then
    printf '[janus] refused: the requirements gate is always confirm (hard floor).\n' >&2
    return 1
  fi
  janus_state_update "$1" --arg s "$2" --arg p "$3" '.gates[$s] = $p'
}

# Glob matching is done in jq, not shell `case`: case-pattern semantics differ
# between sh and zsh (zsh does not glob-expand unquoted variables in patterns),
# and this lib gets sourced by both. Standard glob semantics: `*`/`?` do not
# cross `/`, `**` does, a leading `**/` also matches zero directories.
JANUS_GLOB2RE='def glob2re:
  gsub("(?<c>[.+^$(){}\\[\\]|\\\\])"; "\\" + .c)
  | gsub("\\*\\*/"; "\u0001") | gsub("\\*\\*"; "\u0002")
  | gsub("\\*"; "[^/]*") | gsub("\\?"; "[^/]")
  | gsub("\u0001"; "(.*/)?") | gsub("\u0002"; ".*");'

janus_glob_match() { # $1 = pattern, $2 = path
  jq -ne --arg g "$1" --arg p "$2" \
    "$JANUS_GLOB2RE"' $p | test("^" + ($g | glob2re) + "$")' >/dev/null
}

# Exit 0 iff $2 (project-relative path) matches any parkAllow pattern.
# Case-insensitive: `**/*test*` must cover StoreTest.java (CamelCase test
# conventions), matching the audit tagger's semantics.
janus_park_allows() { # $1 = state file, $2 = path
  jq -e --arg p "$2" \
    "$JANUS_GLOB2RE"' [.parkAllow[]? | "^" + glob2re + "$"]
     | any(. as $re | $p | test($re; "i"))' "$1" >/dev/null
}

# Seed a gates object for a preset (JSON on stdout). Requirements is confirm
# in every preset (D3).
janus_preset_gates() { # $1 = preset
  case "$1" in
    prototype) printf '{"requirements":"confirm","design":"remind","verify":"remind","ship":"park"}\n' ;;
    standard)  printf '{"requirements":"confirm","design":"park","verify":"park","ship":"park"}\n' ;;
    strict)    printf '{"requirements":"confirm","design":"confirm","verify":"confirm","ship":"confirm"}\n' ;;
    *) return 1 ;;
  esac
}
