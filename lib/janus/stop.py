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
              violations block once; the rest park at once
4. checks     the repo's approved checks on the reconciled tree; a failure
              blocks once with at most 600 characters; a timeout parks check_hung
5. snapshot   re-snapshot, so what a check wrote is not later a hand edit
6. advance    order_completed and the machine's next event

One block per order across steps 2-4, counted on the order (stop_blocked) and
cross-checked with stop_hook_active. A second failure: wrong_output (status),
the verdict's park (reconcile), or check_failed (checks).
"""
import json
import os

from janus import checks, fences, fresh, gitx, judge, ledger, machine, orders, paths, provision, reconcile, slices, store
from janus.hook.decision import Decision

BLOCK_STEPS = ("status", "reconcile", "checks")
SECOND_TIME = {"outside_ownership", "test_edited"}  # verdicts that get the one block first


def baseline_path(home, tok):
    return home.local("baselines") / (tok + ".json")


def repo_context(home, state):
    repo = state["repo"]
    ws = store.read_json(home.workspace_json, "workspace") or {}
    rec = next(r for r in ws["repos"] if r["id"] == repo)
    loc = (store.read_json(home.workspace_local_json, "workspace_local") or {}).get("repos", {})
    branch = (rec.get("branch_pattern") or "feature/{slug}").replace("{slug}", state["slug"])
    if provision.in_place(state):
        branch = state.get("in_place_branch")
    return {"repo": repo, "checkout": loc[repo]["path"], "default": rec["default_branch"],
            "remotes": [rec["remote_name"]] if rec.get("remote_name") else [], "branch": branch,
            "worktree": provision.workdir(home, state, repo), "objdir": home.objects(repo),
            "index": home.local("snap") / ("%s-%s.index" % (state["slug"], repo))}


def snap_parked(home, L, tok, ctx):
    """Before parking on a check: record the work tree as it is, so what a check wrote
    is not taken for a hand edit at the next release (11)."""
    st = L.view().state
    tree = fresh.snapshot_tree(home, st["slug"], ctx["repo"], ctx["worktree"])
    if tree != st.get("last_tree"):
        L.transact(lambda s: ledger.event("reconciled", {"token": tok, "phase": "parked",
                                                         "tree": tree}))


def test_roots(home, repo):
    ws = store.read_json(home.workspace_json, "workspace") or {}
    return next((r.get("test_roots") or [] for r in ws.get("repos", []) if r["id"] == repo), [])


def tasks_owned(task):
    from janus import tasks as tasks_mod
    return tasks_mod.owned(task)


def _task(home, st):
    from janus import tasks as tasks_mod
    return tasks_mod.current(home, st)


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
               home.local("snap") / ("%s-%s.index" % (state["slug"], r)))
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
    path = payload.get("agent_transcript_path")
    last = None
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("type") != "assistant":
                    continue
                for c in (r.get("message") or {}).get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "tool_use":
                        last = c.get("name")
    except (OSError, TypeError):
        return False
    return last == "SubagentHandback"


def _mine(L, tok, ev, **match):
    out = []
    for e in L.events():
        if e["ev"] == ev and e["data"].get("token") == tok and \
                all(e["data"].get(k) == v for k, v in match.items()):
            out.append(e["data"])
    return out


def _spend(payload):
    """Usage summed by message id (agent transcripts repeat assistant rows)."""
    seen, tot = set(), {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0}
    path = payload.get("agent_transcript_path")
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    msg = json.loads(line).get("message") or {}
                except ValueError:
                    continue
                u, mid = msg.get("usage"), msg.get("id")
                if not u or not mid or mid in seen:
                    continue
                seen.add(mid)
                tot["input"] += u.get("input_tokens", 0)
                tot["output"] += u.get("output_tokens", 0)
                tot["cache_read"] += u.get("cache_read_input_tokens", 0)
                tot["cache_creation"] += u.get("cache_creation_input_tokens", 0)
    except (OSError, TypeError):
        return dict(tot, messages=0, unreadable=True)
    return dict(tot, messages=len(seen), unreadable=False)


def spend(home, payload, role, state, tok):
    """Step 1: token totals for the ledger, priced into the month file (spec 15).
    An unreadable transcript is charged the role's ceiling."""
    from janus import meter
    u = _spend(payload)
    try:
        m = meter.ingest(home, None if u["unreadable"] else payload.get("agent_transcript_path"),
                         role=role, feature=state.get("slug"), session=payload.get("session_id"),
                         agent=payload.get("agent_id") or tok)
    except Exception as e:  # the stop pipeline goes on; the tokens are on the ledger
        return dict(u, usd=None, meter_error=str(e)[:200])
    return dict(u, usd=m["usd"], over_step=m["over_step"])


