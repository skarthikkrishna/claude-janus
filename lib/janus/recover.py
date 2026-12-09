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
import shlex
import shutil

from janus import doctor, fresh, gitx, inplace, intake, ledger, machine, parks, provision, \
    requests, session, stop
from janus.hook.decision import Decision

FINISH, ROLLBACK, NOT_NOW = "Finish the stop pipeline", "Roll back and retry", "Not now"
MORE_TIME = ("janus: the checks need more time than one call allows; run `janus recover` "
             "again to resume them.\n")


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


def orphaned(environ, L, state):
    live = machine.live_orders(state)
    return bool(live) and not holder_live(environ, L, live[0], doctor.plugin_data_dirs(environ))


def _finish_offered(home, L, state, tok):
    stops = [e["data"] for e in L.events() if e["ev"] == "reconciled"
             and e["data"].get("token") == tok and e["data"].get("phase") == "stop"]
    if not stops:
        return True
    ctx = stop.repo_context(home, state)
    return fresh.snapshot_tree(home, state["slug"], ctx["repo"], ctx["worktree"]) == stops[-1]["tree"]


def request(payload, ctx, args):
    """requests.HANDLERS['recover']."""
    lease, home, L = requests.open_main(payload, ctx, args, "recover", "<bound feature>", 1)
    st = L.view().state
    live = machine.live_orders(st)
    pending = st["authorised"] and st["orders"][st["authorised"]]["status"] == "authorised"
    if not live and st["stage"] == "build" and st["park"] is None and \
            (not st["authorised"] or (pending and st.get("park_choice") in parks.RECOVER_ACTS)) and \
            st.get("park_choice") in parks.REEVALUATE + parks.RECOVER_ACTS:
        done = park_option(ctx.environ, home, L, st, ctx.remaining)
        said = ""
        if isinstance(done, tuple):  # an option with something to tell the operator
            done, said = done
        return done, said + requests.outcome(L, "janus: done")
    if not live:
        return Decision.deny("janus: no order is waiting to be recovered."), ""
    tok = live[0]
    if holder_live(ctx.environ, L, tok, [ctx.plugin_data] + doctor.plugin_data_dirs(ctx.environ)):
        return Decision.deny(f"janus: recover refused: the agent holding {tok} is still running. "
                             "Wait for it."), ""
    choice = st.get("recover_choice")
    if choice == FINISH:
        stop.run(ctx.environ, home, L, tok, {"stop_hook_active": True,
                                             "agent_transcript_path": None}, remaining=ctx.remaining)
        st = L.view().state
        if st["orders"][tok]["status"] == "released":  # the checks ran out of time
            return Decision(), MORE_TIME
        L.transact(lambda s: ledger.event("recovered", {"token": tok, "how": "finish"})
                   if s.get("recover_choice") else None)
        return Decision(), requests.outcome(L, f"janus: finished the stop pipeline for {tok}")
    if choice == ROLLBACK:
        ctx_ = stop.repo_context(home, st)
        try:
            base = json.loads(stop.baseline_path(home, tok).read_text())
        except (OSError, ValueError):
            return Decision.deny(f"janus: no release baseline for {tok}; cannot roll back."), ""
        point = stop.rollback_point(home, L, st, ctx_, "orphan", token=tok)
        gitx.rollback(ctx_["worktree"], ctx_["objdir"], ctx_["index"], base["tree"])
        L.transact(lambda s: machine.orphan_retry(s, tok))
        st = L.view().state
        return Decision(), ("janus: rolled {} back (rollback point {} kept); next attempt "
                            "{} is authorised.\n".format(ctx_["repo"], point[:12], st["authorised"]))
    if choice == NOT_NOW:
        L.transact(lambda s: ledger.event("recovered", {"token": tok, "how": "not now"}))
        return Decision(), "janus: left as it is.\n"
    if machine.pending_gate(st) == "recover":
        return Decision(), "janus: a recover card is pending: call AskUserQuestion.\n"
    labels = [FINISH, ROLLBACK] if _finish_offered(home, L, st, tok) else [ROLLBACK, NOT_NOW]
    text = (f"The agent holding order {tok} stopped before janus finished with it." +
            ("" if FINISH in labels else " Its work tree changed since, so only rolling back "
             "is offered."))
    L.transact(lambda s: machine.issue_card(s, "recover", kind="confirm", labels=labels,
                                            detail={"text": text, "token": tok}))
    return Decision(), "janus: a recover card is pending: call AskUserQuestion.\n"


# --- park options that act on the work tree (6.3; P2-06) -----------------------------

def _last_builder(state):
    toks = [t for t in state["orders"] if t.rsplit(".", 1)[-1].startswith("b")]
    return sorted(toks, key=lambda t: int(t.rsplit(".", 1)[-1][1:]))[-1] if toks else None


