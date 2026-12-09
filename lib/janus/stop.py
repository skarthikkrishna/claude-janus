"""The stop pipelines (spec 8.4): `run` for a builder, `role_run` for a planner,
reviewer, judge or cartographer, and `evaluate`, which re-runs the builder's
steps 3-6 on the work tree after a park option that keeps the work.

The builder's pipeline, at SubagentStop for an agent holding a released order.
Each step appends its event before the next begins, and every step first looks
in the ledger for its own event for this order, so a run killed half way is
finished by the next call (`janus recover`) without re-running the builder or a
passed check:

1. spend      usage_recorded: tokens by message id, priced into the month file (meter.py)
2. status     status.json; missing or invalid blocks once
3. reconcile  against the release baseline (11); ownership and test-lock
              violations block once; the rest park at once. Then ownership
              conformance (23.4): a definition the task added outside its owner's
              files blocks once, then parks outside_ownership
4. checks     the repo's approved checks on the reconciled tree; a failure
              blocks once with at most 600 characters; a timeout parks check_hung
5. snapshot   re-snapshot, so what a check wrote is not later a hand edit
6. advance    order_completed and the machine's next event

One block per order across steps 2-4, counted on the order (stop_blocked) and
cross-checked with stop_hook_active. A second failure: wrong_output (status),
the verdict's park (reconcile), or check_failed (checks).
"""
import json

from janus import checks, compat, compiler, definitions, drafts, fences, fresh, gitx, hygiene, ingest, \
    inplace, judge, ledger, machine, meter, orders, owners, provision, reconcile, session, ship, slices, \
    store, tokens, transcript, workspace
from janus import tasks as tasks_mod
from janus.hook.decision import Decision

SECOND_TIME = {"outside_ownership", "test_edited"}  # verdicts that get the one block first


def baseline_path(home, tok):
    return home.release_baseline(tok)


def repo_context(home, state):
    repo = state["repo"]
    rec, checkout = workspace.need(home, repo), workspace.repo_paths(home)[repo]
    branch = workspace.branch_name(rec, state["slug"])
    if provision.in_place(state):
        branch = state.get("in_place_branch")
    return {"repo": repo, "checkout": checkout, "default": rec["default_branch"],
            "remotes": [rec["remote_name"]] if rec.get("remote_name") else [], "branch": branch,
            "worktree": provision.workdir(home, state, repo), "objdir": home.objects(repo),
            "index": home.snapshot_index(state["slug"], repo)}


def snap_parked(home, L, tok, ctx):
    """Before parking on a check: record the work tree as it is, so what a check wrote
    is not taken for a hand edit at the next release (11)."""
    st = L.view().state
    tree = fresh.snapshot_tree(home, st["slug"], ctx["repo"], ctx["worktree"])
    if tree != st.get("last_tree"):
        L.transact(lambda s: ledger.event("reconciled", {"token": tok, "phase": "parked",
                                                         "tree": tree}))


def rollback_point(home, L, state, ctx, why, **more):
    """Record the work tree as it is before janus rolls anything back or restores
    anything in it (11), so what was there can be got back. Returns the tree."""
    point = fresh.snapshot_tree(home, state["slug"], ctx["repo"], ctx["worktree"])
    L.transact(lambda s: ledger.event("rollback_point", dict(more, repo=ctx["repo"], tree=point,
                                                             why=why)))
    return point


def locked_paths(state, repo, task="t01"):
    """The feature's test lock for `repo`, less what this task itself locked (D14:
    the lock guards one task's tests against later tasks)."""
    unlocked = set((state.get("unlocked") or {}).get(task) or []) | \
        set((state.get("reopens") or {}).get(task) or [])
    return [p for p, v in ((state.get("test_lock") or {}).get(repo) or {}).items()
            if v.get("task") != task and p not in unlocked]


def gather(home, state):
    c = repo_context(home, state)
    # 11 step 4: the feature's other work trees must not change under this order (P6-01)
    others = [(home.worktree(state["slug"], r), home.objects(r),
               home.snapshot_index(state["slug"], r))
              for r, b in sorted((state.get("bases") or {}).items())
              if r != c["repo"] and (b or {}).get("mode") != "in_place"]
    return c, reconcile.gather(checkout=c["checkout"], worktree=c["worktree"], branch=c["branch"],
                               remotes=c["remotes"], objdir=c["objdir"], index=c["index"],
                               others=others, in_place=provision.in_place(state))