class Blocked(Exception):
    def __init__(self, step, text):
        self.step, self.text = step, text


def run(environ, home, L, tok, payload):
    """Run (or resume) the pipeline for `tok`. Returns a Decision for SubagentStop."""
    st = L.view().state
    blocks = len(_mine(L, tok, "stop_blocked")) or (1 if payload.get("stop_hook_active") else 0) \
        or (1 if handed_back(payload) else 0)  # live P5-09: a handed-back agent cannot continue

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
    if not _mine(L, tok, "usage_recorded"):
        u = spend(home, payload, "builder", st, tok)
        L.transact(lambda s: ledger.event("usage_recorded", dict(u, token=tok, role="builder")))

    # turn cap (8.5): the status is recorded as turn_cap whatever status.json says
    if fences.turns(home, tok) > fences.TURN_CAPS["builder"]:
        return finish(lambda s: machine.order_done(s, tok, status="turn_cap"))

    # 2. status
    got = orders.read_status(home, tok)
    if got is None:
        return block_or("status", "janus: before you stop, write %s/status.json as "
                        "{\"status\": \"done\", \"note\": \"...\"} (status one of %s)."
                        % (orders.draft_dir(home, tok), ", ".join(orders.STATUSES)),
                        lambda: finish(lambda s: machine.order_done(s, tok, status="wrong_output")))
    status, note = got

    # 3. reconcile
    try:
        base = json.loads(baseline_path(home, tok).read_text())
    except (OSError, ValueError):
        return finish(lambda s: machine.order_parked(s, tok, "foreign_change",
                                                     {"text": "no release baseline for %s" % tok}))
    ctx, now = gather(home, st)
    diff = gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"], base["tree"], now["tree"]) \
        if now["tree"] and base.get("tree") else []
    here, foreign, rec_tree = provision.in_place(st), [], now["tree"]
    if here and now["exists"]:  # 11 in place: ownership is what the builder wrote
        from janus import inplace
        inplace.record(home, st, inplace.valid_created(home, st, ctx,
                                                        inplace.created_from_note(note)))
        mine = inplace.mine(home, st)
        # an operator edit is anything changed against the base commit that is not the
        # builder's or excluded, whenever it was made (17.2: withholds Commit for me)
        bc = st["bases"].get(ctx["repo"], {}).get("commit") or base["head"]
        since_base = gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"],
                                     gitx.rev(ctx["worktree"], bc + "^{tree}"), now["tree"])
        foreign = sorted(p for _, p in since_base
                         if p not in set(mine) | set(inplace.excluded(home, st)))
        diff = [(s_, p) for s_, p in diff if p in set(mine)]
        rec_tree = inplace.snapshot(home, st, ctx)
    verdicts = reconcile.judge(base, now, base_commit=st["bases"].get(ctx["repo"], {}).get("commit")
                               or base["head"], branch=ctx["branch"], default_branch=ctx["default"],
                               remotes=ctx["remotes"], diff=diff,
                               test_lock=locked_paths(st, ctx["repo"], (st.get("task") or {}).get("id", "t01")),
                               owns=tuple(tasks_owned(_task(home, st))),
                               new=tuple(_task(home, st).get("new") or ()),
                               mode="in_place" if here else "worktree",
                               ship_record=st["ship"].get(ctx["repo"], "none"))
    if not _mine(L, tok, "reconciled", phase="stop", tree=rec_tree):
        L.transact(lambda s: ledger.event("reconciled", {
            "token": tok, "phase": "stop", "tree": rec_tree, "full": now["tree"],
            "foreign": foreign,
            "verdicts": [{"kind": v.kind, **v.detail} for v in verdicts]}))
    bad = reconcile.parks(verdicts)
    if bad:
        detail = {"text": "%s: %s" % (bad.kind.replace("_", " "),
                                      ", ".join(bad.detail.get("paths", [])) or bad.detail)}
        park = lambda: finish(lambda s: machine.order_parked(s, tok, bad.park, detail))
        if bad.kind in SECOND_TIME:
            return block_or("reconcile", "janus: you changed paths outside this task: %s. Put "
                            "them back, then stop." % ", ".join(bad.detail.get("paths", [])), park)
        return park()

    if status != "done":
        return finish(lambda s: machine.order_done(s, tok, status=status, note=note or ""))

    # 14: the task's real exported-surface change, against what the plan card acknowledged
    if machine.is_feature(st) and not _mine(L, tok, "obligation_checked", tree=rec_tree):
        armed = obligation_check(home, L, st, tok, ctx, base["tree"], diff, rec_tree)
        if armed:  # once per reconciled tree: a later stop re-checks its edits
            return finish(lambda s: machine.order_parked(s, tok, "obligation_armed", armed))

    # 4. checks, on the reconciled tree
    rec = checks.approved(home, ctx["repo"])
    for c in [c for c in rec["checks"] if c["id"] != "setup"]:
        passed = [r for r in st.get("checks_run", []) if r.get("id") == c["id"] and
                  r.get("tree") == now["tree"] and r.get("exit") == 0 and not r.get("timed_out")]
        if passed:
            continue  # resumed run: this check already passed on this tree
        ev = checks.run(home, ctx["repo"], c["id"], ctx["worktree"], tree=now["tree"], environ=environ)
        data = {k: ev[k] for k in ("repo", "id", "exit", "timed_out", "duration_s", "tree", "log_hash")}
        L.transact(lambda s, data=data: ledger.event("check_run", dict(data, token=tok, phase="stop")))
        st = L.view().state
        if ev["timed_out"]:
            snap_parked(home, L, tok, ctx)
            return finish(lambda s: machine.order_parked(
                s, tok, "check_hung", {"text": "%s ran past %ss" % (c["id"], c["timeout_s"])}))
        if ev["exit"] != 0:
            text = checks.excerpt(ev)

            def give_up(text=text):
                snap_parked(home, L, tok, ctx)
                return finish(lambda s: machine.order_parked(s, tok, "check_failed",
                                                             {"text": text}))
            return block_or("checks", "janus: a check failed. Fix it, then stop again.\n" + text,
                            give_up)

    # 5. re-snapshot after checks (in place: the owned tree; checks' outputs are not owned)
    after = fresh.snapshot_tree(home, st["slug"], ctx["repo"], ctx["worktree"])
    if here:
        from janus import inplace
        full_after, after = after, inplace.snapshot(home, st, ctx)
    if not _mine(L, tok, "reconciled", phase="after_checks"):
        added = [p for s_, p in gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"],
                                                now["tree"], after) if s_ == "A"] \
            if after != now["tree"] and not here else []
        L.transact(lambda s: ledger.event("reconciled", {"token": tok, "phase": "after_checks",
                                                         "tree": after, "check_output": added}))

    # 6. advance
    base_tree = gitx.rev(ctx["worktree"], (st["bases"].get(ctx["repo"], {}).get("commit") or
                                           base["head"]) + "^{tree}")
    rows = gitx.numstat(ctx["worktree"], ctx["objdir"], ctx["index"], base_tree, after)
    lines = sum(a + r for _, a, r in rows)
    tests = judge.test_paths(ctx, after, rows, test_roots(home, ctx["repo"]))
    return finish(lambda s: machine.order_done(
        s, tok, status="done", checks_green=True, reconciled=True, files=len(rows), lines=lines,
        evidence={"tree": after, "diff": rows[:50], "note": note, "tests": tests,
                  "base_tree": base_tree}))