def _accepted_paths(L, tok):
    """Paths the last stop named (outside ownership or a locked test edited): those of
    the park's own card when it names any (definitions outside the owner, 23.4), else
    those of the last reconciliation verdict."""
    named = ((L.view().state["cards"].get("park") or {}).get("detail") or {}).get("paths")
    if named:
        return list(named)
    for e in reversed(L.events()):
        if e["ev"] == "reconciled" and e["data"].get("verdicts"):
            for v in e["data"]["verdicts"]:
                if v.get("kind") in ("outside_ownership", "test_edited"):
                    return list(v.get("paths") or [])
    return []


def park_option(environ, home, L, st, remaining=None):
    """Do the work the chosen park option names; the work tree changes only here."""
    choice, tok = st["park_choice"], _last_builder(st)
    ctx = stop.repo_context(home, st)
    if choice in ("Roll back the task", "Roll back to the base"):
        stop.rollback_point(home, L, st, ctx, choice)
        if choice == "Roll back to the base":
            target = gitx.rev(ctx["worktree"], st["bases"][ctx["repo"]]["commit"] + "^{tree}")
            gitx.run(["reset", "--quiet", "--soft", st["bases"][ctx["repo"]]["commit"]],
                     ctx["worktree"])
        else:
            base = json.loads(stop.baseline_path(home, tok).read_text())
            target = base["tree"]
        gitx.rollback(ctx["worktree"], ctx["objdir"], ctx["index"], target)
        L.transact(lambda s: ledger.event("reconciled", {"phase": "rollback", "tree": target}))
        stop.record_baseline(home, L.view().state, tok)
        L.transact(lambda s: machine.retry_builder(
            s, note=f"the work tree was rolled back ({choice.lower()}); start again"))
    elif choice == "Unlock the named tests for this task":
        named = _accepted_paths(L, tok) or list(((st.get("test_lock") or {}).get(ctx["repo"]) or {}))
        L.transact(lambda s: machine.retry_builder(
            s, note="these tests are unlocked for this task: {}".format(", ".join(named)), unlock=named))
    elif choice == "Re-create at the last snapshot":
        provision_wt(home, st, ctx)
        if st.get("last_tree"):
            gitx.rollback(ctx["worktree"], ctx["objdir"], ctx["index"], st["last_tree"])
        if st["authorised"]:  # parked at release: the authorised order goes ahead
            L.transact(lambda s: machine.recovered(s, choice))
        else:
            stop.record_baseline(home, L.view().state, tok)
            L.transact(lambda s: machine.retry_builder(s, note="the work tree was re-created"))
    elif choice == parks.MOVE:
        return _move(environ, home, L, st, ctx, tok)
    elif choice == "Restore the approved version":
        name = (st["cards"]["park"].get("detail") or {}).get("name")
        a = (st.get("approved") or {}).get(name)
        src = approved_copy(home, st["slug"], name)
        if not a or not src.exists():
            return Decision.deny("janus: no approved copy of %s is kept; choose `Re-open the "
                                 "gate with my edit` or Abandon." % (name or "the artifact"))
        if a:
            shutil.copyfile(src, home.feature(st["slug"]).dir / a["path"])
            L.transact(lambda s: ledger.event("artifact_restored", {"name": name, "path": a["path"]}))
        L.transact(lambda s: machine.recovered(s, choice))
    elif choice in ("They are mine: leave them out", "Roll back those paths"):
        named = list((st["cards"]["park"].get("detail") or {}).get("paths") or st.get("foreign") or [])
        if choice == "They are mine: leave them out":
            inplace.exclude(home, st, named)
        else:
            stop.rollback_point(home, L, st, ctx, choice)
            base = json.loads(stop.baseline_path(home, tok).read_text())
            gitx.restore_paths(ctx["worktree"], ctx["objdir"], ctx["index"], base["tree"], named)
        L.transact(lambda s: ledger.event("reconciled", {"phase": "foreign", "foreign": []}))
        if st["authorised"]:
            L.transact(lambda s: machine.recovered(s, choice))
        else:
            L.transact(lambda s: machine.retry_builder(s, note="foreign paths settled"))
    else:
        accept = _accepted_paths(L, tok) if choice == "Accept the paths into this task" else ()
        if accept:
            L.transact(lambda s: ledger.event("scope_changed", {"override": True,
                                                                "accepted": accept}))
        head = gitx.rev(ctx["worktree"], "HEAD") if choice == "Adopt the new HEAD" else None
        if stop.evaluate(environ, home, L, tok, accept=accept, adopt=choice in ("Adopt it", "Acknowledge"),
                         new_base=head, remaining=remaining) is None:
            return Decision(), MORE_TIME
    return Decision()