def record_baseline(home, state, tok):
    """At order release (11): what the stop compares against. Written after the
    order_released event that announces it (5.3)."""
    _, base = gather(home, state)
    store.write_text(baseline_path(home, tok), json.dumps(base, sort_keys=True))
    return base


# --- the pipeline ----------------------------------------------------------------

def handed_back(payload):
    """True when the agent ended its run with SubagentHandback: a block can no longer
    continue it (found live, P5-09), so the stop's one retry is spent and the pipeline
    gives up at once (wrong_output or a park with a retry option) instead of waiting
    for a second stop that never comes."""
    try:
        return transcript.last_tool(payload.get("agent_transcript_path")) == "SubagentHandback"
    except (OSError, TypeError):
        return False


def _mine(events, tok, ev, **match):
    """This order's events of one kind, from the ledger as it stood when the run began:
    every caller asks what an earlier, interrupted run already recorded."""
    out = []
    for e in events:
        if e["ev"] == ev and e["data"].get("token") == tok and \
                all(e["data"].get(k) == v for k, v in match.items()):
            out.append(e["data"])
    return out


def _spend(payload):
    """Usage summed over the agent's messages, one row per message id (the last)."""
    tot = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0}
    try:
        rows = transcript.messages(payload.get("agent_transcript_path"))
    except (OSError, TypeError):
        return dict(tot, messages=0, unreadable=True)
    for _, _, u, _, _ in rows:
        for k, field in (("input", "input_tokens"), ("output", "output_tokens"),
                         ("cache_read", "cache_read_input_tokens"),
                         ("cache_creation", "cache_creation_input_tokens")):
            tot[k] += u.get(field, 0)
    return dict(tot, messages=len(rows), unreadable=False)


def spend(home, payload, role, state, tok):
    """Step 1: token totals for the ledger, priced into the month file (spec 15).
    An unreadable transcript is charged the role's ceiling."""
    u = _spend(payload)
    try:
        m = meter.ingest(home, None if u["unreadable"] else payload.get("agent_transcript_path"),
                         role=role, feature=state.get("slug"), session=payload.get("session_id"),
                         agent=payload.get("agent_id") or tok)
    except Exception as e:  # noqa: BLE001 - fail-safe: the stop pipeline goes on; the tokens are on the ledger
        return dict(u, usd=None, meter_error=str(e)[:200])
    return dict(u, usd=m["usd"], over_step=m["over_step"])


def _blocks_spent(seen, tok, payload):
    """How many of the stop's one retry-block this order has used: a recorded block, a
    stop the platform says follows a block, or an agent that handed back (live P5-09:
    a handed-back agent cannot be continued)."""
    after_block = payload.get("stop_hook_active") and not _mine(seen, tok, "stop_deferred")
    return len(_mine(seen, tok, "stop_blocked")) or (1 if after_block else 0) \
        or (1 if handed_back(payload) else 0)


def checks_on(environ, home, L, st, ctx, tree, tok, phase, remaining):
    """Step 4: the repo's checks on `tree`. One that already passed on it in this phase is
    skipped, so a run cut short by the hook's `remaining()` time resumes (checks.run_all)."""
    passed = {r["id"] for r in st.get("checks_run", []) if r.get("tree") == tree
              and r.get("phase") == phase and r.get("ok", r.get("exit") == 0) and not r.get("timed_out")}
    return checks.run_all(L, home, ctx["repo"], ctx["worktree"], tree=tree, environ=environ,
                          phase=phase, token=tok, skip=passed, feature=st["slug"], remaining=remaining)


def _deferred(L, tok, check, payload):
    """The checks did not fit in this stop: the agent stops again and they resume. This
    block is not the one retry-block; an agent that handed back cannot be continued, so
    its order waits for `janus recover` to finish the pipeline."""
    L.transact(lambda s: ledger.event("stop_deferred", {"token": tok, "check": check["id"]}))
    if handed_back(payload):
        return Decision()
    return Decision.block(f"janus: the checks need more time than one stop allows ({check['id']} "
                          "is next). Change nothing and stop again; they resume where they were.")


