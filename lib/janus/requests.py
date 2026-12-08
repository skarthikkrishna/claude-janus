"""Request verbs (spec 4.1 (2), D5, 7.6): exact `janus <verb> <args>` command lines
that PreToolUse(Bash) recognises and does. The hook leaves the output in a
stamped file; the CLI, which never writes, prints it only if the stamp names the
same request and is fresh. A hook that did not run leaves nothing fresh to print.
"""
import re
import time

from janus import paths, store

VERBS = ("order", "prepare", "commit", "ship", "clean", "leave", "recover", "restore")
ARG = re.compile(r"^[A-Za-z0-9_.:/=-]+$")
LINE = re.compile(r"^\s*janus((?:\s+[A-Za-z0-9_.:/=-]+)+)\s*$")
FRESH_S = 120
HEADER = "janus-out"

# verb -> fn(payload, ctx, args) -> (Decision, output text). Filled as verbs land
# (order: P1-10, recover: P1-19, prepare: P1-20, commit/ship/clean: P1-21).
HANDLERS = {}


def _builtin():
    from janus import orders, prepare, recover, ship
    return {"order": orders.request, "recover": recover.request, "prepare": prepare.request,
            "commit": ship.commit_request, "ship": ship.ship_request, "clean": ship.clean_request}


def handler_for(verb):
    return HANDLERS.get(verb) or _builtin().get(verb)


def parse(command):
    """'janus prepare fix' -> ('prepare', ['fix']); None if not exactly a request verb."""
    m = LINE.match(command or "")
    if not m:
        return None
    words = m.group(1).split()
    if words[0] not in VERBS:
        return None
    return words[0], words[1:]


def write_out(environ, verb, args, text, *, exit_code=0, now=None):
    now = time.time() if now is None else now
    head = "%s %.3f %d %s\n" % (HEADER, now, exit_code, " ".join([verb] + list(args)))
    store.write_text(paths.request_out(environ, verb, args), head + text)


class NotFresh(Exception):
    pass


def read_out(environ, verb, args, *, now=None):
    """(exit code, text) left by the hook for this exact request, or NotFresh."""
    now = time.time() if now is None else now
    try:
        raw = paths.request_out(environ, verb, args).read_text(encoding="utf-8")
    except OSError:
        raise NotFresh("the hook did not run this request") from None
    head, _, body = raw.partition("\n")
    parts = head.split(" ", 3)
    if len(parts) != 4 or parts[0] != HEADER or parts[3] != " ".join([verb] + list(args)):
        raise NotFresh("the output file does not belong to this request")
    try:
        ts, code = float(parts[1]), int(parts[2])
    except ValueError:
        raise NotFresh("the output file is damaged") from None
    if not (0 <= now - ts <= FRESH_S):
        raise NotFresh("the only output for this request is %d s old" % (now - ts))
    return code, body
