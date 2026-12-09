"""Orders, minimal (spec 8.1-8.3, 17.1; P1-10).

`janus order <token>` from a role agent: outside the lock, compile the order and
read the work tree's branch; inside transact(), the machine's release guard plus
the role, lease and never-on-default checks. A refusal appends `order_refused`
(and, for the default branch, parks `default_branch`) and is a deny, so the CLI
is never reached. On release the order is written to local/orders/<token>.txt
and handed to the CLI through the request-verb output.

fresh() runs outside the lock and its stamp is re-checked inside (P1-16). The
layout and budgets are compiler.py's (P2-03).
"""

from janus import checks, compiler, drafts, fresh, gitx, hygiene, inplace, judge, knowledge, \
    ledger, machine, meter, owners, planning, profiles, provision, session, slices, stop, store, tokens, \
    workspace
from janus import tasks as tasks_mod
from janus.hook.decision import Decision

WRITING_ROLES = {"builder"}
STOP = "Stop now."


class OrderRefused(Exception):
    pass


def parse_token(tok):
    try:
        return tokens.parse(tok)
    except tokens.BadToken as e:
        raise OrderRefused(str(e)) from None


def repo_record(home, repo_id):
    r = workspace.repo(home, repo_id)
    if r is not None:
        return r
    raise OrderRefused(f"repo {repo_id} is not registered")


def draft_dir(home, tok):
    return home.draft_dir(tok)


def order_file(home, tok):
    return home.order_file(tok)


def _task_do(task):
    reqs = task.get("requirement_texts") or {}
    req = "; ".join("{}: {}".format(r, reqs.get(r, "")) for r in task.get("requirement_ids", []))
    return "{}{}".format(task["title"], (" Requirements: " + req) if req else "")


def compile_order(home, state, tok, worktree, *, model=None, profile=None):
    """Gather the inputs for compiler.compile_order (8.3). The small path's task
    is the synthesised one: whole repo under the S caps, no pointers."""
    t = parse_token(tok)
    task = tasks_mod.current(home, state)
    prev = None
    if t["attempt"] > 1 and state.get("change_note"):
        by = state.get("change_by", "operator")
        prev = ("the operator asked for changes: {}".format(state["change_note"])) if by == "operator" \
            else state["change_note"]
    approved = {c["id"]: c for c in checks.approved(home, state["repo"])["checks"]} \
        if state.get("repo") else {}
    want = [approved[c] for c in task.get("checks", []) if c in approved and c != "setup"]
    spec = {"role": t["role"], "feature": t["feature"], "scope": t["scope"], "task": t["task"],
            "attempt": t["attempt"], "worktree": worktree, "draft": draft_dir(home, tok),
            "owns": tasks_mod.owned(task), "new": task.get("new") or [],
            "do": _task_do(task) if task.get("title") else state.get("text"), "previous": prev,
            "checks": [dict(id=c["id"], argv=checks.display_argv(c), ratchet=c.get("ratchet")) for c in want],
            "code": [], "rules": [],
            "cpt": compiler.chars_per_token(model or "haiku", profile)}
    if profile is None:  # captured at the first spawn that resolves to the role's model
        prof, _ = profiles.capture_role(home, t["role"])
        spec["cpt"] = compiler.chars_per_token(prof["model"], prof)
    if t["role"] == "builder" and task.get("pointers"):  # 8.3: the task's code, inlined
        try:
            checkout, _ = planning.base_commit(home, state, state["repo"])
            spec["code"] = compiler.inline(slices.stamp_late(task, worktree), repo_dir=checkout,
                                           worktree=worktree)
        except (LookupError, compiler.CompileError) as e:
            raise OrderRefused(f"cannot inline the task's code: {e}") from None
    if t["role"] == "builder" and task.get("uses"):  # 23.3: signatures as the tree has them now
        spec["uses"] = _uses(home, state, task, worktree)
    if t["role"] == "judge":
        spec.update(_judge_spec(home, state, tok, task))
    elif t["role"] == "planner":
        kind = (state["orders"].get(tok) or {}).get("kind") or "spec"
        spec.update(planning.planner_spec(home, state, tok, kind, draft_dir(home, tok),
                                          home.feature(state["slug"]).dir),
                    previous=state.get("retry_note") if t["attempt"] > 1 else None, owns=[], new=[])
    elif t["role"] == "cartographer":
        spec.update(planning.cartographer_spec(home, state, tok, draft_dir(home, tok),
                                               home.feature(state["slug"]).dir))
    elif t["role"] == "reviewer":
        kind = (state["orders"].get(tok) or {}).get("kind") or "challenge"
        spec.update(planning.reviewer_spec(home, state, tok, draft_dir(home, tok),
                                           home.feature(state["slug"]).dir, kind=kind))
    if t["role"] != "builder" and t["attempt"] > 1 and state.get("retry_note"):
        spec["previous"] = state["retry_note"]  # 4.12: the retry carries its evidence
    if t["role"] == "builder" and state.get("repo"):  # 13.4: cards, stale lines withheld
        try:
            checkout, commit = planning.base_commit(home, state, state["repo"])
            spec["rules"] = knowledge.rules_for_order(home, state["repo"], checkout, commit)
        except (LookupError, gitx.GitError):
            spec["rules"] = []
    if t["role"] in ("planner", "reviewer", "cartographer") and state.get("stage") in machine.F_STAGES:
        spec["worktree"] = "none yet; read code at the base with janus show / janus grep"
    try:
        return compiler.compile_order(spec)
    except compiler.CompileError as e:
        raise OrderRefused(str(e)) from None