def obligation_check(home, L, st, tok, ctx, base_tree, diff, tree):
    """14: record the task's real exported-surface change. Returns the park detail when
    it goes beyond what was acknowledged, else None."""
    from janus import compat
    try:
        beyond, inside = compat.arm(home, st, ctx, base_tree, [p for _, p in diff])
    except Exception as e:  # fail closed: a check that could not run is not a pass
        beyond, inside = {"(surface check failed)": [type(e).__name__]}, {}
    L.transact(lambda s: ledger.event("obligation_checked", {
        "token": tok, "repo": ctx["repo"], "tree": tree, "beyond": beyond, "inside": inside}))
    if not beyond:
        return None
    text = "; ".join("%s: %s" % (p, ", ".join(n[:6])) for p, n in sorted(beyond.items()))
    return {"text": ("exported surface changed beyond what was acknowledged: %s. A migration "
                     "note is staged with `set note: <text>`." % text)[:600],
            "paths": sorted(beyond)}


# --- re-evaluation after a park option that keeps the work (P2-06) ---------------

def evaluate(environ, home, L, tok, *, accept=(), adopt=False, new_base=None):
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
    lock = locked_paths(st, ctx["repo"], (st.get("task") or {}).get("id", "t01"))
    here = provision.in_place(st)
    if here:
        from janus import inplace
        diff = [(s_, p) for s_, p in diff if p in set(inplace.mine(home, st))]
    verdicts = reconcile.judge(base, now, base_commit=base_commit, branch=ctx["branch"],
                               default_branch=ctx["default"], remotes=ctx["remotes"], diff=diff,
                               test_lock=lock, reopened=list(accept),
                               mode="in_place" if here else "worktree",
                               ship_record=st["ship"].get(ctx["repo"], "none"))
    L.transact(lambda s: ledger.event("reconciled", {
        "token": tok, "phase": "recover", "tree": now["tree"],
        "verdicts": [{"kind": v.kind, **v.detail} for v in verdicts], "accepted": list(accept)}))
    bad = reconcile.parks(verdicts)

    def end(**kw):
        L.transact(lambda s: machine.reevaluated(s, **kw))
        return L.view().state
    if bad:
        return end(ok=False, park_reason=bad.park, detail={"text": "%s: %s" % (
            bad.kind.replace("_", " "), ", ".join(bad.detail.get("paths", [])) or bad.detail)})
    if machine.is_feature(st):
        armed = obligation_check(home, L, L.view().state, tok, ctx, base["tree"], diff, now["tree"])
        if armed:
            return end(ok=False, park_reason="obligation_armed", detail=armed)
    for c in [c for c in checks.approved(home, ctx["repo"])["checks"] if c["id"] != "setup"]:
        ev = checks.run(home, ctx["repo"], c["id"], ctx["worktree"], tree=now["tree"], environ=environ)
        data = {k: ev[k] for k in ("repo", "id", "exit", "timed_out", "duration_s", "tree", "log_hash")}
        L.transact(lambda s, data=data: ledger.event("check_run", dict(data, token=tok,
                                                                       phase="recover")))
        if ev["timed_out"]:
            snap_parked(home, L, tok, ctx)
            return end(ok=False, park_reason="check_hung",
                       detail={"text": "%s ran past %ss" % (c["id"], c["timeout_s"])})
        if ev["exit"] != 0:
            snap_parked(home, L, tok, ctx)
            return end(ok=False, park_reason="check_failed", detail={"text": checks.excerpt(ev)})
    after = fresh.snapshot_tree(home, st["slug"], ctx["repo"], ctx["worktree"])
    if here:
        after = inplace.snapshot(home, st, ctx)
    if after != now["tree"]:
        L.transact(lambda s: ledger.event("reconciled", {"token": tok, "phase": "after_checks",
                                                         "tree": after}))
    base_tree = gitx.rev(ctx["worktree"], base_commit + "^{tree}")
    rows = gitx.numstat(ctx["worktree"], ctx["objdir"], ctx["index"], base_tree, after)
    tests = judge.test_paths(ctx, after, rows, test_roots(home, ctx["repo"]))
    return end(ok=True, files=len(rows), lines=sum(a + r for _, a, r in rows),
               evidence={"tree": after, "diff": rows[:50], "tests": tests, "base_tree": base_tree,
                         "note": "re-evaluated after: %s" % st.get("park_choice")})