def run(environ, home, L, tok, payload, remaining=None):
    """Run (or resume) the pipeline for `tok`. Returns a Decision for SubagentStop.
    Checks that do not fit in `remaining()` resume at the agent's next stop."""
    st, seen = L.view().state, L.events()
    blocks = _blocks_spent(seen, tok, payload)

    def block_or(step, text, give_up):
        if blocks >= 1:
            return give_up()
        L.transact(lambda s: ledger.event("stop_blocked", {"token": tok, "step": step}))
        return Decision.block(text)

    def finish(fn):
        def guard(s):
            o = s["orders"].get(tok)
            return fn(s) if o and o["status"] == "released" else None
        L.transact(guard)
        return Decision()

    # 1. spend
    if not _mine(seen, tok, "usage_recorded"):
        u = spend(home, payload, "builder", st, tok)
        L.transact(lambda s: ledger.event("usage_recorded", dict(u, token=tok, role="builder")))

    # turn cap (8.5): the status is recorded as turn_cap whatever status.json says
    if fences.turns(home, tok) > fences.TURN_CAPS["builder"]:
        return finish(lambda s: machine.order_done(s, tok, status="turn_cap"))

    # 2. status
    draft = orders.draft_dir(home, tok)
    got, problem = drafts.read_status("builder", draft)
    if problem:
        return block_or("status", "janus: before you stop, write {}/status.json as {}.".format(
                draft, drafts.shape_text("builder", draft)),
                        lambda: finish(lambda s: machine.order_done(s, tok, status="wrong_output")))
    status, note = got["status"], got["note"]

    # 3. reconcile
    try:
        base = json.loads(baseline_path(home, tok).read_text())
    except (OSError, ValueError):
        return finish(lambda s: machine.order_parked(s, tok, "foreign_change",
                                                     {"text": f"no release baseline for {tok}"}))
    ctx, now = gather(home, st)
    diff = gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"], base["tree"], now["tree"]) \
        if now["tree"] and base.get("tree") else []
    here, foreign, rec_tree = provision.in_place(st), [], now["tree"]
    if here and now["exists"]:  # 11 in place: ownership is what the builder wrote
        diff, foreign, rec_tree = in_place_view(home, st, ctx, base, now, note, diff)
    verdicts = verdicts_for(home, st, ctx, base, now, diff)
    if not _mine(seen, tok, "reconciled", phase="stop", tree=rec_tree):
        L.transact(lambda s: ledger.event("reconciled", {
            "token": tok, "phase": "stop", "tree": rec_tree, "full": now["tree"],
            "foreign": foreign,
            "verdicts": [{"kind": v.kind, **v.detail} for v in verdicts]}))
    bad = reconcile.parks(verdicts)
    if bad:
        detail = {"text": violation_text(bad)}
        park = lambda: finish(lambda s: machine.order_parked(s, tok, bad.park, detail))
        if bad.kind in SECOND_TIME:
            return block_or("reconcile", "janus: you changed paths outside this task: {}. Put "
                            "them back, then stop.".format(", ".join(bad.detail.get("paths", []))), park)
        return park()

    if status != "done":
        return finish(lambda s: machine.order_done(s, tok, status=status, note=note or ""))

    # 3b. 23.4: what the task defined sits in its owner's files
    outside, unread = conformance(environ, home, st, ctx, now["tree"])
    if outside:
        return block_or("reconcile", f"janus: {outside['text']}. Move them into this task's owner, "
                        "or call the owner that has them, then stop.", lambda: finish(
                            lambda s: machine.order_parked(s, tok, "outside_ownership", outside)))

    # 14: the task's real exported-surface change, against what the plan card acknowledged
    if machine.is_feature(st) and not _mine(seen, tok, "obligation_checked", tree=rec_tree):
        armed = obligation_check(home, L, st, tok, ctx, base["tree"], diff, rec_tree)
        if armed:  # once per reconciled tree: a later stop re-checks its edits
            return finish(lambda s: machine.order_parked(s, tok, "obligation_armed", armed))

    # 4. checks, on the reconciled tree
    reason, check, ev = checks_on(environ, home, L, st, ctx, now["tree"], tok, "stop", remaining)
    st = L.view().state
    if reason == checks.OUT_OF_TIME:
        return _deferred(L, tok, check, payload)
    if reason == "check_hung":
        snap_parked(home, L, tok, ctx)
        return finish(lambda s: machine.order_parked(s, tok, "check_hung",
                                                     {"text": checks.hung_text(check)}))
    if reason == "check_failed":
        text = checks.excerpt(ev)

        def give_up():
            snap_parked(home, L, tok, ctx)
            return finish(lambda s: machine.order_parked(s, tok, "check_failed", {"text": text}))
        return block_or("checks", "janus: a check failed. Fix it, then stop again.\n" + text,
                        give_up)

    # 4b. the built-in hygiene scan: a duplicate sends the builder back once; what
    # remains rides with the evidence to the diff card and the judge
    found = hygiene_scan(home, L, st, tok, ctx, now["tree"])
    if found.get("duplicates") and blocks == 0:
        L.transact(lambda s: ledger.event("stop_blocked", {"token": tok, "step": "hygiene"}))
        return Decision.block(
            "janus: built-in scan: you added code that is already in this repository: {}. Call or move the "
            "existing code instead of repeating it, then stop again. If it has to stay, stop "
            "again as it is and say why in your status note.".format(
                    "; ".join(hygiene.duplicate_text(d) for d in found["duplicates"][:4])))

    # 5. re-snapshot after checks (in place: the owned tree; checks' outputs are not owned)
    after = evaluated_tree(home, st, ctx)
    if not _mine(seen, tok, "reconciled", phase="after_checks"):
        added = [p for s_, p in gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"],
                                                now["tree"], after) if s_ == "A"] \
            if after != now["tree"] and not here else []
        L.transact(lambda s: ledger.event("reconciled", {"token": tok, "phase": "after_checks",
                                                         "tree": after, "check_output": added}))

    # 6. advance
    size = evaluated(home, ctx, st["bases"].get(ctx["repo"], {}).get("commit") or base["head"],
                     after, note, dict(found, unread=unread) if unread else found)
    return finish(lambda s: machine.order_done(s, tok, status="done", checks_green=True,
                                               reconciled=True, **size))


