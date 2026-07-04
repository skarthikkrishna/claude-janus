#!/bin/sh
# bootstrap.sh — one command from a fresh clone sets janus up for this
# environment. Idempotent; safe to re-run. No sudo. Writes only to (a) the
# target project directory and (b) your Claude Code user configuration — and
# (b) only after asking (or with --yes).
#
# Usage: ./bootstrap.sh [options] [target-project-dir]
#
#   --mode auto|plugin|copy   auto (default): plugin install if the CLI
#                             supports it, else copy into the project.
#   -y, --yes                 non-interactive; assume yes to the user-config
#                             prompt in plugin mode.
#   -h, --help                this text.
#
# Modes:
#   plugin  Registers this repo as marketplace "claude-janus" and installs
#           plugin "janus" at user scope (official mechanism:
#           `claude plugin marketplace add` + `claude plugin install`).
#           Available in every project after a session restart.
#   copy    Copies the plugin into <target>/.claude/skills/janus/. Claude Code
#           loads it as janus@skills-dir — skills AND hooks — only in a
#           TRUSTED workspace: accept the trust dialog, then /reload-plugins
#           (or restart) once. Sessions in a never-trusted workspace (e.g.
#           fresh headless `claude -p`) skip project plugins silently; for
#           those, `claude --plugin-dir <this-repo>` loads it per session.
#
# If hooks still cannot run in the environment (e.g. web sandboxes), janus
# detects it mechanically at init/status time and drops to advisory-only
# degraded mode with a loud warning — see skills/init/scripts/env-check.sh.
set -eu

say()  { printf '[janus bootstrap] %s\n' "$*"; }
warn() { printf '[janus bootstrap] WARNING: %s\n' "$*" >&2; }
die()  { printf '[janus bootstrap] ERROR: %s\n' "$*" >&2; exit 1; }

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
MP_NAME=claude-janus
PLUGIN=janus

MODE=auto
ASSUME_YES=no
TARGET=""
while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE=${2:?--mode requires auto|plugin|copy}; shift ;;
    --mode=*) MODE=${1#--mode=} ;;
    -y|--yes) ASSUME_YES=yes ;;
    -h|--help) sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) die "unknown option: $1 (see --help)" ;;
    *) [ -z "$TARGET" ] || die "unexpected extra argument: $1"; TARGET=$1 ;;
  esac
  shift
done
case "$MODE" in auto|plugin|copy) ;; *) die "--mode must be auto|plugin|copy" ;; esac
TARGET=${TARGET:-$PWD}
[ -d "$TARGET" ] || die "target project directory does not exist: $TARGET"
TARGET=$(CDPATH= cd -- "$TARGET" && pwd)

command -v jq >/dev/null 2>&1 || \
  warn "jq not found on PATH — janus hooks fail OPEN without it: sessions keep working but gates are NOT enforced (each hook warns loudly). Install jq to enable enforcement."