# --- other roles (8.4 steps 1-3 and 7; P2-04) ---------------------------------------

def draft_context(home, state, order=None):
    """What a draft is validated against: registered repos; per repo, the tree at
    the feature's base for it (else the repo's base ref) and its approved checks;
    for knowledge cards, citations checked against the order's repo."""
    from janus import workspace
    ws = store.read_json(home.workspace_json, "workspace") or {}
    loc = (store.read_json(home.workspace_local_json, "workspace_local") or {}).get("repos", {})
    recs = {r["id"]: r for r in ws.get("repos", [])}
    readers, unreadable = {}, {}

    def reader(repo):
        if repo in readers or repo in unreadable:
            return readers.get(repo)
        try:
            checkout = loc[repo]["path"]
            base = (state.get("bases") or {}).get(repo, {}).get("commit") or \
                gitx.rev(checkout, workspace.base_ref(recs[repo]))
            if not base:
                raise KeyError("base")
            exists, blob = slices.tree_reader(checkout, base)
            readers[repo] = (exists, blob, checkout, base)
        except (KeyError, TypeError, gitx.GitError):
            unreadable[repo] = "no base tree to check paths against"
        return readers.get(repo)

    for repo in recs:
        reader(repo)

    def exists_in(repo, path):
        r = reader(repo)
        return bool(r) and r[0](path)

    def checks_of(repo):
        return {c["id"] for c in checks.approved(home, repo)["checks"]} if repo in recs else set()

    ctx = {"repo_ids": set(recs), "exists_in": exists_in, "checks_of": checks_of,
           "unreadable": unreadable}
    try:  # a design's tasks name requirements the approved spec has
        from janus import drafts
        text = home.feature(state["slug"]).spec.read_text(encoding="utf-8")
        ctx["requirement_ids"] = [m.group(1) for m in map(drafts.REQ_LINE.match, text.splitlines()) if m]
    except (OSError, KeyError, TypeError):
        pass
    krepo = (order or {}).get("repo") or state.get("repo")
    kr = reader(krepo) if krepo in recs else None
    if kr:
        ctx["citation_ok"] = lambda path, blob: (kr[1](path) or "").startswith(blob)
    else:
        ctx["citation_ok"] = lambda path, blob: False

    def line_count(path):  # a reviewer's path:line anchor resolves at the base (10)
        sha = kr[1](path) if kr else None
        if not sha:
            return None
        try:
            return len(gitx.run(["cat-file", "blob", sha], kr[2]).splitlines())
        except gitx.GitError:
            return None
    ctx["line_count"] = line_count
    rec = recs.get(krepo) or {}
    ctx["security_paths"] = list(rec.get("security_paths") or [])
    ctx["external_consumers"] = bool(rec.get("external_consumers"))
    return ctx


