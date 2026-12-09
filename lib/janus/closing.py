"""Closing (spec 23.5, 23.6): what "built" means, checked in code at the end of a slice.

`janus close <feature>` is a request verb the main session runs when a slice's last
task is accepted. It does what a reviewer's reading used to stand for:

- every slice: compatibility discharge for the slice's changed names (14);
- a repo's last slice: that repo's acceptance checks on the built tree, and its
  ratchets once more against the pristine tree's findings (the whole diff);
- the feature's last slice: the traceability table, every requirement `met`, `by eye`,
  `failed` or `untested`, written to `features/<slug>/trace.json`.

What fails goes to the planner as a delta (machine.closed). `guard()` is the other end
of the same checks: during `janus prepare`, on the pristine tree, an acceptance check
that already passes tests nothing and sends the design back. `land_delta()` writes a
shipped feature's ownership delta into the repo's map (23.1).
"""
import json

from janus import checks, compat, drafts, gitx, knowledge, ledger, machine, owners, requests, stop, \
    store, workspace
from janus import tasks as tasks_mod
from janus.hook.decision import Decision

TRACE_FILE = "trace.json"
MET, BY_EYE, FAILED, UNTESTED, PENDING = "met", "by eye", "failed", "untested", "pending"


def entries(home, state, repo=None):
    """(acceptance.json's entries, for `repo` when given; whether the file is the one the
    plan card approved). A file changed since approval does not run (23.5)."""
    path = home.feature(state["slug"]).dir / drafts.ACCEPTANCE_FILE
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], True
    approved = ((state.get("approved") or {}).get(drafts.ACCEPTANCE_FILE) or {}).get("hash")
    rows = [e for e in rows if isinstance(e, dict) and (repo is None or e.get("repo") == repo
                                                        or "prose" in e)]
    return rows, approved == store.file_sha(path)


class OutOfTime(Exception):
    """`janus close` did not fit in one call; what ran is recorded and the next call resumes."""


def _fits(remaining, seconds):
    if remaining is not None and remaining() < seconds + checks.MARGIN_S:
        raise OutOfTime()


def _closed_on(L, ev, repo, tree):
    """The `ev` events of this close: this repo, on the tree being closed."""
    return [e["data"] for e in L.events() if e["ev"] == ev and e["data"].get("repo") == repo
            and e["data"].get("tree") == tree and e["data"].get("phase", "close") == "close"]


def _run(environ, home, L, state, repo, worktree, tree, phase, remaining=None):
    """Run the repo's approved acceptance checks and record them. Returns
    [(entry, result)]; [] when there are none or the file changed since approval. At
    close, a check already run on this tree is not run again (a resumed close), and
    one that does not fit in `remaining()` raises OutOfTime after recording the rest."""
    rows, approved = entries(home, state, repo)
    rows = [e for e in rows if "argv" in e] if approved else []
    done = {r["id"]: r for d in (_closed_on(L, "acceptance_checked", repo, tree) if phase == "close" else [])
            for r in d.get("results") or []}
    if not rows:
        return []
    got, late = [], None
    for e in rows:
        if checks.acceptance_id(e) in done:
            got.append((e, done[checks.acceptance_id(e)]))
            continue
        try:
            _fits(remaining, checks.acceptance_budget_s(e))
        except OutOfTime as err:
            late = err
            break
        got.append((e, checks.run_acceptance(home, e, worktree, environ=environ)))
    fresh = [(e, r) for e, r in got if checks.acceptance_id(e) not in done]
    if fresh:
        _record_acceptance(L, repo, tree, phase, fresh)
    if late:
        raise late
    return got


def _record_acceptance(L, repo, tree, phase, got):
    L.transact(lambda s: ledger.event("acceptance_checked", {
        "repo": repo, "tree": tree, "phase": phase,
        "hash": (s.get("approved") or {}).get(drafts.ACCEPTANCE_FILE, {}).get("hash"),
        "results": [{k: r[k] for k in ("id", "requirement", "met", "exit", "timed_out")}
                    for _, r in got]}))


def guard(environ, home, L, repo, worktree, tree):
    """The base guard (23.5, G3), on the pristine work tree during `janus prepare`: as
    lines, the `Observe:` checks that already meet their `expect` (they test nothing) and
    the `Keep:` checks that do not (there is nothing to keep); [] when every check is as
    it should be. Run once per approved acceptance.json."""
    st = L.view().state
    approved = (st.get("approved") or {}).get(drafts.ACCEPTANCE_FILE, {}).get("hash")
    if any(e["ev"] == "acceptance_checked" and e["data"].get("phase") == "base"
           and e["data"].get("repo") == repo and e["data"].get("hash") == approved for e in L.events()):
        return []
    return [checks.acceptance_text(e) + (" fails" if e.get("keep") else " already passes")
            for e, r in _run(environ, home, L, st, repo, worktree, tree, "base") if r["met"] != bool(e.get("keep"))]


