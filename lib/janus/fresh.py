"""The freshness gate, Phase 1 body (spec 13.3, 4.9; P1-16).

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


def fresh(home, state):
    """Verdict for the feature's scope. Never a network call."""
    from janus import workspace
    stamp = {}
    for repo in scope_of(state):
        r, path = _repo(home, repo)
        if r is None or not path:
            return Verdict(UNVERIFIED, stamp, "repo %s is not registered on this machine" % repo)
        ref = workspace.base_ref(r)
        try:
            base = gitx.rev(path, ref)
        except gitx.GitError as e:
            return Verdict(UNVERIFIED, stamp, "%s: %s" % (repo, e))
        if base is None:
            return Verdict(UNVERIFIED, stamp, "%s: base ref %s does not resolve" % (repo, ref))
        tree = None
        wt = _workdir(home, state, repo)
        if (wt / ".git").exists():
            try:
                tree = snapshot_tree(home, state["slug"], repo, wt)
            except gitx.GitError as e:
                return Verdict(UNVERIFIED, stamp, "%s work tree: %s" % (repo, e))
        stamp[repo] = {"base": base, "tree": tree,
                       "fetched_at": fetch.read_result(home, repo).get("last_ok")}
    return Verdict(CURRENT, stamp)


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