def in_place_view(home, st, ctx, base, now, note, diff):
    """11, in place: (the builder's part of `diff`, the operator's edits, the tree to
    record). An operator edit is anything changed against the base commit that is not
    the builder's or excluded, whenever it was made (17.2: withholds Commit for me)."""
    inplace.record(home, st, inplace.valid_created(home, st, ctx, inplace.created_from_note(note)))
    mine = inplace.mine(home, st)
    bc = st["bases"].get(ctx["repo"], {}).get("commit") or base["head"]
    since_base = gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"],
                                 gitx.rev(ctx["worktree"], bc + "^{tree}"), now["tree"])
    foreign = sorted(p for _, p in since_base if p not in set(mine) | set(inplace.excluded(home, st)))
    return [(s_, p) for s_, p in diff if p in set(mine)], foreign, inplace.snapshot(home, st, ctx)


def evaluated_tree(home, st, ctx):
    """The tree a change is evaluated at: the whole work tree, or in place the base with
    only the builder's owned paths taken from the checkout (17.2)."""
    if provision.in_place(st):
        return inplace.snapshot(home, st, ctx)
    return fresh.snapshot_tree(home, st["slug"], ctx["repo"], ctx["worktree"])


def verdicts_for(home, st, ctx, base, now, diff, accept=()):
    """11: reconciliation of the work tree against the release baseline, with the
    task's ownership (plus paths the operator accepted into it) and the test lock. The
    stop pipeline and `janus recover`'s re-evaluation judge alike."""
    task = tasks_mod.current(home, st)
    return reconcile.judge(base, now, base_commit=st["bases"].get(ctx["repo"], {}).get("commit")
                           or base["head"], branch=ctx["branch"], default_branch=ctx["default"],
                           remotes=ctx["remotes"], diff=diff,
                           test_lock=locked_paths(st, ctx["repo"], (st.get("task") or {}).get("id", "t01")),
                           reopened=list(accept),
                           owns=tuple(tasks_mod.owned(task)) + tuple(accept),
                           new=tuple(task.get("new") or ()),
                           mode="in_place" if provision.in_place(st) else "worktree",
                           ship_record=st["ship"].get(ctx["repo"], "none"))