def _uses(home, state, task, worktree):
    """The `USE` lines of a builder's order: each used owner's surface, read from the
    work tree, so what an earlier task of the feature wrote is there."""
    rows = {r["concept"]: r for r in tasks_mod.owner_rows(home, state, state.get("repo"))}
    return [line for u in task["uses"] if u in rows
            for line in owners.surface_lines(rows[u], lambda p: compiler.work_text(worktree, p),
                                             lambda d: compiler.work_files(worktree, d))]


def _judge_spec(home, state, tok, task):
    ctx = stop.repo_context(home, state)
    ev = state.get("evaluated") or {}
    if not ev.get("tree"):
        raise OrderRefused("nothing has been evaluated for the judge to read")
    # a feature task's judge reads that task's own change: the cumulative slice diff
    # outgrew the inlined-code budget by task 9 (live P5-09)
    tb = state.get("task_base_tree") or {}
    base_tree = (tb.get("tree") if isinstance(tb, dict) and tb.get("repo") == ctx["repo"] else None) or \
        ev.get("base_tree") or stop.task_base_tree(state, ctx)
    diff = gitx.diff_text(ctx["worktree"], ctx["objdir"], ctx["index"], base_tree, ev["tree"])
    rows = {r["concept"]: r for r in tasks_mod.owner_rows(home, state, ctx["repo"])} \
        if task.get("owner") else {}
    do, block = judge.pack(state, task, diff, map_rows=[
        owners.row_text(rows[c]) for c in [task.get("owner")] + list(task.get("uses") or [])
        if c in rows])
    dups = (ev.get("hygiene") or {}).get("duplicates") or []
    if dups:  # the builder was sent back once and left them
        do += (" Janus's built-in scan found code this task added that is already in the repository: {}. "
               "If the copy should have reused the original, reject with {{\"duplicate\": "
               "\"<file>\", \"line\": <its first line>}}.".format("; ".join(
                   hygiene.duplicate_text(d) for d in dups[:4])))
    return {"do": do, "code": [block], "checks": [], "previous": None,
            "done_when": "your verdict is in status.json; reject only with a failing approved "
                         "check command, a requirement id and a file:line inside the diff, a used "
                         "owner and a file:line inside the diff, or a duplicate janus's scan named",
            "finish": compiler.finish(draft_dir(home, tok), drafts.JUDGE_SHAPE)}


