"""The janus CLI (spec 7.3, 7.5, 16.1, D5). It never writes.

Read-only verbs: status, next <feature>, card <feature>, doctor.
Request verbs (order, prepare, commit, ...) are done by PreToolUse(Bash); the CLI
prints the output the hook left, and only if it is fresh and for this request.

Exit codes: 0 ok, 1 error, 2 usage, 3 hooks not running (every verb but doctor).
"""
import argparse
import json
import os
import sys
import time

from janus import __version__

HOOK_SILENCE_S = 3600
EXIT_HOOKS = 3


def build_parser():
    parser = argparse.ArgumentParser(prog="janus", description="Janus v2 harness CLI.")
    parser.add_argument("--version", action="version", version="janus " + __version__)
    sub = parser.add_subparsers(dest="verb")
    d = sub.add_parser("doctor", help="check the installation and the state home")
    d.add_argument("--rebaseline", action="store_true",
                   help="record each registered main checkout as the footprint baseline")
    st = sub.add_parser("status", help="open features, their stage and next action")
    st.add_argument("--pushback", metavar="FEATURE",
                    help="the feature's pushback numbers (asked, demoted, dropped, ...)")
    for name, text in (("next", "the single legal next action"), ("card", "the pending card")):
        p = sub.add_parser(name, help=text)
        p.add_argument("feature")
    from janus import requests
    for verb in requests.VERBS:
        p = sub.add_parser(verb, help="request verb (done by the hook)")
        p.add_argument("args", nargs="*")
    return parser


def hooks_running(environ, now=None):
    """(ok, message). 7.3: some bound session has a heartbeat in the last hour."""
    from janus import doctor
    now = time.time() if now is None else now
    bound = doctor.bound_sessions(environ)
    if not bound:
        return False, "no session is bound: type /janus in a session, or run `janus doctor`"
    ages = [age for s, _, _, age in doctor.heartbeats(environ, now) if s in bound]
    if not ages or min(ages) > HOOK_SILENCE_S:
        return False, "hooks are not running: run `janus doctor`"
    return True, ""


def _home(environ):
    from janus import paths, session
    return paths.state_home(session.workspace_name(environ), environ)


def _state(home, slug):
    from janus import ledger, machine, paths
    try:
        fp = home.feature(slug)
    except paths.PathRefused as e:
        raise SystemExit("janus: %s" % e)
    if not fp.ledger.exists():
        raise LookupError(slug)
    return ledger.Ledger(fp, fold=machine.FOLD).view().state


def cmd_status(environ, out):
    from janus import machine, render, session
    home = _home(environ)
    features = session.open_features(home)
    pending = None
    if not features:  # a register or intake card waits in the workspace ledger (found live)
        from janus import ledger
        wl = home.workspace_ledger()
        if wl.ledger.exists():
            act = machine.next_action(ledger.Ledger(wl, fold=machine.FOLD).view().state)
            pending = act.text if act.who == "main" or "card" in act.text else None
    out.write(render.status_text(features, home.path.name,
                                 lambda st: machine.next_action(st).text, pending=pending))
    return 0


def cmd_pushback(environ, out, slug):
    """4.6: without these numbers nobody can tell a strict reviewer from a noisy one."""
    from janus import pushback
    home = _home(environ)
    try:
        st = _state(home, slug)
    except LookupError:
        out.write("janus: no feature %s\n" % slug)
        return 1
    m = pushback.metrics(home.feature(slug).dir, st)
    out.write("pushback for %s: %s\n" % (slug, ", ".join("%s %d" % kv for kv in m.items())))
    return 0


def cmd_next(environ, out, slug):
    from janus import machine
    try:
        st = _state(_home(environ), slug)
    except LookupError:
        out.write("janus: no feature %s\n" % slug)
        return 1
    from janus import ledger, recover
    L = ledger.Ledger(_home(environ).feature(slug), fold=machine.FOLD)
    a = machine.next_action(st, orphaned=recover.orphaned(environ, L, st))
    out.write("%s: %s\n" % ({"main": "do", "agent": "wait", "operator": "wait for the operator",
                            "none": "done"}[a.who], a.text))
    return 0


def cmd_card(environ, out, slug):
    from janus import machine
    try:
        st = _state(_home(environ), slug)
    except LookupError:
        out.write("janus: no feature %s\n" % slug)
        return 1
    gate = machine.pending_gate(st)
    if gate is None and st["stage"] == "done":  # the eval card, again (17.4)
        from janus import ship
        card = ship.eval_text(_home(environ), st)
        if card:
            out.write(card + "\n")
            return 0
    if gate is None:
        out.write("janus: no card is pending for %s\n" % slug)
        return 1
    c = st["cards"][gate]
    out.write(json.dumps({"gate": gate, "epoch": c["epoch"], "kind": c["kind"],
                          "labels": c["labels"]}, sort_keys=True) + "\n")
    return 0


def cmd_request(environ, out, err, verb, args):
    from janus import requests
    try:
        code, text = requests.read_out(environ, verb, args)
    except requests.NotFresh as e:
        err.write("janus: no result for `janus %s`: %s. Run `janus doctor`.\n"
                  % (" ".join([verb] + args), e))
        return EXIT_HOOKS
    out.write(text)
    return code


def main(argv=None, environ=None, out=None, err=None):
    environ = os.environ if environ is None else environ
    out, err = out or sys.stdout, err or sys.stderr
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.verb is None:
        parser.print_help(out)
        return 0
    if args.verb == "doctor":
        from janus import doctor
        return doctor.run(environ, out=out, rebaseline=args.rebaseline)
    ok, why = hooks_running(environ)
    if not ok:
        err.write("janus: %s\n" % why)
        return EXIT_HOOKS
    if args.verb == "status" and args.pushback:
        return cmd_pushback(environ, out, args.pushback)
    if args.verb == "status":
        return cmd_status(environ, out)
    if args.verb == "next":
        return cmd_next(environ, out, args.feature)
    if args.verb == "card":
        return cmd_card(environ, out, args.feature)
    return cmd_request(environ, out, err, args.verb, args.args)