def added_definitions(environ, ctx, base, tree):
    """({path: [top-level names added between two trees]}, [changed source files no
    extractor reads]). Python by `ast`; other languages by universal-ctags when it is
    installed (before and after read alike), else by pattern (23.2)."""
    python = (".py", ".pyi")
    texts = {p: (gitx.text_in_tree(ctx["worktree"], ctx["objdir"], ctx["index"], base, p),
                 compiler.work_text(ctx["worktree"], p) or "")
             for s_, p in gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"], base, tree)
             if s_ in ("A", "M") and p.endswith(hygiene.CODE)}
    other = {f"{side}/{p}": t[i] for p, t in texts.items() if not p.endswith(python)
             for i, side in enumerate(("before", "after")) if t[i] is not None}
    out = checks.ctags(other, environ) if other else None
    tagged = definitions.from_ctags(out) if out is not None else None
    added, unread = {}, []
    for p, (before, after) in texts.items():
        if tagged is not None and not p.endswith(python):
            old = tagged.get(f"before/{p}", []) if before is not None else None
            new, how = tagged.get(f"after/{p}", []), definitions.EXACT
        else:
            new, how = definitions.extract(p, after)
            old = definitions.extract(p, before)[0] if before is not None else None
        if how == definitions.UNPARSED:
            unread.append(p)
        elif definitions.added(old, new):
            added[p] = definitions.added(old, new)
    return added, unread


def conformance(environ, home, st, ctx, tree, accept=()):
    """23.4: (the park detail or None, [files not read]) for the current feature task: a
    definition it added must be in a file its owner has (owners.conformance). The small
    path, and a task with no owner (a design from before the map), always conform.
    `accept`: paths the operator accepted into the task."""
    task = tasks_mod.current(home, st)
    if not machine.is_feature(st) or not task.get("owner"):
        return None, []
    try:
        added, unread = added_definitions(environ, ctx, task_base_tree(st, ctx), tree)
    except gitx.GitError:
        return None, ["(the task's diff could not be read)"]
    roots = workspace.declared_test_roots(home, ctx["repo"])
    added = {p: n for p, n in added.items() if not any(slices.covers(a, p) for a in accept)}
    found = owners.conformance(owners.Tree(tasks_mod.owner_rows(home, st, ctx["repo"])), task["owner"],
                               added, is_test=lambda p: judge.is_test_path(p, roots))
    return ({"text": owners.conformance_text(found, task["owner"]),
             "paths": [f["file"] for f in found]} if found else None), unread


def violation_text(bad):
    return "{}: {}".format(bad.kind.replace("_", " "),
                       ", ".join(bad.detail.get("paths", [])) or bad.detail)


def task_base_tree(state, ctx):
    """The tree a task's own change starts from: the tree the previous task of this
    repo was accepted at, else the repo's base commit."""
    tb = state.get("task_base_tree") or {}
    if isinstance(tb, dict) and tb.get("repo") == ctx["repo"] and tb.get("tree"):
        return tb["tree"]
    commit = (state.get("bases") or {}).get(ctx["repo"], {}).get("commit")
    return gitx.rev(ctx["worktree"], commit + "^{tree}") if commit else None


def hygiene_scan(home, L, st, tok, ctx, tree):
    """Run the built-in scan on what this task added (hygiene.py) and record it. Off for
    a repo whose record says `hygiene: false`. A scan that cannot run finds nothing and
    says so: it is advice beside the approved checks, not one of them."""
    if (workspace.repo(home, ctx["repo"]) or {}).get("hygiene") is False or \
            checks.has_duplication_check(home, ctx["repo"]):
        return {}  # turned off, or the repo's own detector is one of its approved checks
    try:
        base = task_base_tree(st, ctx)
        added = gitx.changed_lines(ctx["worktree"], ctx["objdir"], ctx["index"], base, tree)
        if provision.in_place(st):  # only the builder's own paths (11)
            mine = set(inplace.mine(home, st))
            added = {p: r for p, r in added.items() if p in mine}
        paths = gitx.run(["ls-files", "--cached", "--others", "--exclude-standard"],
                         ctx["worktree"]).splitlines()
        found = hygiene.scan(ctx["worktree"], paths, added)
    except Exception as e:  # noqa: BLE001 - fail-safe: a scan that cannot run is reported, never a pass or a stop
        found = {"duplicates": [], "unused": [], "skipped": f"the scan failed ({type(e).__name__})"}
    L.transact(lambda s: ledger.event("hygiene_checked", dict(found, token=tok, tree=tree)))
    return found


