"""The freshness gate (spec 13.3, 4.9): Phase 1's interface (P1-16), Phase 4's body (P4-12).

fresh(scope) is local: it reads refs and objects already on disk and never
fetches (the background fetcher, 13.5, keeps the base ref current). Before the
graph exists its scope is the feature's repos; it resolves each base ref and
work-tree snapshot, returns UNVERIFIED on any git error, and produces the stamp
{repo: {base, tree, fetched_at}}. The fetch age is reported, never a verdict by
itself. Phase 4 replaces the body behind the same interface.

recheck() runs inside the order-release transaction: a base ref the fetcher moved
in between does not refuse (the order is valid for the stamped sha); a work-tree
change does, because that is what the builder will read.
"""
from dataclasses import dataclass, field

from janus import fetch, gitx, paths, store

CURRENT, UNVERIFIED = "CURRENT", "UNVERIFIED"


@dataclass
class Verdict:
    verdict: str
    stamp: dict = field(default_factory=dict)
    reason: str = ""

    @property
    def ok(self):
        return self.verdict == CURRENT

    updates = None  # P4-12: per repo, ("none" | "targeted" | "full", paths), for tests and status


def _repo(home, repo):
    ws = store.read_json(home.workspace_json, "workspace") or {}
    loc = (store.read_json(home.workspace_local_json, "workspace_local") or {}).get("repos", {})
    r = next((x for x in ws.get("repos", []) if x["id"] == repo), None)
    path = (loc.get(repo) or {}).get("path")
    return r, path


def snapshot_tree(home, slug, repo, worktree):
    return gitx.snapshot(worktree, home.objects(repo), home.local("snap") / ("%s-%s.index" % (slug, repo)))


def _workdir(home, state, repo):
    from janus import provision
    return provision.workdir(home, state, repo)


def scope_of(state):
    return [state["repo"]] if state.get("repo") else []


def _declared(home):
    ws = store.read_json(home.workspace_json, "workspace") or {}
    return ws.get("declared_keys") or []


def _git_error(e):
    return "%s" % e


def update_base(home, rec, path, base, index, declared):
    """Bring a repo's base-layer facts to `base`: nothing when already there; the
    graph-relevant paths of diff-tree(old, base) when the old commit is an ancestor;
    the whole repo otherwise (a force-push, or new reader versions). Returns what was
    done, for the caller's record: ("none" | "targeted" | "full", paths)."""
    from janus import graph
    entry = index.get(rec["id"]) or {}
    old = entry.get("commit")
    same_readers = entry.get("extractor_versions") == graph.reader_versions()
    if old == base and same_readers:
        return "none", []
    previous = graph.read_facts(home, rec["id"])
    if old and same_readers and gitx.ok(["merge-base", "--is-ancestor", old, base], path):
        changed = [p for p in gitx.run(["diff-tree", "-r", "--name-only", "--no-commit-id",
                                        old, base], path).splitlines() if p]
        rel = [p for p in changed if graph.relevant(p)]
        facts = graph.extract(home, rec["id"], path, base, paths=rel, previous=previous,
                              remote=rec.get("remote"), declared=declared)
        how = ("targeted", rel)
    else:
        facts = graph.extract(home, rec["id"], path, base, remote=rec.get("remote"),
                              declared=declared)
        how = ("full", None)
    graph.index_repo(home, rec, path, base, facts=facts)
    index[rec["id"]] = {"commit": base, "extractor_versions": graph.reader_versions()}
    return how


def _overlay_path(home, slug, repo):
    return home.graph / "overlay" / slug / ("%s.json" % repo)