def role_run(environ, home, L, tok, payload, role):
    """Spend, status, ingest, advance for a planner, reviewer, judge or cartographer."""
    from janus import drafts
    st = L.view().state
    blocks = len(_mine(L, tok, "stop_blocked")) or (1 if payload.get("stop_hook_active") else 0) \
        or (1 if handed_back(payload) else 0)  # live P5-09: a handed-back agent cannot continue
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

    if not _mine(L, tok, "usage_recorded"):
        u = spend(home, payload, role, st, tok)
        L.transact(lambda s: ledger.event("usage_recorded", dict(u, token=tok, role=role)))
    if fences.turns(home, tok) > fences.TURN_CAPS[role]:
        return finish("turn_cap")
    doc, problem = drafts.read_status(role, draft)
    if problem:
        return block_or("status", "janus: before you stop, fix status.json: %s. Shape: %s"
                        % (problem, drafts.shape_text(role, draft)))
    if role == "judge":
        return judge_verdict(environ, home, L, tok, doc)
    kind = (st["orders"].get(tok) or {}).get("kind")
    if doc["status"] == "done" and kind in drafts.VALIDATORS:
        order = st["orders"].get(tok) or {}
        files, problems = drafts.validate(kind, draft, draft_context(home, st, order))
        if problems:
            return block_or("ingest", "janus: your draft is not valid; fix it, then stop:\n- "
                            + "\n- ".join(problems))
        if not _mine(L, tok, "artifact_ingested"):
            fp = home.feature(st["slug"])
            kdir = home.knowledge(order.get("repo") or st["repo"]) if kind == "knowledge" else None
            data = drafts.ingest(kind, files, feature_dir=fp.dir, knowledge_dir=kdir)
            L.transact(lambda s: ledger.event("artifact_ingested", dict(data, token=tok)))
        out = {k: doc[k] for k in ("note", "evidence") if k in doc}
        if kind in ("design", "design_delta"):  # 6.2: the first design sizes the feature
            out.update(design_size(home.feature(st["slug"]).dir))
            out["plan"], out["consumes"] = stamp_design(home, st)
            out["slice_repo"], out["depends"] = slice_map(home, st)
            out["reopens"] = design_reopens(home, st)
            try:  # 14: predicted obligations, for the plan card
                from janus import compat, tasks as tasks_mod
                out["obligations"] = compat.predict(home, st, tasks_mod._rows(home, st),
                                                    out["slice_repo"])
            except Exception as e:  # unknown is listed, never silently nothing
                out["obligations"] = [{"task": None, "repo": st.get("repo"), "files": [],
                                       "fanout": "unknown", "consumers": [],
                                       "error": "compatibility could not be predicted: %s"
                                                % type(e).__name__}]
        if kind == "converge":  # 14: discharge this slice's armed obligations by consumer search
            prefix = "%s.s%s." % (st["feature"], st.get("slice"))  # this slice's tasks only
            names = sorted({n for e in L.events() if e["ev"] == "obligation_checked"
                            and e["data"].get("repo") == st["repo"]
                            and (e["data"].get("token") or "").startswith(prefix)
                            for ns in (e["data"].get("inside") or {}).values() for n in ns})
            if names:
                from janus import compat
                try:
                    hits = compat.discharge(home, st, st["repo"], names)
                except Exception:
                    hits = None
                L.transact(lambda s: ledger.event("obligations_discharged", {
                    "repo": st["repo"], "slice": st.get("slice"), "names": names, "hits": hits}))
        if kind == "converge":  # 4.10: what remains becomes delta tasks through the planner
            try:
                found = json.loads((home.feature(st["slug"]).dir / "findings.json").read_text())
            except (OSError, ValueError):
                found = []
            out["remaining"] = len(found)
            out["summary"] = "; ".join("%s %s: %s" % (f["class"], f.get("requirement") or f.get("where"),
                                                      f["what"]) for f in found)[:1400]
        if kind in ("challenge", "decision"):  # 10 steps 3-6: one round, usually one card
            card, record = challenge_card(home, st, tok if kind == "decision" else None)
            out["card"] = card
            if card is None and record and (record["auto"] or record["delegated"]):
                out["rulings"] = record["auto"] + record["delegated"]
            if card is None and record and record["dropped"]:
                out["existing"] = [d["topic"] for d in record["dropped"]]
        return finish(doc["status"], out)
    return finish(doc["status"], {k: doc[k] for k in ("note", "evidence") if k in doc})