def _move(environ, home, L, st, ctx, tok):
    """17.1: the in-place work goes on in a work tree from the last snapshot; janus
    leaves the checkout alone and prints the commands that clear the edits it carried."""
    tree = st.get("last_tree") or fresh.snapshot_tree(home, st["slug"], ctx["repo"], ctx["worktree"])
    try:
        wt, branch, problem = provision.move_to_worktree(environ, home, L, st, tree)
    except (provision.ProvisionError, gitx.GitError) as e:
        return Decision.deny(f"janus: could not move the work to a worktree: {e}")
    repo, base = ctx["repo"], st["bases"][ctx["repo"]]["commit"]
    mine = inplace.owned(home, st)
    L.transact(lambda s: [ledger.event("mode_set", {"repo": repo, "mode": "worktree",
                                                    "in_place_branch": None}),
                          ledger.event("base_taken", {"repo": repo, "mode": "worktree",
                                                      "commit": base, "moved": True}),
                          ledger.event("reconciled", {"phase": "moved", "tree": tree})])
    intake.record_repo(home, st["slug"], repo, mode="worktree", worktree=str(wt), branch=branch,
                       base_commit=base, excluded=[])
    after = L.view().state
    if after["authorised"]:  # parked at release: the authorised order goes ahead there
        L.transact(lambda s: machine.recovered(s, parks.MOVE))
    else:
        stop.record_baseline(home, after, tok)
        L.transact(lambda s: machine.retry_builder(s, note="the work moved to a work tree"))
    clear = ("janus left your checkout as it is. To clear the edits it carried onto the "
             "default branch:\n  git -C {} restore --staged --worktree -- {}\n"
             "  (files the builder created stay untracked: `git -C {} clean -n -- {}` lists them)".format(
                     shlex.quote(str(ctx["checkout"])), " ".join(shlex.quote(p) for p in mine) or ".",
                shlex.quote(str(ctx["checkout"])), " ".join(shlex.quote(p) for p in mine) or "."))
    return Decision(), "janus: the work moved to {} on {}.{}\n{}\n".format(
        wt, branch, (f" Setup failed there: {problem[:300]}") if problem else "", clear)


def approved_copy(home, slug, name):
    """local/approved/<feature>/<name>: the copy kept when a gate approves an artifact (9.3)."""
    return home.approved_copy(slug, name)


def keep_approved(home, slug, name, src):
    dst = approved_copy(home, slug, name)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return dst


def provision_wt(home, st, ctx):
    gitx.worktree_readd(ctx["checkout"], ctx["worktree"], ctx["branch"])


# --- `janus restore <feature> <point>` (11; P2-12) -----------------------------------

RESTORE_GATE, RESTORE_LABELS = "restore", ("Restore", "Not now")


def restore_request(payload, ctx, args):
    """Raises a confirm card naming the paths that differ between rollback point
    `<point>` (a tree id or its prefix) and the work tree now; once `Restore` is
    answered, the next `janus restore` puts those paths back as they were."""
    lease, home, L = requests.open_main(payload, ctx, args, "restore", "<bound feature> <rollback point>", 2)
    st = L.view().state
    if machine.live_orders(st):
        return Decision.deny("janus: an order is live; wait for the agent."), ""
    points = [e["data"] for e in L.events() if e["ev"] == "rollback_point"
              and (e["data"].get("tree") or "").startswith(args[1]) and len(args[1]) >= 7]
    if not points:
        return Decision.deny(f"janus: no rollback point {args[1]} in this feature."), ""
    tree = points[-1]["tree"]
    ctx_ = stop.repo_context(home, st)
    c = st["cards"].get(RESTORE_GATE) or {}
    d = c.get("detail") or {}
    done = any(e["ev"] == "artifact_restored" and e["data"].get("tree") == tree and
               e["seq"] > c.get("seq", 0) for e in L.events())
    if c.get("status") == "passed" and c.get("option") == RESTORE_LABELS[0] and d.get("tree") == tree \
            and not done:
        now = stop.rollback_point(home, L, st, ctx_, "restore")
        still = set(p for _, p in gitx.diff_names(ctx_["worktree"], ctx_["objdir"],
                                                  ctx_["index"], tree, now))
        todo = [p for p in d["paths"] if p in still]  # only paths the card named, still differing
        gitx.restore_paths(ctx_["worktree"], ctx_["objdir"], ctx_["index"], tree, todo)
        d = dict(d, paths=todo)
        L.transact(lambda s: ledger.event("artifact_restored", {"tree": tree, "paths": d["paths"]}))
        return Decision(), ("janus: restored {} from {} (rollback point {} kept)\n".format(
                ", ".join(d["paths"]), tree[:12], now[:12]))
    now = fresh.snapshot_tree(home, st["slug"], ctx_["repo"], ctx_["worktree"])
    changed = [p for _, p in gitx.diff_names(ctx_["worktree"], ctx_["objdir"], ctx_["index"],
                                             tree, now)]
    if not changed:
        return Decision(), f"janus: the work tree already matches {tree[:12]}.\n"
    if len(changed) > 20:
        return Decision.deny(f"janus: {len(changed)} paths differ from {(tree[:12])}; that is too "
                             f"many to name on one card. Restore them by hand from the rollback "
                             f"point."), ""
    text = ("Put these paths back as they were at rollback point {} (edits made since are lost, "
            "a rollback point is taken first)? {}".format(tree[:12], ", ".join(changed)))
    L.transact(lambda s: machine.issue_card(s, RESTORE_GATE, kind="confirm", labels=RESTORE_LABELS,
                                            detail={"text": text, "tree": tree, "paths": changed}))
    return Decision(), "janus: a restore card is pending: call AskUserQuestion.\n"