def _discharge(environ, home, L, st, ctx, tree, remaining=None):
    """14: this slice's armed obligations, by a checker, a consumer search or a consumer
    build; recorded for the slice card. Once per tree (a resumed close skips it)."""
    if any(d.get("slice") == st.get("slice") for d in _closed_on(L, "obligations_discharged", st["repo"], tree)):
        return
    prefix = "{}.s{}.".format(st["feature"], st.get("slice"))
    names = sorted({n for e in L.events() if e["ev"] == "obligation_checked"
                    and e["data"].get("repo") == st["repo"]
                    and (e["data"].get("token") or "").startswith(prefix)
                    for ns in (e["data"].get("inside") or {}).values() for n in ns})
    if not names:
        return
    ids, builds = checks.discharge_checks(home, st["repo"])
    _fits(remaining, sum(checks.budget_s(c) for c in checks.runnable(home, st["repo"])
                         if c["id"] in set(ids) | set(builds)))
    try:
        hits, by = compat.discharge_slice(L, home, st, ctx, names, environ)
    except Exception:  # noqa: BLE001 - fail-safe: an undischarged obligation is listed as unknown
        hits, by = None, "search"
    L.transact(lambda s: ledger.event("obligations_discharged", {
        "repo": st["repo"], "slice": st.get("slice"), "names": names, "hits": hits, "by": by,
        "tree": tree}))


def _ratchets(environ, home, L, st, ctx, tree, remaining=None):
    """Each ratchet of the repo once more, against what the pristine tree had: the
    findings the whole feature added (23.6). One already judged on this tree is not
    run again (a resumed close)."""
    out, done = [], {d["id"]: d["new"] for d in _closed_on(L, "ratchet_closed", ctx["repo"], tree)}
    for c in checks.runnable(home, ctx["repo"]):
        if not c.get("ratchet"):
            continue
        if c["id"] in done:
            new = done[c["id"]]
        else:
            _fits(remaining, checks.budget_s(c))
            ev = checks.run_recorded(L, home, ctx["repo"], c["id"], ctx["worktree"], tree=tree,
                                     environ=environ, phase="close")
            new = [] if ev["timed_out"] else checks.ratchet_new(home, st["slug"], ctx["repo"], c["id"],
                                                                 ev["log"], against="origin") or []
            L.transact(lambda s, c=c, new=new: ledger.event("ratchet_closed", {
                "repo": ctx["repo"], "id": c["id"], "tree": tree, "new": new}))
        if new:
            out.append("{}: {} finding(s) the feature adds: {}".format(c["id"], len(new), "; ".join(new[:3])))
    return out


def trace(home, L, st):
    """The traceability table (23.6): {requirement: {status, how}}. A requirement is
    judged once every task that names it is done; until then it is `pending`."""
    spec = home.feature(st["slug"]).spec
    try:
        text = spec.read_text(encoding="utf-8")
    except OSError:
        text = ""
    rows, approved = entries(home, st)
    done = set(st.get("tasks_done") or [])
    tasks = tasks_mod.rows(home, st)
    tested = {e["data"].get("task") for e in L.events() if e["ev"] == "tests_locked" and e["data"].get("paths")}
    ran = {}
    for e in L.events():  # the last close-phase run of each check wins
        if e["ev"] == "acceptance_checked" and e["data"].get("phase") == "close":
            ran.update({r["id"]: r for r in e["data"].get("results") or []})
    try:
        gates = {r for s in json.loads(home.feature(st["slug"]).slices.read_text(encoding="utf-8"))
                 for r in s.get("gate_requirements") or []}
    except (OSError, ValueError, AttributeError):
        gates = set()
    table = {}
    for req, _, _ in drafts.requirements(text):
        mine = [t for t in tasks if req in (t.get("requirement_ids") or [])]
        results = [ran[i] for i in (checks.acceptance_id(e) for e in rows
                                    if e.get("requirement") == req and "argv" in e) if i in ran]
        argv = [e for e in rows if e.get("requirement") == req and "argv" in e]
        if any(t["id"] not in done for t in mine):
            table[req] = {"status": PENDING, "how": "tasks still to build"}
        elif any(not r["met"] for r in results):
            table[req] = {"status": FAILED, "how": "acceptance check {} is red".format(
                ", ".join(r["id"] for r in results if not r["met"]))}
        elif results and len(results) == len(argv):
            table[req] = {"status": MET, "how": "acceptance check " + ", ".join(r["id"] for r in results)}
        elif any(t["id"] in tested for t in mine):
            table[req] = {"status": MET, "how": "tests of " + ", ".join(
                t["id"] for t in mine if t["id"] in tested)}
        elif req in gates:
            table[req] = {"status": MET, "how": "a slice gate"}
        elif argv:
            table[req] = {"status": UNTESTED, "how": "its acceptance check did not run"
                          + ("" if approved else " (acceptance.json changed since it was approved)")}
        else:
            table[req] = {"status": BY_EYE, "how": "; ".join(
                t for r, _, _, t in drafts.examples(text) if r == req)[:300]}
    return table