def evaluated(home, ctx, base_commit, tree, note, found=None):
    """What the machine records for an evaluated tree: its size against the base, and
    the evidence the diff card and the judge read."""
    base_tree = gitx.rev(ctx["worktree"], base_commit + "^{tree}")
    rows = gitx.numstat(ctx["worktree"], ctx["objdir"], ctx["index"], base_tree, tree)
    tests = judge.test_paths(ctx, tree, rows, workspace.declared_test_roots(home, ctx["repo"]))
    return {"files": len(rows), "lines": sum(a + r for _, a, r in rows),
            "evidence": {"tree": tree, "diff": rows[:50], "note": note, "tests": tests,
                         "base_tree": base_tree,
                         "weak_tests": judge.weak_tests(ctx["worktree"], tests),
                         "hygiene": found or {}}}


def obligation_check(home, L, st, tok, ctx, base_tree, diff, tree):
    """14: record the task's real exported-surface change. Returns the park detail when
    it goes beyond what was acknowledged, else None."""
    try:
        beyond, inside = compat.arm(home, st, ctx, base_tree, [p for _, p in diff])
    except Exception as e:  # noqa: BLE001 - fail-safe: fail closed: a check that could not run is not a pass
        beyond, inside = {"(surface check failed)": [type(e).__name__]}, {}
    L.transact(lambda s: ledger.event("obligation_checked", {
        "token": tok, "repo": ctx["repo"], "tree": tree, "beyond": beyond, "inside": inside}))
    if not beyond:
        return None
    text = "; ".join("{}: {}".format(p, ", ".join(n[:6])) for p, n in sorted(beyond.items()))
    return {"text": (f"exported surface changed beyond what was acknowledged: {text}. A migration "
                     "note is staged with `set note: <text>`.")[:600],
            "paths": sorted(beyond)}


# --- re-evaluation after a park option that keeps the work (P2-06) ---------------

def evaluate(environ, home, L, tok, *, accept=(), adopt=False, new_base=None, remaining=None):
    """Steps 3-6 of the pipeline on the work tree as it is now, for `janus recover`
    after `I fixed it`, `Re-run`, `Accept the paths into this task`, `Adopt it`,
    `Acknowledge`, `Re-check` or `Adopt the new HEAD`. `accept`: paths reopened by an
    override. `adopt`: refs and config as they are now become the baseline.
    `new_base`: the work tree's HEAD becomes the base commit. Ends in
    machine.reevaluated (the diff card, the judge, or a park)."""
    st = L.view().state
    try:
        base = json.loads(baseline_path(home, tok).read_text())
    except (OSError, ValueError):
        base = None
    ctx, now = gather(home, st)
    if base is None or adopt or new_base:
        base = dict(now, tree=(base or now)["tree"]) if base else now
        store.write_text(baseline_path(home, tok), json.dumps(base, sort_keys=True))
    if new_base:
        L.transact(lambda s: ledger.event("base_taken", {
            "repo": ctx["repo"], "mode": (s["bases"].get(ctx["repo"]) or {}).get("mode", "worktree"),
            "commit": new_base, "fetched_at": (s["bases"].get(ctx["repo"]) or {}).get("fetched_at"),
            "adopted": True}))
        st = L.view().state
    base_commit = st["bases"].get(ctx["repo"], {}).get("commit") or base["head"]
    diff = gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"], base["tree"], now["tree"]) \
        if now["tree"] and base.get("tree") else []
    if provision.in_place(st):
        diff = [(s_, p) for s_, p in diff if p in set(inplace.mine(home, st))]
    verdicts = verdicts_for(home, st, ctx, base, now, diff, accept)
    L.transact(lambda s: ledger.event("reconciled", {
        "token": tok, "phase": "recover", "tree": now["tree"],
        "verdicts": [{"kind": v.kind, **v.detail} for v in verdicts], "accepted": list(accept)}))
    bad = reconcile.parks(verdicts)

    def end(**kw):
        L.transact(lambda s: machine.reevaluated(s, **kw))
        return L.view().state
    if bad:
        return end(ok=False, park_reason=bad.park, detail={"text": violation_text(bad)})
    outside, unread = conformance(environ, home, st, ctx, now["tree"], accept)
    if outside:  # 23.4: re-evaluation holds the work to its owner as the stop does
        return end(ok=False, park_reason="outside_ownership", detail=outside)
    if machine.is_feature(st):
        armed = obligation_check(home, L, L.view().state, tok, ctx, base["tree"], diff, now["tree"])
        if armed:
            return end(ok=False, park_reason="obligation_armed", detail=armed)
    reason, check, ev = checks_on(environ, home, L, st, ctx, now["tree"], tok, "recover", remaining)
    if reason == checks.OUT_OF_TIME:  # the park stays; the same answer again resumes
        return None
    if reason:
        snap_parked(home, L, tok, ctx)
        return end(ok=False, park_reason=reason, detail={
            "text": checks.hung_text(check) if reason == "check_hung" else checks.excerpt(ev)})
    after = evaluated_tree(home, st, ctx)
    if after != now["tree"]:
        L.transact(lambda s: ledger.event("reconciled", {"token": tok, "phase": "after_checks",
                                                         "tree": after}))
    return end(ok=True, **evaluated(home, ctx, base_commit, after,
                                    "re-evaluated after: {}".format(st.get("park_choice")),
                                    dict(hygiene_scan(home, L, st, tok, ctx, now["tree"]),
                                         **({"unread": unread} if unread else {}))))