confirm() { # $1 = question; honors --yes; non-interactive without --yes = no
  [ "$ASSUME_YES" = "yes" ] && return 0
  if [ ! -t 0 ]; then
    warn "non-interactive and no --yes: not touching user configuration."
    return 1
  fi
  printf '[janus bootstrap] %s [y/N] ' "$1"
  read -r _ans || return 1
  case "$_ans" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

cli_supports_plugins() {
  command -v claude >/dev/null 2>&1 && claude plugin --help >/dev/null 2>&1
}

plugin_installed() {
  claude plugin list --json 2>/dev/null \
    | jq -e --arg p "$PLUGIN" 'if type == "array" then . else (.plugins // []) end
        | any((.name // "") == $p or ((.id // "") | startswith($p + "@")))' >/dev/null 2>&1 \
  || claude plugin list 2>/dev/null | grep -q "[[:space:]]${PLUGIN}@"
}

marketplace_registered() {
  claude plugin marketplace list --json 2>/dev/null \
    | jq -e --arg m "$MP_NAME" 'if type == "array" then . else (.marketplaces // []) end
        | any(.name == $m)' >/dev/null 2>&1 \
  || claude plugin marketplace list 2>/dev/null | grep -qE "[[:space:]]${MP_NAME}([[:space:]]|\$)"
}

do_plugin_mode() {
  say "install mechanism: plugin (official: claude plugin marketplace add + claude plugin install)"
  confirm "Register marketplace \"$MP_NAME\" from $REPO_ROOT and install plugin \"$PLUGIN\" at user scope? This writes to your Claude Code user configuration." \
    || return 1

  if marketplace_registered; then
    say "marketplace \"$MP_NAME\" already registered — refreshing"
    claude plugin marketplace update "$MP_NAME" >/dev/null 2>&1 \
      || warn "marketplace update failed (continuing — existing registration still works)"
  else
    claude plugin marketplace add "$REPO_ROOT" || die "marketplace add failed"
  fi

  if plugin_installed; then
    say "plugin \"$PLUGIN\" already installed — refreshing"
    claude plugin update "${PLUGIN}@${MP_NAME}" >/dev/null 2>&1 \
      || warn "plugin update failed (continuing — existing install still works)"
  else
    claude plugin install "${PLUGIN}@${MP_NAME}" --scope user || die "plugin install failed"
  fi

  say "MODE CHOSEN: plugin — janus is installed at user scope."
  say "Restart your Claude Code session, then run /janus:init in your project."
}

do_copy_mode() {
  [ "$TARGET" != "$REPO_ROOT" ] || die \
    "copy mode needs a target project: ./bootstrap.sh /path/to/your/project (run from your project, or pass its path)"
  DEST="$TARGET/.claude/skills/$PLUGIN"
  say "install mechanism: project copy → $DEST (loads as ${PLUGIN}@skills-dir, hooks included, in a trusted workspace)"

  case "$DEST" in
    */.claude/skills/$PLUGIN) ;;
    *) die "internal error: refusing to replace unexpected path $DEST" ;;
  esac
  rm -rf "$DEST"
  mkdir -p "$DEST/.claude-plugin"
  cp "$REPO_ROOT/.claude-plugin/plugin.json" "$DEST/.claude-plugin/plugin.json"
  for d in skills hooks cards; do
    cp -R "$REPO_ROOT/$d" "$DEST/$d"
  done
  find "$DEST" -name '*.sh' -exec chmod +x {} +

  say "MODE CHOSEN: project copy — wrote only inside $TARGET/.claude/"
  say "The plugin loads (skills AND hooks) only in a TRUSTED workspace:"
  say "  1. Start a Claude Code session at the project root; accept the trust dialog."
  say "  2. First session only: run /reload-plugins (or restart the session) —"
  say "     plugins are scanned before trust is granted, so the first scan skips them."
  say "  3. Verify: 'claude plugin list' shows ${PLUGIN}@skills-dir as loaded. Then run /janus:init."
  say "Sessions in a never-trusted workspace (e.g. fresh headless 'claude -p') skip"
  say "project plugins SILENTLY — /janus:init will not exist there. For those, load"
  say "the plugin per session with: claude --plugin-dir \"$REPO_ROOT\""
  say "If hooks still cannot run, /janus:init and /janus:status detect it mechanically"
  say "and warn that enforcement is advisory-only."
}

case "$MODE" in
  plugin)
    cli_supports_plugins || die "claude CLI with plugin support not found — use --mode copy"
    do_plugin_mode || die "declined user-config changes — re-run with --mode copy to install into the project instead"
    ;;
  copy)
    do_copy_mode
    ;;
  auto)
    if cli_supports_plugins; then
      if do_plugin_mode; then :; else
        say "falling back to project-copy mode"
        do_copy_mode
      fi
    else
      say "claude CLI with plugin support not found — falling back to project-copy mode"
      do_copy_mode
    fi
    ;;
esac

say "done. Re-running this script is safe (idempotent)."
