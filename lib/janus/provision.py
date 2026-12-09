"""Worktree creation and the provisioning recipe (spec 17.3 step 2 and 4; P1-15).

provision() is the slow part of `janus prepare` for one repo in worktree mode
(the request verb itself, with the fetch wait point, is prepare.py).
Every step is idempotent and leaves a ledger event, so a killed run resumes:

1. `git worktree add --no-track -b <branch> <state home>/wt/<slug>/<repo> <base>`
   unless that work tree already exists on that branch.
2. Copy the approved ignored files from the main checkout (each must be a
   relative path, a regular file inside the checkout, and ignored by git).
3. Run the approved `setup` check.
4. If the repo sets core.hooksPath, it must now resolve to an existing directory
   in the work tree (the recipe may recreate it); if not, `Approve and commit` is
   withheld for this repo. Then the repo's first check, once.
5. Each ratchet's baseline, then the acceptance checks on the pristine tree (23.4, 23.5).
Any failure parks env_blocked with the excerpt on the card.

Steps 3 to 5 are timed (Steps): one that does not fit in the hook's time left, or any
step after PROGRESS_S, ends the call with a progress line, and the next `janus prepare`
goes on from there.
"""
import os
from pathlib import Path
import shutil
import time

from janus import checks, closing, gitx, ledger, machine, store, workspace


class ProvisionError(Exception):
    pass


PROGRESS_S = 90  # after this long, a call reports what it did and the next call goes on


class Steps:
    """The slow steps of one `janus prepare` call, timed. A step that does not fit in
    `remaining()`, or any step once PROGRESS_S has passed, raises checks.OutOfTime and
    is remembered as `next`, with how long its check took last time."""

    def __init__(self, L, repo, remaining):
        self.L, self.repo, self.remaining = L, repo, remaining
        self.done, self.next, self.started = [], None, time.monotonic()

    def run(self, name, seconds, fn, cid=None):
        try:
            if self.done and time.monotonic() - self.started > PROGRESS_S:
                raise checks.OutOfTime(name)
            checks.need(self.remaining, seconds, name)
        except checks.OutOfTime:
            self.next = (name, checks.last_duration(self.L, self.repo, cid) if cid else None)
            raise
        t = time.monotonic()
        try:
            fn()
        except checks.OutOfTime:  # the step itself ran out (the acceptance checks, one by one)
            self.next = (name, None)
            raise
        self.done.append(f"{name} {round(time.monotonic() - t)}s")

    def text(self):
        name, about = self.next or ("the rest", None)
        est = f" (about {round(about)}s last time)" if about else ""
        return "janus: preparing {}: done {}; still to do: {}{}".format(
            self.repo, ", ".join(self.done) or "nothing new in this call", name, est)


def branch_for(home, repo, slug):
    r = workspace.repo(home, repo)
    if r is None:
        raise ProvisionError(f"repo {repo} is not registered")
    return workspace.branch_name(r, slug), r


def checkout_of(home, repo):
    p = workspace.repo_paths(home).get(repo)
    if not p or not gitx.is_checkout(p):
        raise ProvisionError(f"repo {repo} has no checkout on this machine")
    return p


def in_place(state):
    return (state or {}).get("mode") == "in_place"


def workdir(home, state, repo=None):
    """The work tree janus writes in: the main checkout in place (17.2), else the
    feature's worktree under the state home."""
    repo = repo or state["repo"]
    if in_place(state):
        return Path(checkout_of(home, repo))
    return home.worktree(state["slug"], repo)


def in_place_eligible(home, repo):
    """17.2: (branch, None) when in place may be offered for `repo`, else (None, why).
    The checkout passes 17.1, its branch is not checked out by a janus worktree, it
    is clean (ignored files aside), no other open feature is in place there, and the
    base ref is known."""
    try:
        checkout = checkout_of(home, repo)
    except ProvisionError as e:
        return None, str(e)
    r = workspace.repo(home, repo)
    if r is None:
        return None, "not registered"
    branch = gitx.head_branch(checkout)
    if branch is None or branch == r.get("default_branch"):
        return None, "the checkout is on the default branch or detached"
    wt_root = os.fspath(home.worktrees_dir)
    listed = gitx.run(["worktree", "list", "--porcelain"], checkout).split("\n\n")
    for block in listed:
        if block.startswith("worktree " + wt_root) and ("branch refs/heads/" + branch) in block:
            return None, f"a janus worktree has {branch} checked out"
    if gitx.run(["status", "--porcelain"], checkout).strip():
        return None, "uncommitted"
    if not gitx.rev(checkout, workspace.base_ref(r)):
        return None, "the base ref is not known"
    fdir = home.features_dir
    for f in (fdir.glob("*/feature.json") if fdir.is_dir() else ()):
        doc = store.read_json(f) or {}
        rec = (doc.get("repos") or {}).get(repo) or {}
        if rec.get("mode") == "in_place" and not doc.get("closed"):
            st = machine.feature_ledger(home, f.parent.name).view().state
            if st["stage"] not in machine.TERMINAL:
                return None, f"feature {f.parent.name} is already in place there"
    return branch, None