def release_parks(home, state, worktree):
    """8.2, 9.3, 11: (reason, detail) when the release must park instead: the repo is
    missing, the work tree is gone, or an approved artifact changed on disk."""
    if workspace.repo_status(home).get(state["repo"]) != "ok":
        return "repo_missing", {"text": "repo {} is missing from its recorded path".format(state["repo"])}
    # before the plan card a feature has no work tree: its planner and reviewer read
    # code at the base through `janus show` / `janus grep` (P3-02)
    if state.get("stage") not in machine.F_STAGES and not gitx.is_work_tree(worktree):
        return "worktree_missing", {"text": f"work tree {worktree} does not exist"}
    g = meter.gate(home)
    if g == "budget_100" or (g == "budget_80" and state.get("budget_ack") != meter.month_of()):
        return g, {"text": f"this month's spend is {meter.month_total(home):.2f} USD of "
                           f"{meter.budget(home):.2f}", "month": meter.month_of()}
    if provision.in_place(state) and state.get("foreign"):
        ex = set(inplace.excluded(home, state))
        still = [p for p in state["foreign"] if p not in ex and
                 gitx.run(["status", "--porcelain", "--", p], worktree).strip()]
        if still:
            return "in_place_foreign", {"text": "changed in your checkout, not by the builder: {}".format(
                    ", ".join(still[:10])), "paths": still}
    fdir = home.feature(state["slug"]).dir
    for name, a in sorted((state.get("approved") or {}).items()):
        if store.file_sha(fdir / a["path"]) != a["hash"]:
            return "artifact_edited", {"text": "{} changed on disk after it was approved".format(a["path"]),
                                       "gate": a.get("gate"), "name": name}
    return None


def branch_problem(worktree, default):
    """17.1: None if writing is allowed, else the reason."""
    branch = gitx.head_branch(worktree)
    if branch is None:
        return "the work tree's HEAD is detached"
    if branch == default:
        return f"the work tree is on the default branch {default}"
    return None


