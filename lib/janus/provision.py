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
Any failure parks env_blocked with the excerpt on the card.
"""
import os
import shutil

from janus import checks, gitx, ledger, machine, paths, store


class ProvisionError(Exception):
    pass


def branch_for(home, repo, slug):
    ws = store.read_json(home.workspace_json, "workspace") or {}
    r = next((x for x in ws.get("repos", []) if x["id"] == repo), None)
    if r is None:
        raise ProvisionError("repo %s is not registered" % repo)
    return (r.get("branch_pattern") or "feature/{slug}").replace("{slug}", slug), r


def checkout_of(home, repo):
    loc = store.read_json(home.workspace_local_json, "workspace_local") or {}
    p = ((loc.get("repos") or {}).get(repo) or {}).get("path")
    if not p or not os.path.isdir(os.path.join(p, ".git")):
        raise ProvisionError("repo %s has no checkout on this machine" % repo)
    return p


def _copy_files(checkout, wt, names):
    copied = []
    for rel in names:
        if os.path.isabs(rel) or ".." in rel.replace("\\", "/").split("/"):
            raise ProvisionError("recipe copy %r must be a relative path inside the checkout" % rel)
        src = os.path.join(checkout, rel)
        if os.path.islink(src) or not os.path.isfile(src) or not paths.is_within(src, checkout):
            raise ProvisionError("recipe copy %r is not a regular file in the checkout" % rel)
        if not gitx.ok(["check-ignore", "-q", "--", rel], checkout):
            raise ProvisionError("recipe copy %r is not ignored by git; tracked files come "
                                 "with the work tree" % rel)
        dst = os.path.join(wt, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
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
    return False, "core.hooksPath %s does not exist in the work tree; the recipe must " \
                  "recreate it" % hp


def provision(environ, home, L, repo, base_commit, *, fetched_at=None):
    """Bring the repo's work tree up for the feature in L. Returns the ledger
    events appended by the final transition (prepared, or a park)."""
    st = L.view().state
    slug = st["slug"]
    try:
        branch, _ = branch_for(home, repo, slug)
        checkout = checkout_of(home, repo)
        wt = home.worktree(slug, repo)
        if repo not in st.get("bases", {}):
            L.transact(lambda s: ledger.event("base_taken", {"repo": repo, "mode": "worktree",
                                                             "commit": base_commit,
                                                             "fetched_at": fetched_at}))
        if (wt / ".git").exists():
            if gitx.head_branch(wt) != branch:
                raise ProvisionError("work tree %s is not on %s" % (wt, branch))
        else:
            if gitx.rev(checkout, "refs/heads/" + branch):
                raise ProvisionError("branch %s already exists in %s; pick another slug or "
                                     "remove it" % (branch, repo))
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
            if not cid or not any(c["id"] == cid for c in rec["checks"]):
                continue
            done = [r for r in L.view().state.get("checks_run", [])
                    if r["repo"] == repo and r["id"] == cid and r["exit"] == 0 and r["tree"] == tree]
            if done:
                continue  # resumed run: this step already passed on this tree
            ev = checks.run(home, repo, cid, wt, tree=tree, environ=environ)
            data = {k: ev[k] for k in ("repo", "id", "exit", "timed_out", "duration_s", "tree",
                                       "log_hash")}
            data["phase"] = phase
            L.transact(lambda s, data=data: ledger.event("check_run", data))
            if ev["exit"] != 0 or ev["timed_out"]:
                excerpt = checks.excerpt(ev)
                return L.transact(lambda s: machine.prepared(
                    s, repo=repo, ok=False, reason="env_blocked",
                    detail={"text": "%s failed in the new work tree:\n%s" % (cid, excerpt)}))
    except (ProvisionError, checks.CheckError, gitx.GitError) as e:
        msg = str(e)
        return L.transact(lambda s: machine.prepared(s, repo=repo, ok=False, reason="env_blocked",
                                                     detail={"text": msg}))
    ids = [c["id"] for c in checks.approved(home, repo)["checks"] if c["id"] != "setup"]
    return L.transact(lambda s: machine.prepared(s, repo=repo, ok=True, check_ids=ids))