def _copy_files(checkout, wt, names):
    copied = []
    for rel in names:
        why = checks.recipe_file_problem(checkout, rel)
        if why:
            raise ProvisionError(why)
        dst = os.path.join(wt, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(checkout, rel), dst)
        copied.append(rel)
    return copied


def hooks_path_ok(checkout, wt):
    """(ok, reason). 17.3: core.hooksPath must resolve to an existing directory in
    the work tree (husky points it at a generated, ignored directory)."""
    hp = gitx.config_get(checkout, "core.hooksPath")
    if not hp:
        return True, None
    resolved = hp if os.path.isabs(hp) else os.path.join(wt, hp)
    if os.path.isdir(resolved):
        return True, None
    return False, f"core.hooksPath {hp} does not exist in the work tree; the recipe must " \
                  "recreate it"


def provision(environ, home, L, repo, base_commit, *, fetched_at=None, remaining=None):
    """Bring the repo's work tree up for the feature in L, within the hook's
    `remaining()` time. Returns None when it ended in a transition (prepared, or a
    park), else the progress line of a call that stopped early."""
    st = L.view().state
    steps = Steps(L, repo, remaining)
    try:
        if in_place(st):
            where, tree = _in_place_tree(environ, home, L, repo, st, steps)
        else:
            where, tree = _worktree_tree(environ, home, L, repo, st, base_commit, fetched_at, steps)
        _baselines(environ, home, L, repo, where, tree, st["slug"], steps)
        _prepared(environ, home, L, repo, where, tree, steps)
    except (ProvisionError, checks.CheckError, gitx.GitError) as e:
        _blocked(L, repo, str(e))
    except checks.OutOfTime:
        return steps.text()
    return None


def _worktree_tree(environ, home, L, repo, st, base_commit, fetched_at, steps):
    """The work tree on the feature branch at the base, the recipe and the first check
    run in it. Returns (work tree, its tree)."""
    slug = st["slug"]
    branch, _ = branch_for(home, repo, slug)
    checkout = checkout_of(home, repo)
    wt = home.worktree(slug, repo)
    if repo not in st.get("bases", {}):
        L.transact(lambda s: ledger.event("base_taken", {"repo": repo, "mode": "worktree",
                                                         "commit": base_commit,
                                                         "fetched_at": fetched_at}))
    if gitx.is_work_tree(wt):
        if gitx.head_branch(wt) != branch:
            raise ProvisionError(f"work tree {wt} is not on {branch}")
    else:
        if gitx.rev(checkout, "refs/heads/" + branch):
            raise ProvisionError(f"branch {branch} already exists in {repo}; pick another slug or "
                                 "remove it")
        gitx.worktree_add(checkout, wt, branch, base_commit)
    rec = checks.approved(home, repo)
    _copy_files(checkout, wt, rec.get("copy", []))
    tree = gitx.rev(wt, "HEAD^{tree}")
    for cid, phase in (("setup", "setup"), ((checks.first_check(rec) or {}).get("id"), "first")):
        if phase == "first":  # after setup: the recipe may recreate the hooks directory
            ok, why = hooks_path_ok(checkout, wt)
            if not ok and not any(d["data"].get("field") == "commit_withheld"
                                  for d in L.events() if d["ev"] == "value_set"):
                L.transact(lambda s, why=why: ledger.event(
                    "value_set", {"field": "commit_withheld", "repo": repo, "why": why}))
        check = next((c for c in rec["checks"] if c["id"] == cid), None)
        if check:
            _recipe_step(environ, home, L, repo, check, wt, tree, phase, "the new work tree", steps)
    return wt, tree


def _recipe_step(environ, home, L, repo, check, where, tree, phase, name, steps):
    """One check of the recipe, timed; skipped when it already passed on `tree` (a
    resumed call)."""
    if not any(r["repo"] == repo and r["id"] == check["id"] and r["exit"] == 0 and r["tree"] == tree
               for r in L.view().state.get("checks_run", [])):
        steps.run(check["id"], checks.budget_s(check), lambda: _prove(
            environ, home, L, repo, check["id"], where, tree, phase, name), check["id"])


