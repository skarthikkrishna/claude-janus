"""Compatibility obligations (spec 14, plan 4.11; P6-04).

- predict(): at design ingest, a task whose `owns` covers files with exported surface,
  in a repo whose fan-out is known above zero or unknown, or which is a provider or has
  external consumers, is predicted to carry an obligation. The plan card lists them;
  approving it acknowledges them with the migration note staged by `set note:`.
- arm(): in the stop pipeline, the task's real surface diff (base to work tree).
  Breaking changes inside acknowledged files pass and are recorded; anything beyond
  parks `obligation_armed`.
- discharge, per (repo, slice) at converge, in the order of spec 14: an ecosystem
  compatibility checker the repo runs as an approved check (checks.is_checker); otherwise
  `git grep` of each changed exported name in each consumer at its base (discharge);
  otherwise the operator's consumer build, approved as a check whose id starts
  `consumer` (checks.discharge_checks). Zero hits discharges; hits are listed. Unknown
  fan-out or external consumers are never discharged by search.
"""
from janus import checks, gitx, graph, planning, slices, surface, workspace


def run_discharge_checks(L, home, repo, ids, worktree, *, tree, environ):
    """Run each check (recorded, phase `discharge`). Returns [failed ids]."""
    failed = []
    for cid in ids:
        try:
            ev = checks.run_recorded(L, home, repo, cid, worktree, tree=tree, environ=environ,
                                     phase="discharge")
            if ev["timed_out"] or ev["exit"] != 0:
                failed.append(cid)
        except checks.CheckError:
            failed.append(cid)
    return failed


def discharge_slice(L, home, st, ctx, names, environ):
    """(hits, by) for this slice's changed names, in the order of spec 14. hits is {}
    when discharged, {consumer: [lines]} when names are still used, None when nothing
    could vouch either way (unknown fan-out, external consumers, unsearchable names)."""
    repo, tree = st["repo"], st.get("last_tree")
    ids, builds = checks.discharge_checks(home, repo)
    if ids:
        failed = run_discharge_checks(L, home, repo, ids, ctx["worktree"], tree=tree,
                                      environ=environ)
        if not failed:
            return {}, "check: " + ", ".join(ids)
        return {"(compatibility check)": ["%s failed" % c for c in failed]}, \
            "check: " + ", ".join(ids)
    try:
        hits = discharge(home, st, repo, names)
    except (gitx.GitError, LookupError, OSError):  # nothing could vouch: listed as unknown
        hits = None
    if hits == {}:
        return hits, "search"
    if builds:
        failed = run_discharge_checks(L, home, repo, builds, ctx["worktree"], tree=tree,
                                      environ=environ)
        if not failed:
            return {}, "consumer build: " + ", ".join(builds)
        hits = dict(hits or {}, **{"(consumer build)": ["%s failed" % c for c in failed]})
        return hits, "consumer build: " + ", ".join(builds)
    return hits, "search"


def exposure(home, repo):
    """(armed, fanout state, consumer repos) for a repo, from the base layer."""
    facts = graph.all_facts(home, [r["id"] for r in workspace.read(home).get("repos", [])])
    state, n = graph.fanout(facts, repo)
    consumers = sorted({c for c, p, _ in graph.edges(facts) if p == repo})
    rec = (workspace.repo(home, repo) or {})
    armed = state == graph.UNKNOWN or (n or 0) > 0 or bool(rec.get("external_consumers")) \
        or rec.get("role") == "provider"
    return armed, state, consumers


def predict(home, st, tasks, slice_repo):
    """[{task, repo, files, fanout, consumers}] for the plan card (14, prediction)."""
    out, cache = [], {}
    for t in tasks:
        repo = slice_repo.get(str(t.get("slice"))) or st.get("repo")
        if repo not in cache:
            try:
                checkout, commit = planning.base_commit(home, st, repo)
                cache[repo] = (checkout, commit, graph.tree(checkout, commit), exposure(home, repo))
            except (LookupError, gitx.GitError):
                cache[repo] = None
        c = cache[repo]
        if not c or not c[3][0]:
            continue
        checkout, commit, tree, (armed, state, consumers) = c
        files = []
        for path in sorted(tree):
            if any(slices.covers(o, path) for o in t.get("owns") or ()):
                try:
                    text = gitx.run(["cat-file", "blob", tree[path]], checkout)
                except gitx.GitError:
                    continue
                if surface.surface(path, text):
                    files.append(path)
        if files:
            out.append({"task": t["id"], "repo": repo, "files": files, "fanout": state,
                        "consumers": consumers})
    return out


def arm(home, st, ctx, base_tree, changed):
    """(breaking beyond what was acknowledged, breaking acknowledged) for the task's
    changed paths: {path: [names]} each."""
    armed, _, _ = exposure(home, ctx["repo"])
    if not armed:
        return {}, {}
    tid = (st.get("task") or {}).get("id")
    acked = set()
    for o in st.get("obligations") or []:
        if o.get("acknowledged") and o.get("repo") == ctx["repo"] and o.get("task") == tid:
            acked |= set(o.get("files") or [])
    env = {"GIT_OBJECT_DIRECTORY": str(ctx["objdir"]),
           "GIT_ALTERNATE_OBJECT_DIRECTORIES": gitx.common_dir(ctx["worktree"]) + "/objects"}
    beyond, inside = {}, {}
    for path in changed:
        old = new = None
        try:
            old = gitx.run(["cat-file", "-p", "%s:%s" % (base_tree, path)], ctx["worktree"],
                           extra_env=env, check=False)
        except gitx.GitError:
            old = None
        p = ctx["worktree"] / path
        try:
            new = p.read_text(encoding="utf-8") if p.exists() else ""
        except (OSError, UnicodeDecodeError):
            beyond[path] = ["(unreadable)"]  # fail closed
            continue
        so, sn = surface.surface(path, old or ""), surface.surface(path, new)
        if so is None and sn is None:
            continue
        names = surface.breaking(surface.diff(so, sn))
        if names:
            (inside if path in acked else beyond)[path] = names
    return beyond, inside


def discharge(home, st, repo, names):
    """{consumer: [hits]} by `git grep -w` of each changed name in each consumer at its
    base; `None` when search cannot discharge (unknown fan-out, external consumers)."""
    armed, state, consumers = exposure(home, repo)
    rec = (workspace.repo(home, repo) or {})
    if state == graph.UNKNOWN or rec.get("external_consumers"):
        return None
    out = {}
    words = set()
    for n in names:  # the identifier a consumer would mention
        kind, _, rest = n.partition(" ") if " " in n else ("", "", n)
        w = rest.split("(")[0]
        if kind in ("schema", "field"):
            w = w.split(".")[-1]
        if not w or "/" in w or " " in w or not w.replace("_", "").replace("-", "").isalnum():
            return None  # a name search cannot vouch for (an HTTP path, an operation)
        words.add(w)
    words = sorted(words)
    for c in consumers:
        try:
            checkout, commit = planning.base_commit(home, st, c)
        except LookupError:
            out[c] = ["(no base to search)"]
            continue
        hits = []
        for w in words:
            try:
                got = gitx.run(["grep", "-n", "-w", "-F", "-e", w, commit, "--"], checkout)
            except gitx.GitError as e:
                if e.exit == 1 and not isinstance(e, gitx.GitTimeout):  # no match
                    continue
                hits.append("(search failed: %s)" % w)
                continue
            hits += [h[len(commit) + 1:][:160] for h in got.splitlines()][:5]
        if hits:
            out[c] = hits[:20]
    return out