# --- other roles (8.4 steps 1-3 and 7; P2-04) ---------------------------------------

def role_run(environ, home, L, tok, payload, role):
    """Spend, status, ingest, advance for a planner, reviewer, judge or cartographer."""
    st, seen = L.view().state, L.events()
    blocks = _blocks_spent(seen, tok, payload)
    draft = orders.draft_dir(home, tok)

    def finish(status, data=None):
        def guard(s):
            o = s["orders"].get(tok)
            return machine.role_done(s, tok, status=status, data=data) \
                if o and o["status"] == "released" else None
        L.transact(guard)
        return Decision()

    def block_or(step, text):
        if blocks >= 1:  # 4.12: the one retry carries the evidence (machine.role_done)
            return finish("wrong_output", {"step": step, "problems": text[:1000]})
        L.transact(lambda s: ledger.event("stop_blocked", {"token": tok, "step": step}))
        return Decision.block(text[:600])

    if not _mine(seen, tok, "usage_recorded"):
        u = spend(home, payload, role, st, tok)
        L.transact(lambda s: ledger.event("usage_recorded", dict(u, token=tok, role=role)))
    if fences.turns(home, tok) > fences.TURN_CAPS[role]:
        return finish("turn_cap")
    doc, problem = drafts.read_status(role, draft)
    if problem:
        return block_or("status", f"janus: before you stop, fix status.json: {problem}. Shape: "
                                  f"{drafts.shape_text(role, draft)}")
    if role == "judge":
        return judge_verdict(environ, home, L, tok, doc)
    kind = (st["orders"].get(tok) or {}).get("kind")
    if doc["status"] == "done" and kind in drafts.VALIDATORS:
        order = st["orders"].get(tok) or {}
        files, problems = drafts.validate(kind, draft, ingest.draft_context(home, st, order))
        if problems:
            return block_or("ingest", "janus: your draft is not valid; fix it, then stop:\n- "
                            + "\n- ".join(problems))
        if not _mine(seen, tok, "artifact_ingested"):
            fp = home.feature(st["slug"])
            kdir = home.knowledge(order.get("repo") or st["repo"]) if kind == "knowledge" else None
            before = tasks_mod.requirement_texts(home, st) if kind == "spec_delta" else {}
            data = drafts.ingest(kind, files, feature_dir=fp.dir, knowledge_dir=kdir)
            L.transact(lambda s: ledger.event("artifact_ingested", dict(data, token=tok)))
            stale = ingest.stale_tasks(home, st, before) if kind == "spec_delta" else None
            if stale:  # 7.5: tasks whose requirements the delta changed or removed
                L.transact(lambda s: ledger.event("tasks_stale", dict(stale, token=tok)))
        out = {k: doc[k] for k in ("note", "evidence") if k in doc}
        if kind in ("design", "design_delta"):
            out["plan"], out["consumes"] = ingest.stamp_design(home, st)
            out["slice_repo"], out["depends"] = ingest.slice_map(home, st)
            out["reopens"] = ingest.design_reopens(home, st)
            try:  # 14: predicted obligations, for the plan card
                out["obligations"] = compat.predict(home, st, tasks_mod.rows(home, st),
                                                    out["slice_repo"])
            except Exception as e:  # noqa: BLE001 - fail-safe: unknown is listed, never silently nothing
                out["obligations"] = [{"task": None, "repo": st.get("repo"), "files": [],
                                       "fanout": "unknown", "consumers": [],
                                       "error": f"compatibility could not be predicted: {type(e).__name__}"}]
        if kind == "unrequested":  # 23.6: what nobody asked for becomes delta tasks through the planner
            try:
                found = json.loads(home.feature(st["slug"]).findings.read_text())
            except (OSError, ValueError):
                found = []
            out["remaining"] = len(found)
            out["summary"] = "; ".join("{} {}: {}".format(f["class"], f.get("requirement") or f.get("where"),
                                                      f["what"]) for f in found)[:1400]
        if kind in ("challenge", "decision"):  # 10 steps 3-6: one round, usually one card
            card, record = ingest.challenge_card(home, st, tok if kind == "decision" else None)
            out["card"] = card
            if card is None and record and (record["auto"] or record["delegated"]):
                out["rulings"] = record["auto"] + record["delegated"]
            if card is None and record and record["dropped"]:
                out["existing"] = [d["topic"] for d in record["dropped"]]
        return finish(doc["status"], out)
    return finish(doc["status"], {k: doc[k] for k in ("note", "evidence") if k in doc})


