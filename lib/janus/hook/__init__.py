"""Hook entry (spec 7.1-7.3): parse, heartbeat, dispatch, render, fail closed.

A handler is a function of (payload, Context) returning a Decision; that is what
makes replay possible (spec 20). The handlers live in janus.hook.handlers;
HANDLERS overrides them per event (tests use it to inject failures).
"""
import json
import os
import sys
import time
import traceback
from dataclasses import dataclass

from janus import paths, store
from janus.hook.decision import Decision, failure, render

EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
          "SubagentStart", "SubagentStop", "Stop", "PreCompact", "SessionEnd")

# Must match hooks/hooks.json (a test checks). Seconds.
# One PreToolUse entry serves every tool at the Bash (commit) timeout; the handler
# deadline is per tool, so other tools still finish within 15 s.
TIMEOUTS = {"PreToolUse": 15, "PreToolUse:Bash": 360, "PostToolUse": 15,
            "UserPromptSubmit": 15, "SubagentStop": 240, "Stop": 30, "SessionStart": 15,
            "SubagentStart": 15, "PreCompact": 15, "SessionEnd": 2}

HANDLERS = {}


def handler(event):
    def register(fn):
        HANDLERS[event] = fn
        return fn
    return register


def deadline_for(event, tool=None):
    """max(timeout - 5 s, timeout x 0.7): a hook that times out lets the action proceed."""
    t = TIMEOUTS.get("%s:%s" % (event, tool), TIMEOUTS.get(event, 15))
    return max(t - 5, t * 0.7)


@dataclass
class Context:
    event: str
    environ: dict
    started: float
    deadline: float  # monotonic

    @property
    def plugin_data(self):
        return paths.plugin_data(self.environ)

    def remaining(self):
        return self.deadline - time.monotonic()


def heartbeat(environ, session_id, event, phase, mode=None):
    """heartbeat/<session>/<event>: 'enter <ts> <pid> [<permission mode>]' then
    'exit <ts> <pid> [<mode>]'. Best effort and not durable: the doctor reads it
    (the mode for its permission-mode check, 18), nothing depends on it."""
    try:
        p = paths.plugin_data(environ).heartbeat(session_id, event)
    except paths.PathRefused:
        return
    mode = mode if isinstance(mode, str) and mode.isalpha() and len(mode) <= 40 else None
    try:
        store.write_text(p, "%s %.3f %d%s\n" % (phase, time.time(), os.getpid(),
                                                " " + mode if mode else ""), durable=False)
    except OSError:
        pass


def log_error(environ, event, text):
    try:
        p = paths.plugin_data(environ).path / "errors.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s %s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), event,
                                    text.replace("\n", "\n    ")))
    except (OSError, paths.PathRefused):
        pass


def run(event, raw, environ):
    """Pure-ish core used by main() and by replay tests. Returns (exit, stdout, stderr)."""
    start = time.monotonic()
    try:
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            raise ValueError("payload is not an object")
    except ValueError as e:
        log_error(environ, event, "unparseable payload: %s" % e)
        return render(event, failure(event, "could not read the hook payload"))
    sid = payload.get("session_id")
    try:
        sid = paths.check_session(sid)
    except paths.PathRefused:
        sid = None
    if sid:
        heartbeat(environ, sid, event, "enter", payload.get("permission_mode"))
    ctx = Context(event, environ, start, start + deadline_for(event, payload.get("tool_name")))
    from janus.hook import handlers
    fn = HANDLERS.get(event) or handlers.DEFAULT.get(event)
    try:
        result = render(event, fn(payload, ctx) if fn else Decision())
    except Exception:
        log_error(environ, event, traceback.format_exc())
        d = failure(event, "internal error in the %s hook" % event)
        if event in ("Stop", "SubagentStop") and payload.get("stop_hook_active"):
            d = Decision()  # already blocked once for this stop: do not loop the session
        result = render(event, d)
    if sid:
        heartbeat(environ, sid, event, "exit", payload.get("permission_mode"))
    return result


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    event = argv[0] if argv else ""
    raw = sys.stdin.read()
    if event in EVENTS:
        code, out, err = run(event, raw, os.environ)
    elif event.startswith("Pre"):  # an unknown gate event: fail closed
        code, out, err = 2, "", "janus: unknown hook event %r. Run `janus doctor`.\n" % event
    else:
        code, out, err = 0, "", ""
    if out:
        sys.stdout.write(out)
    if err:
        sys.stderr.write(err)
    return code
