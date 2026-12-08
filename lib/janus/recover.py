"""Orphans and `janus recover` (spec 8.2; P1-19).

An orphan is an order released and not completed whose holder is gone: its agent
is no longer open (no SubagentStart without its SubagentStop) or its session's
heartbeat is older than 15 minutes. `janus recover <feature>` is a request verb
that weakens enforcement, so it only raises a card:

- `Finish the stop pipeline`, offered when the work tree still equals the last
  reconciled tree (or nothing was reconciled): the pipeline resumes from the
  ledger; finished work is kept.
- `Roll back and retry`: a rollback point is taken, the work tree goes back to
  the release baseline, attempt n+1 is authorised.

The card's answer is only recorded in PostToolUse; the work runs on the next
`janus recover`, under the long Bash hook entry. Refused while the holder is live.
"""
import json

from janus import gitx, ledger, machine, paths, session, stop, store
from janus.hook.decision import Decision

FINISH, ROLLBACK, NOT_NOW = "Finish the stop pipeline", "Roll back and retry", "Not now"


def released_event(L, tok):
    return next((e for e in reversed(L.events()) if e["ev"] == "order_released"
                 and e["data"]["token"] == tok), None)


def holder_live(environ, L, tok, plugin_datas):
    """True while the agent holding `tok` is still running."""
    ev = released_event(L, tok)
    if ev is None:
        return False
    sid, agent = ev.get("session"), ev["data"].get("agent_id")
    for pd in plugin_datas:
        if sid and agent in session.open_agents(pd, sid) and session.is_live(pd, sid):
            return True
    return False


def plugin_datas(environ):
    from janus import doctor
    return doctor.plugin_data_dirs(environ)


def orphaned(environ, L, state):
    live = machine.live_orders(state)
    return bool(live) and not holder_live(environ, L, live[0], plugin_datas(environ))


def _finish_offered(home, L, state, tok):
    stops = [e["data"] for e in L.events() if e["ev"] == "reconciled"
             and e["data"].get("token") == tok and e["data"].get("phase") == "stop"]
    if not stops:
        return True
    ctx = stop.repo_context(home, state)
    from janus import fresh
    return fresh.snapshot_tree(home, state["slug"], ctx["repo"], ctx["worktree"]) == stops[-1]["tree"]


def request(payload, ctx, args):
    """requests.HANDLERS['recover']."""
    lease = session.read_lease(ctx.plugin_data, payload.get("session_id"))
    if payload.get("agent_id"):
        return Decision.deny("janus: only the main session runs `janus recover`."), ""
    if not lease or not lease.get("feature") or args != [lease["feature"]]:
        return Decision.deny("janus: usage `janus recover <bound feature>`."), ""
    home = session.home_of(lease, ctx.environ)
    L = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD,
                      session=payload.get("session_id"))
    st = L.view().state
    live = machine.live_orders(st)
    if not live:
        return Decision.deny("janus: no order is waiting to be recovered."), ""
    tok = live[0]
    if holder_live(ctx.environ, L, tok, [ctx.plugin_data] + plugin_datas(ctx.environ)):
        return Decision.deny("janus: recover refused: the agent holding %s is still running. "
                             "Wait for it." % tok), ""
    choice = st.get("recover_choice")
    if choice == FINISH:
        d = stop.run(ctx.environ, home, L, tok, {"stop_hook_active": True,
                                                 "agent_transcript_path": None})
        st = L.view().state
        L.transact(lambda s: ledger.event("recovered", {"token": tok, "how": "finish"})
                   if s.get("recover_choice") else None)
        return Decision(), "janus: finished the stop pipeline for %s; stage %s%s.\n" % (
            tok, st["stage"], (", parked: %s" % st["park"]["reason"]) if st["park"] else "")
    if choice == ROLLBACK:
        ctx_ = stop.repo_context(home, st)
        try:
            base = json.loads(stop.baseline_path(home, tok).read_text())
        except (OSError, ValueError):
            return Decision.deny("janus: no release baseline for %s; cannot roll back." % tok), ""
        from janus import fresh
        point = fresh.snapshot_tree(home, st["slug"], ctx_["repo"], ctx_["worktree"])
        L.transact(lambda s: ledger.event("rollback_point", {"repo": ctx_["repo"], "tree": point,
                                                             "token": tok}))
        gitx.rollback(ctx_["worktree"], ctx_["objdir"], ctx_["index"], base["tree"])
        L.transact(lambda s: machine.orphan_retry(s, tok))
        st = L.view().state
        return Decision(), ("janus: rolled %s back (rollback point %s kept); next attempt "
                            "%s is authorised.\n" % (ctx_["repo"], point[:12], st["authorised"]))
    if choice == NOT_NOW:
        L.transact(lambda s: ledger.event("recovered", {"token": tok, "how": "not now"}))
        return Decision(), "janus: left as it is.\n"
    if machine.pending_gate(st) == "recover":
        return Decision(), "janus: a recover card is pending: call AskUserQuestion.\n"
    labels = [FINISH, ROLLBACK] if _finish_offered(home, L, st, tok) else [ROLLBACK, NOT_NOW]
    text = ("The agent holding order %s stopped before janus finished with it." % tok +
            ("" if FINISH in labels else " Its work tree changed since, so only rolling back "
             "is offered."))
    L.transact(lambda s: machine.issue_card(s, "recover", kind="confirm", labels=labels,
                                            detail={"text": text, "token": tok}))
    return Decision(), "janus: a recover card is pending: call AskUserQuestion.\n"