def request(payload, ctx, args):
    """requests.HANDLERS['order']."""
    sid = payload.get("session_id")
    if not payload.get("agent_id"):
        return Decision.deny("janus: only a janus role agent runs `janus order`. " + STOP), ""
    if len(args) != 1:
        return Decision.deny("janus: usage `janus order <token>`. " + STOP), ""
    tok = args[0]
    lease = session.read_lease(ctx.plugin_data, sid)
    if not lease or not lease.get("feature"):
        return Decision.deny("janus: this session is not bound to a feature. " + STOP), ""
    home = session.home_of(lease, ctx.environ)
    L = machine.feature_ledger(home, lease["feature"], session=sid,
                      actor=payload["agent_id"])
    try:
        t = parse_token(tok)
    except OrderRefused as e:
        return _refuse(L, tok, str(e)), ""

    # outside the lock: slow work, re-validated inside
    st = L.view().state
    problem, text = None, None
    stop_park, tree_now = None, None
    try:
        repo = repo_record(home, st["repo"])
        wt = provision.workdir(home, st)
        stop_park = release_parks(home, st, wt)
        if stop_park is None and t["role"] in WRITING_ROLES:
            problem = branch_problem(wt, repo["default_branch"])
            if provision.in_place(st):
                head = gitx.rev(wt, "HEAD")
                if not problem and (gitx.head_branch(wt) != st.get("in_place_branch") or
                                    head != (st["bases"].get(st["repo"]) or {}).get("commit")):
                    stop_park = ("in_place_moved", {"text": "your checkout is on {} at {}, not {} "
                                 "at the recorded head".format(gitx.head_branch(wt), (head or "?")[:12],
                                                          st.get("in_place_branch"))})
                tree_now = inplace.snapshot(home, st, stop.repo_context(home, st)) \
                    if not stop_park else None
            else:
                tree_now = fresh.snapshot_tree(home, st["slug"], st["repo"], wt)
        text = compile_order(home, st, tok, wt) if stop_park is None else ""
    except (OrderRefused, gitx.GitError) as e:
        return _refuse(L, tok, str(e)), ""
    if stop_park:
        reason, detail = stop_park

        def parked(state):
            evs = [ledger.event("order_refused", {"token": tok, "reason": reason})]
            if state["park"] is None and state["stage"] not in machine.TERMINAL:
                evs += machine.park(state, reason, detail)
            return evs
        L.transact(parked)
        return Decision.deny("janus: order {} refused: {}. {}".format(tok, detail["text"], STOP)), ""
    v = fresh.fresh(home, st)  # outside the lock; re-checked inside (13.3)
    if not v.ok:
        why = f"UNVERIFIED: {v.reason}"

        def unverified(state):
            evs = [ledger.event("fresh_verdict", {"verdict": v.verdict, "reason": v.reason}),
                   ledger.event("order_refused", {"token": tok, "reason": why})]
            if state["park"] is None and state["stage"] not in machine.TERMINAL:
                evs += machine.park(state, "fresh_unverified", {"text": v.reason})
            return evs
        L.transact(unverified)
        return Decision.deny(f"janus: order {tok} refused: {why}. {STOP}"), ""

    want_type = tokens.agent_type(t["role"])
    outcome = {}

    def guard(state):
        if lease.get("state") != "active":
            outcome["why"] = "this session's lease is not active"
        elif payload.get("agent_type") != want_type:
            outcome["why"] = "agent type {} may not take a {} order".format(
                payload.get("agent_type"), t["role"])
        elif problem:
            outcome["why"], outcome["park"] = problem, True
        elif (moved := fresh.recheck(home, state, v.stamp)):
            outcome["why"] = moved
        elif tree_now and state.get("last_tree") and tree_now != state["last_tree"] and \
                tok == state["authorised"] and not machine.live_orders(state) and \
                state["orders"].get(tok, {}).get("status") == "authorised" and \
                state["stage"] == "build" and state["park"] is None:
            outcome["why"] = ("the work tree changed since janus last looked at it; the operator "
                              "decides on the hand-edit card")
            return [ledger.event("order_refused", {"token": tok, "reason": "hand_edit"})] + \
                machine.hand_edit(state, tree=tree_now)
        else:
            try:
                evs = machine.release_order(state, tok, payload["agent_id"])
                evs[0]["data"]["fresh"] = v.stamp
                return evs
            except machine.Refused as e:
                outcome["why"] = str(e)
        evs = [ledger.event("order_refused", {"token": tok, "reason": outcome["why"]})]
        if outcome.get("park") and state["park"] is None:
            evs += machine.park(state, "default_branch")
        return evs

    appended = L.transact(guard)
    if outcome.get("why"):
        return Decision.deny("janus: order {} refused: {}. {}".format(tok, outcome["why"], STOP)), ""
    assert appended and appended[0]["ev"] == "order_released"
    # side files after the event that announces them (5.3)
    draft_dir(home, tok).mkdir(parents=True, exist_ok=True)
    store.write_text(order_file(home, tok), text)
    if t["role"] in WRITING_ROLES:
        base = stop.record_baseline(home, L.view().state, tok)
        if provision.in_place(st):  # 11: a rollback point at every in-place release
            L.transact(lambda s: ledger.event("rollback_point", {
                "repo": st["repo"], "tree": base["tree"], "why": "release", "token": tok}))
    return Decision(), text


def _refuse(L, tok, why):
    # the second refusal of one order parks (live P6-07: a workflow re-ran a refused
    # build order every time it was asked to, and the main session looped on it)
    again = any(e["ev"] == "order_refused" and e["data"].get("token") == tok for e in L.events())

    def refused(st):
        if st["feature"] is None:
            return None
        evs = [ledger.event("order_refused", {"token": tok, "reason": why})]
        if again and st["park"] is None and st["stage"] not in machine.TERMINAL:
            evs += machine.park(st, "needs_context", {"text": f"janus refused order {tok} twice: {why}"})
        return evs
    try:
        L.transact(refused)
    except Exception:  # noqa: BLE001 - fail-safe: recording a refusal must not hide the refusal itself
        pass
    return Decision.deny(f"janus: order {tok} refused: {why}. {STOP}")
