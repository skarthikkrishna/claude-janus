"""Reconciliation (spec 11, D9, D21, 17.1; P1-17).

Two halves. gather() reads git (through gitx) into a plain record: at order
release it is the baseline, at stop the observation. judge() is pure: it compares
the two and returns verdicts in precedence order, each mapped to its 6.3 park
reason (None: recorded and acknowledged on the next card, never parked).

Compared: the work tree's existence, branch and HEAD; its snapshot against the
last one (ownership, test lock); the feature's other work trees; the feature's
own branch refs, the remote-tracking refs named after them and the config keys
branch.<feature branch>.* and remote.* (D21); the main checkout's fingerprint.
Not compared, so never parked: the operator's commits on other branches, stash,
new branches and their config, an editor's config keys, anyone's fetches.
"""
import os
from dataclasses import dataclass, field

from janus import gitx

# verdict kind -> park reason (6.3); None = recorded only (D9)
PARK = {
    "worktree_missing": "worktree_missing",
    "default_branch": "default_branch",
    "in_place_moved": "in_place_moved",
    "head_moved": "head_moved",
    "outside_ownership": "outside_ownership",
    "test_edited": "test_edited",
    "foreign_change": "foreign_change",
    "pushed": "irreversible",
    "main_checkout_changed": None,
}
ORDER = list(PARK)


@dataclass(frozen=True)
class Verdict:
    kind: str
    detail: dict = field(default_factory=dict)

    @property
    def park(self):
        return PARK[self.kind]


# --- gathering (impure) -------------------------------------------------------------

def gather(*, checkout, worktree, branch, remotes, objdir, index, others=(),
           in_place=False):
    """A record of everything judge() compares, read from git now."""
    rec = {"exists": os.path.isdir(os.path.join(os.fspath(worktree), ".git")) or
           os.path.isfile(os.path.join(os.fspath(worktree), ".git")),
           "branch": None, "head": None, "tree": None,
           "refs": gitx.ref_digest(checkout, [branch], remotes),
           "others": {}, "main": None}
    if rec["exists"]:
        rec["branch"] = gitx.head_branch(worktree)
        rec["head"] = gitx.rev(worktree, "HEAD")
        rec["tree"] = gitx.snapshot(worktree, objdir, index)
    for o in others:  # (path, objdir, index) of the feature's other work trees
        p, od, ix = o
        rec["others"][os.fspath(p)] = gitx.snapshot(p, od, ix) if os.path.exists(p) else None
    if not in_place:
        rec["main"] = gitx.fingerprint(checkout)
    return rec


# --- judging (pure) ----------------------------------------------------------------

def _under(path, prefixes):
    for p in prefixes:
        p = p.rstrip("/")
        if p in (".", "") or path == p or path.startswith(p + "/"):
            return True
    return False


def judge(base, now, *, base_commit, branch, default_branch, remotes, diff,
          owns=(".",), new=(), test_lock=(), reopened=(), mode="worktree",
          ship_record="none"):
    """Verdicts, most important first. `diff` is [(status, path)] between the
    baseline snapshot and the current one (gitx.diff_names)."""
    out = []
    if not now["exists"]:
        return [Verdict("worktree_missing")]
    if now["branch"] is None or now["branch"] == default_branch:
        out.append(Verdict("default_branch", {"branch": now["branch"]}))  # takes precedence (17.1)
    elif mode == "in_place" and (now["branch"] != branch or now["head"] != base_commit):
        out.append(Verdict("in_place_moved", {"branch": now["branch"], "head": now["head"],
                                              "base": base_commit}))
    elif now["head"] != base_commit:
        out.append(Verdict("head_moved", {"head": now["head"], "base": base_commit}))

    # a `new` path is the task's own whatever its status: a retry edits the file an
    # earlier attempt created (live P6-07); design validation keeps `new` paths absent
    # from the base
    outside = [p for s, p in diff if not (_under(p, owns) or _under(p, new))]
    if outside:
        out.append(Verdict("outside_ownership", {"paths": sorted(outside)}))
    locked = [p for _, p in diff if p in set(test_lock) and p not in set(reopened)]
    if locked:
        out.append(Verdict("test_edited", {"paths": sorted(locked)}))

    br, rr = base["refs"], now["refs"]
    tracking = ["refs/remotes/%s/%s" % (r, branch) for r in remotes]
    watch_push = mode == "worktree" and ship_record == "none"
    pushed = [t for t in tracking if rr["refs"].get(t) != br["refs"].get(t) and rr["refs"].get(t)]
    upstream = rr.get("upstream", {}).get(branch) and not br.get("upstream", {}).get(branch)
    if watch_push and (pushed or upstream):
        out.append(Verdict("pushed", {"refs": pushed, "upstream": bool(upstream)}))
    foreign = []
    own_ref = "refs/heads/%s" % branch
    for name in set(br["refs"]) | set(rr["refs"]):
        if name in tracking or (name == own_ref and (mode == "in_place" or any(
                v.kind == "head_moved" for v in out))):
            continue
        if br["refs"].get(name) != rr["refs"].get(name):
            foreign.append(name)
    if br["config"] != rr["config"] and not (watch_push and upstream) and mode != "in_place":
        foreign.append("config: branch.%s.* or remote.*" % branch)
    for p, t in now["others"].items():
        if base["others"].get(p) != t:
            foreign.append("work tree " + p)
    if foreign:
        out.append(Verdict("foreign_change", {"what": sorted(foreign)}))

    if mode == "worktree" and base.get("main") and now.get("main"):
        bm, nm = base["main"], now["main"]
        if (bm["head"], bm["index"], bm["status"]) != (nm["head"], nm["index"], nm["status"]):
            changed = sorted(set(nm["status_paths"]) ^ set(bm["status_paths"]))
            out.append(Verdict("main_checkout_changed",
                               {"paths": changed, "head_moved": bm["head"] != nm["head"]}))
    return sorted(out, key=lambda v: ORDER.index(v.kind))


def parks(verdicts):
    """The first verdict that parks, or None."""
    return next((v for v in verdicts if v.park), None)
