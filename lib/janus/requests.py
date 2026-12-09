"""Request verbs (spec 4.1 (2), D5, 7.6): exact `janus <verb> <args>` command lines
that PreToolUse(Bash) recognises and does. The hook leaves the output in a
stamped file; the CLI, which never writes, prints it only if the stamp names the
same request and is fresh. A hook that did not run leaves nothing fresh to print.
"""
import re
import time

from janus import machine, orders, paths, planning, prepare, recover, render, session, ship, \
    store
from janus.hook.decision import Decision

VERBS = ("order", "prepare", "commit", "ship", "clean", "recover", "restore", "grep", "show")
# One `janus` command line and nothing else: literal spaces only (no tab, CR or
# newline, which a shell treats as a separator), words from a charset with no shell
# metacharacter, anchored at both ends (fullmatch, not `$`, which matches before a
# trailing newline).
LINE = re.compile(r" *janus((?: +[A-Za-z0-9_.:/=-]+)*) *")


def words(command):
    """['prepare', 'fix'] for 'janus prepare fix'; [] for a bare 'janus'; None if the
    command is anything but exactly one janus command line."""
    m = LINE.fullmatch(command) if isinstance(command, str) else None
    return m.group(1).split() if m else None
FRESH_S = 120
HEADER = "janus-out"

# verb -> fn(payload, ctx, args) -> (Decision, output text). Filled as verbs land
# (order: P1-10, recover: P1-19, prepare: P1-20, commit/ship/clean: P1-21).
HANDLERS = {}


def _builtin():
    return {"order": orders.request, "recover": recover.request, "prepare": prepare.request,
            "commit": ship.commit_request, "ship": ship.ship_request, "clean": ship.clean_request,
            "restore": recover.restore_request, "grep": planning.grep_request,
            "show": planning.show_request}


def handler_for(verb):
    return HANDLERS.get(verb) or _builtin().get(verb)


class Refusal(Exception):
    """A request verb refuses: the hook denies the call with `decision`."""

    def __init__(self, decision):
        super().__init__(decision.reason)
        self.decision = decision


def run(fn, payload, ctx, args):
    """Call a request verb's handler; a Refusal becomes its deny."""
    try:
        return fn(payload, ctx, args)
    except Refusal as e:
        return e.decision, ""


def open_main(payload, ctx, args, verb, usage, nargs):
    """What every main-session request verb checks first: the caller is the main
    session, it is bound to a feature, and the feature is the verb's first argument.
    Returns (lease, state home, ledger); raises Refusal otherwise."""
    if payload.get("agent_id"):
        raise Refusal(Decision.deny("janus: only the main session runs `janus %s`." % verb))
    sid = payload.get("session_id")
    lease = session.read_lease(ctx.plugin_data, sid)
    if not lease or not lease.get("feature") or len(args) != nargs or args[0] != lease["feature"]:
        raise Refusal(Decision.deny("janus: usage `janus %s %s`." % (verb, usage)))
    home = session.home_of(lease, ctx.environ)
    return lease, home, machine.feature_ledger(home, lease["feature"], session=sid)


def outcome(L, head, lines=()):
    """What a request verb prints when it is done: its head line, any detail lines, then
    where the feature stands and the one next action."""
    st = L.view().state
    body = "".join("  %s\n" % l for l in lines)
    return "%s\n%sstage %s\nnext: %s\n" % (head, body, render.where(st),
                                           machine.next_action(st).text)


def refused_here(st, what):
    """The deny text for a request verb that has nothing to do at this stage."""
    return Decision.deny("janus: nothing to %s (stage %s). Next: %s." % (
        what, render.where(st), machine.next_action(st).text))


def parse(command):
    """'janus prepare fix' -> ('prepare', ['fix']); None if not exactly a request verb."""
    w = words(command)
    if not w or w[0] not in VERBS:
        return None
    return w[0], w[1:]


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