def summary(home, state):
    """Lines for the feature's last card: the table in one line, then what to check by
    eye. '' before any close has run."""
    doc = store.read_json(home.feature(state["slug"]).dir / TRACE_FILE, default=None)
    if not doc:
        return ""
    table = doc.get("requirements") or {}
    count = {s: sum(1 for v in table.values() if v["status"] == s) for s in (MET, BY_EYE, FAILED, UNTESTED)}
    lines = ["Requirements: {} met, {} by eye, {} failed, {} untested.".format(
        count[MET], count[BY_EYE], count[FAILED], count[UNTESTED])]
    lines += ["Check by eye, {}: {}".format(r, v["how"]) for r, v in sorted(table.items())
              if v["status"] == BY_EYE][:4]
    return "\n".join(lines)


def close_request(payload, ctx, args):
    """requests.HANDLERS['close']: `janus close <feature>`."""
    _, home, L = requests.open_main(payload, ctx, args, "close", "<bound feature>", 1)
    st = L.view().state
    if not machine.closing_due(st):
        return requests.refused_here(st, "close"), ""
    c = stop.repo_context(home, st)
    tree = (st.get("evaluated") or {}).get("tree") or st.get("last_tree")
    findings = []
    try:
        _discharge(ctx.environ, home, L, st, c, tree, ctx.remaining)
        if machine.repo_last(st):  # 23.6: this repo is built; hold it to what the spec said
            findings += ["{} is red (exit {}){}".format(checks.acceptance_text(e), r["exit"],
                                                      ": a regression" if e.get("keep") else "")
                         for e, r in _run(ctx.environ, home, L, st, c["repo"], c["worktree"], tree,
                                          "close", ctx.remaining) if not r["met"]]
            findings += _ratchets(ctx.environ, home, L, st, c, tree, ctx.remaining)
    except OutOfTime:
        return Decision(), ("janus: closing needs more time than one call allows; what ran is "
                            "kept. Run `janus close {}` again to resume.\n".format(st["feature"]))
    table = trace(home, L, L.view().state)
    store.write_json(home.feature(st["slug"]).dir / TRACE_FILE, "trace", {"requirements": table})
    if machine.last_slice(st):
        findings += ["{} is untested: {}".format(r, v["how"]) for r, v in sorted(table.items())
                     if v["status"] == UNTESTED]
    L.transact(lambda s: machine.closed(s, findings=findings))
    return Decision(), requests.outcome(L, "janus: slice {} closed: {}".format(
        st["slice"], "; ".join(findings)[:600] or "nothing remains"))


def on_appended(L, envelopes):
    """Ledger observer (registered by the hook package): a repo's commit is recorded, so
    its rows of the delta land in its map."""
    for e in envelopes:
        if e["ev"] == "ship_committed" and L.fp.slug != "workspace":
            repo = e["data"]["repo"]
            land_delta(L.fp.home, L.view().state, repo, workspace.repo_paths(L.fp.home)[repo],
                       e["data"]["commit"])


def land_delta(home, st, repo, checkout, commit):
    """23.1: a repo shipped; its rows of the feature's delta join the repo's map, their
    surface cited by blob from the committed tree. A name the tree does not define is
    left out of the row's surface, never guessed."""
    delta = [d for d in tasks_mod.delta(home, st) if d.get("repo") == repo]
    if not delta:
        return
    rows = {r["concept"]: r for r in owners.apply_delta(knowledge.read_map(home, repo), delta)}

    def exists(path):
        return gitx.blob_at(checkout, commit, path) is not None

    def defines(path, name):
        try:
            text = gitx.run(["show", f"{commit}:{path}"], checkout)
        except gitx.GitError:
            return None
        return gitx.blob_at(checkout, commit, path) if owners.defines(path, text, name) else None
    landed = []
    for d in delta:
        row = rows[d["concept"]]
        files = [p for p in row.get("paths") or [] if not p.endswith("/") and exists(p)]
        surface = [s if isinstance(s, dict) else {"name": s, "path": next(
            (p for p in files if defines(p, s)), files[0] if files else "")}
            for s in row.get("surface") or []]
        stamped, _ = owners.stamped([dict(row, surface=surface)], defines, exists)
        landed += stamped
    knowledge.write_map(home, repo, owners.merge(knowledge.read_map(home, repo), landed))