def _baselines(environ, home, L, repo, where, tree, slug, steps):
    """23.4: what the repo's ratchets find on the pristine tree is the feature's baseline."""
    for c in checks.baselines_due(home, repo, slug):
        steps.run(f"{c['id']} baseline", checks.budget_s(c), lambda c=c: checks.take_baseline(
            L, home, repo, c, where, tree=tree, environ=environ, feature=slug), c["id"])


def move_to_worktree(environ, home, L, st, tree):
    """17.1 `Move the work to a worktree`: an in-place feature whose checkout ended up on
    the default branch goes on in a new work tree on the feature branch pattern, at its
    in-place base, holding `tree` (the last snapshot). The checkout is left as it is.
    Returns (work tree, branch, setup problem or None); raises ProvisionError."""
    repo, slug = st["repo"], st["slug"]
    checkout = checkout_of(home, repo)
    base = st["bases"][repo]["commit"]
    branch, _ = branch_for(home, repo, slug)
    wt = home.worktree(slug, repo)
    if gitx.is_work_tree(wt):
        raise ProvisionError(f"work tree {wt} already exists")
    if gitx.rev(checkout, "refs/heads/" + branch):
        raise ProvisionError(f"branch {branch} already exists in {repo}")
    gitx.worktree_add(checkout, wt, branch, base)
    rec = checks.approved(home, repo)
    _copy_files(checkout, wt, rec.get("copy", []))
    problem = None
    if any(c["id"] == "setup" for c in rec["checks"]):  # the recipe; in place had none
        try:
            _prove(environ, home, L, repo, "setup", wt, gitx.rev(wt, "HEAD^{tree}"), "setup",
                   "the new work tree")
        except (ProvisionError, checks.CheckError) as e:
            problem = str(e)
    gitx.rollback(wt, home.objects(repo), home.snapshot_index(slug, repo), tree)
    return wt, branch, problem


def _prove(environ, home, L, repo, cid, where, tree, phase, name):
    """Run one check of the recipe; a failure is a ProvisionError carrying its excerpt."""
    ev = checks.run_recorded(L, home, repo, cid, where, tree=tree, environ=environ, phase=phase)
    if ev["exit"] != 0 or ev["timed_out"]:
        raise ProvisionError(f"{cid} failed in {name}:\n{checks.excerpt(ev)}")


def _blocked(L, repo, text):
    return L.transact(lambda s: machine.prepared(s, repo=repo, ok=False, reason="env_blocked",
                                                 detail={"text": text}))


def _prepared(environ, home, L, repo, where, tree, steps):
    """The tree is ready. Last, on the pristine tree, the acceptance checks: one that is
    wrong there sends the design back before anything is built (23.5)."""
    wrong = []
    steps.run("acceptance checks", 0, lambda: wrong.extend(
        closing.guard(environ, home, L, repo, where, tree, steps.remaining)))
    if wrong:
        return L.transact(lambda s: machine.acceptance_vacuous(s, repo=repo, checks=wrong))
    if L.view().state.get("reguard"):
        L.transact(lambda s: ledger.event("value_set", {"field": "reguard", "value": False}))
    ids = [c["id"] for c in checks.runnable(home, repo)]
    return L.transact(lambda s: machine.prepared(s, repo=repo, ok=True, check_ids=ids))


def _in_place_tree(environ, home, L, repo, st, steps):
    """17.2: no worktree and no recipe. The base is the operator's branch HEAD now;
    the checks run in the checkout, clean at this point. The first check proves the
    environment. Returns (the checkout, its tree)."""
    checkout = checkout_of(home, repo)
    branch = gitx.head_branch(checkout)
    if branch is None or branch != st.get("in_place_branch"):
        raise ProvisionError("the checkout is on {}, not {}".format(branch, st.get("in_place_branch")))
    head = gitx.rev(checkout, "HEAD")
    if repo not in st.get("bases", {}):
        L.transact(lambda s: ledger.event("base_taken", {"repo": repo, "mode": "in_place",
                                                         "commit": head, "branch": branch}))
    tree = gitx.rev(checkout, "HEAD^{tree}")
    first = checks.first_check(checks.approved(home, repo))
    if first:
        _recipe_step(environ, home, L, repo, first, checkout, tree, "first", "your checkout", steps)
    return checkout, tree