def challenge_card(home, st, decision=None):
    """Compose this round's card from the ingested items (pushback.compose). Topics
    already ruled are closed; a second round in the same scope keeps only items
    whose requirement text changed; standing delegation rules reversible items."""
    from janus import drafts, pushback
    fdir = home.feature(st["slug"]).dir
    try:
        items = json.loads((fdir / "items.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    try:
        spec = (fdir / "spec.md").read_text(encoding="utf-8")
    except OSError:
        spec = ""  # the small path has no spec
    texts = {}
    for line in spec.splitlines():
        m = drafts.REQ_LINE.match(line)
        if m:
            texts[m.group(1)] = line.strip()
    scope = "s0" if st["stage"] in ("spec", "build") else "s%d" % st.get("slice", 1)
    rounds = store.read_json(fdir / "rounds.json", "rounds") or {"rounds": {}}
    previous = None if decision else rounds["rounds"].get(scope)
    card, record = pushback.compose(
        items, closed={r["topic"] for r in st.get("rulings") or []
                       if not r.get("undone") and not r.get("superseded_by")},
        delegation_reversible=(st.get("delegation") or "").startswith("Decide"),
        previous_anchors=previous, anchor_text=lambda a: texts.get(a, object()))
    if not decision:  # a builder's question is not a round of the spec's challenge
        rounds["rounds"][scope] = {it["anchor"]: texts.get(it["anchor"]) for it in items}
        store.write_json(fdir / "rounds.json", "rounds", rounds)
    store.write_json(fdir / ("challenge-%s.json" % (decision or scope)), "challenge", record)
    return card, record


def stamp_design(home, st):
    """5.4: pointers stamped with blobs from the slice repo's base; returns the plan."""
    from janus import planning, tasks as tasks_mod
    readers = {}

    slice_repo, _ = slice_map(home, st)

    def blob_of(n, path):
        # each slice's pointers are stamped from its own repo (live P6-07: app1's
        # pointers were looked up in lib and never stamped)
        repo = slice_repo.get(str(n)) or st.get("repo")
        if repo not in readers:
            try:
                checkout, commit = planning.base_commit(home, st, repo)
                readers[repo] = slices.tree_reader(checkout, commit)
            except (LookupError, gitx.GitError):
                readers[repo] = None
        r = readers[repo]
        return r[1](path) if r else None
    stamped = tasks_mod.stamp_file(home, st, blob_of)
    return tasks_mod.plan(stamped), {t["id"]: list(t.get("consumes_topics") or [])
                                     for t in stamped if t.get("consumes_topics")}


def design_reopens(home, st):
    """5.4: locked test paths the design's tasks reopen, for the plan card."""
    from janus import tasks as tasks_mod
    rows = tasks_mod._rows(home, st)
    repo = st.get("repo")
    locked = set((st.get("test_lock") or {}).get(repo) or {})
    roots = test_roots(home, repo)
    return slices.reopens(rows, locked, lambda p: judge.is_test_path(p, roots))


def slice_map(home, st):
    """P6-01, P6-05: each slice's repo and the slices it waits for, from slices.json."""
    try:
        sl = json.loads((home.feature(st["slug"]).dir / "slices.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    sr = {str(x["n"]): x.get("repo") for x in sl if isinstance(x, dict) and "n" in x}
    deps = {str(x["n"]): list(x.get("depends_on_release_of") or []) for x in sl
            if isinstance(x, dict) and x.get("depends_on_release_of")}
    return sr, deps


def design_size(fdir):
    """{"tasks": n, "repos": m} from the ingested design."""
    from janus import slices as slices_mod
    try:
        tasks, _ = slices_mod.parse_tasks((fdir / "tasks.jsonl").read_text(encoding="utf-8"))
        sl = json.loads((fdir / "slices.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {"tasks": len(tasks), "repos": len({s.get("repo") for s in sl if isinstance(s, dict)})}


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
            r = checks.run(home, ctx["repo"], c["id"], ctx["worktree"], args, tree=ev.get("tree"),
                           environ=environ)
            data = {k: r[k] for k in ("repo", "id", "exit", "timed_out", "duration_s", "tree",
                                      "log_hash")}
            L.transact(lambda s: ledger.event("check_run", dict(data, token=tok, phase="judge",
                                                                args=list(args))))
            return None if r["timed_out"] else r["exit"]
        task = st.get("task") or {}
        good = judge.checkable(evidence, changed=changed, approved=approved, run_check=run_check,
                               requirement_ids={r for r, _ in judge.requirements(st, task)})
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
    from janus import session
    if not lease.get("feature"):
        return Decision()
    home = session.home_of(lease, ctx.environ)
    L = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD,
                      session=payload.get("session_id"), actor=payload["agent_id"])
    tok = fences.held_order(L.view().state, payload["agent_id"])
    if tok is None:
        return Decision()  # no held order (or a platform agent): allow, nothing to add
    role = orders.parse_token(tok)["role"]
    if role != "builder":
        return role_run(ctx.environ, home, L, tok, payload, role)
    from janus import ship
    ship.restore_pending(home, L)  # a killed check run on a committed tree is put back first
    return run(ctx.environ, home, L, tok, payload)