def update_overlay(home, slug, rec, path, anchor, tree, objdir, declared):
    """A feature work tree's facts: the anchor's (from the blob cache) plus the
    graph-relevant paths that differ between the anchor and the work tree's snapshot."""
    from janus import graph
    p = _overlay_path(home, slug, rec["id"])
    doc = store.read_json(p) if p.exists() else None
    if doc and doc.get("anchor") == anchor and doc.get("tree") == tree and \
            doc.get("versions") == graph.reader_versions():
        return "none", doc["facts"]
    env = {"GIT_OBJECT_DIRECTORY": str(objdir),
           "GIT_ALTERNATE_OBJECT_DIRECTORIES": gitx.common_dir(path) + "/objects"}
    at_anchor = graph.extract(home, rec["id"], path, anchor, remote=rec.get("remote"),
                              declared=declared, env=env)
    changed = [x for x in gitx.run(["diff-tree", "-r", "--name-only", anchor, tree], path,
                                   extra_env=env).splitlines() if x]
    rel = [x for x in changed if graph.relevant(x)]
    facts = graph.extract(home, rec["id"], path, tree, paths=rel, previous=at_anchor,
                          remote=rec.get("remote"), declared=declared, env=env)
    store.write_text(p, store.dumps({"anchor": anchor, "tree": tree, "versions": graph.reader_versions(),
                                     "facts": facts, "changed": rel}))
    return "targeted", facts


def fresh(home, state):
    """Verdict for the feature's scope: its repos plus their graph neighbours (13.3).
    Never a network call; any git error is UNVERIFIED, never a false CURRENT."""
    from janus import graph, workspace
    stamp, done = {}, {}
    declared = _declared(home)
    index = graph.read_index(home)
    ws = store.read_json(home.workspace_json, "workspace") or {}
    recs = {r["id"]: r for r in ws.get("repos", [])}
    own = scope_of(state)
    # first use (lazy bootstrap, 4.9): every registered repo gets its base layer once, so
    # neighbours can be found; later calls touch only the scope
    for repo in sorted(set(recs) - set(index)):
        r, path = _repo(home, repo)
        if r is None or not path:
            continue
        try:
            base = gitx.rev(path, workspace.base_ref(r))
            if base:
                update_base(home, r, path, base, index, declared)
        except gitx.GitError:
            continue  # a broken neighbour is caught below if it is in scope
    known = [r for r in recs if r in index]
    scope = own + [n for n in graph.neighbours(graph.all_facts(home, known), own) if n in recs]
    for repo in scope:
        r, path = _repo(home, repo)
        if r is None or not path:
            return Verdict(UNVERIFIED, stamp, "repo %s is not registered on this machine" % repo)
        ref = workspace.base_ref(r)
        try:
            base = gitx.rev(path, ref)
            if base is None:
                return Verdict(UNVERIFIED, stamp, "%s: base ref %s does not resolve" % (repo, ref))
            done[repo] = update_base(home, r, path, base, index, declared)
        except gitx.GitError as e:
            return Verdict(UNVERIFIED, stamp, "%s: %s" % (repo, _git_error(e)))
        tree, overlay = None, None
        if repo in own:
            wt = _workdir(home, state, repo)
            if (wt / ".git").exists():
                try:
                    tree = snapshot_tree(home, state["slug"], repo, wt)
                    anchor = ((state.get("bases") or {}).get(repo) or {}).get("commit")
                    if anchor:
                        overlay = update_overlay(home, state["slug"], r, path, anchor, tree,
                                                 home.objects(repo), declared)[0]
                except gitx.GitError as e:
                    return Verdict(UNVERIFIED, stamp, "%s work tree: %s" % (repo, _git_error(e)))
        stamp[repo] = {"base": base, "tree": tree,
                       "fetched_at": fetch.read_result(home, repo).get("last_ok")}
        if repo not in own:
            stamp[repo]["neighbour"] = True
    v = Verdict(CURRENT, stamp)
    v.updates = {k: list(d) for k, d in done.items()}
    return v


def recheck(home, state, stamp):
    """Inside the release transaction: None if the stamp still holds, else why not."""
    for repo, s in stamp.items():
        if s.get("tree") is None:
            continue
        wt = _workdir(home, state, repo)
        try:
            now = snapshot_tree(home, state["slug"], repo, wt)
        except gitx.GitError as e:
            return "%s work tree: %s" % (repo, e)
        if now != s["tree"]:
            return "the %s work tree changed after the freshness check" % repo
    return None