def judge_verdict(environ, home, L, tok, doc):
    """Apply the evidence rule (P2-05), then the machine's judge_done."""
    st = L.view().state
    o = st["orders"].get(tok)
    if not (o and o["status"] == "released"):
        return Decision()  # already finished (a repeat stop): run nothing again
    verdict, evidence, demoted = doc["status"], doc.get("evidence") or [], False
    if verdict == "reject":
        ev = st.get("evaluated") or {}
        ctx = repo_context(home, st)
        base_tree = gitx.rev(ctx["worktree"], (st["bases"].get(ctx["repo"], {}).get("commit") or
                                               "HEAD") + "^{tree}")
        changed = gitx.changed_lines(ctx["worktree"], ctx["objdir"], ctx["index"], base_tree,
                                     ev["tree"]) if ev.get("tree") and base_tree else {}
        approved = checks.approved(home, ctx["repo"])["checks"]

        def run_check(c, args):
            r = checks.run_recorded(L, home, ctx["repo"], c["id"], ctx["worktree"], args,
                                    tree=ev.get("tree"), environ=environ, phase="judge", token=tok)
            return None if r["timed_out"] else r["exit"]
        task = st.get("task") or {}
        good = judge.checkable(evidence, changed=changed, approved=approved, run_check=run_check,
                               requirement_ids={r for r, _ in judge.requirements(st, task)},
                               duplicates=(ev.get("hygiene") or {}).get("duplicates") or (),
                               uses=tasks_mod.current(home, st).get("uses") or ())
        if not good:
            verdict, demoted = "concern", True
        else:
            evidence = good

    def guard(s):
        o = s["orders"].get(tok)
        if not (o and o["status"] == "released"):
            return None
        return machine.judge_done(s, tok, verdict=verdict, note=doc.get("note", ""),
                                  evidence=evidence, demoted=demoted)
    L.transact(guard)
    return Decision()


def subagent_stop(payload, ctx, lease):
    """SubagentStop entry for a bound session."""
    if not lease.get("feature"):
        return Decision()
    home = session.home_of(lease, ctx.environ)
    L = machine.feature_ledger(home, lease["feature"],
                      session=payload.get("session_id"), actor=payload["agent_id"])
    tok = fences.held_order(L.view().state, payload["agent_id"])
    if tok is None:
        return Decision()  # no held order (or a platform agent): allow, nothing to add
    role = tokens.role_of(tok)
    if role != "builder":
        return role_run(ctx.environ, home, L, tok, payload, role)
    ship.restore_pending(home, L)  # a killed check run on a committed tree is put back first
    return run(ctx.environ, home, L, tok, payload, remaining=ctx.remaining)
