"""Zero footprint (spec 3, N4) made testable: the full inventory of a main checkout
and the differences spec 3 does not allow.

Two forms of the file listing:
- exact (the replay harness): every path outside .git with its content hash;
- compact (the doctor's baseline, local/footprint/<repo>.json, recorded by the
  hook when the repo is registered): one digest per directory group (the first
  two path components) over each entry's kind, mode, size and mtime. Nothing is
  read but directory entries and lstat, so an ignored node_modules costs a walk,
  not a read, and the baseline stays small. A difference names the group.

Only regular files and symlinks are recorded as such; FIFOs, sockets and devices
are recorded by kind and never opened. A deadline bounds the walk (Inventory
TimeUp), so a doctor run or a registration hook cannot run past its time box.

Allowed (spec 3 point 2): local branches matching the repo's branch pattern, the
one remote-tracking ref of the default branch moved by janus's fetch, and added
worktree registrations. Everything else must be identical.
"""
import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path

GIT_PATHS = ("config", "info/exclude", "hooks", "FETCH_HEAD", "HEAD", "worktrees")
REGISTER_BUDGET_S = 6.0  # inside PostToolUse's 15 s hook (7.1)


class TimeUp(Exception):
    """The walk did not finish before its deadline."""


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _hash_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _entry(p, st, exact):
    if stat.S_ISLNK(st.st_mode):
        return "link:" + os.readlink(p)
    if stat.S_ISREG(st.st_mode):
        x = "x" if st.st_mode & 0o111 else "f"
        if exact:
            return "%s:%s" % (x, _hash_file(p))
        return "%s:%d:%d" % (x, st.st_size, st.st_mtime_ns)
    return "special:%o" % stat.S_IFMT(st.st_mode)  # never opened


def tree(top, *, exact=True, deadline=None):
    """{path: entry} (exact) or {group: digest} (compact) for everything under `top`
    outside the top-level .git (a directory, or a file in a linked work tree)."""
    flat = {}
    for dirpath, dirnames, filenames in os.walk(top):
        if deadline is not None and time.monotonic() > deadline:
            raise TimeUp(top)
        rel_dir = os.path.relpath(dirpath, top)
        if rel_dir == ".":
            dirnames[:] = [d for d in dirnames if d != ".git"]
            filenames = [f for f in filenames if f != ".git"]
        for d in list(dirnames):
            p = os.path.join(dirpath, d)
            if os.path.islink(p):  # do not follow; record as a link
                dirnames.remove(d)
                filenames.append(d)
            elif not os.listdir(p):
                flat[os.path.normpath(os.path.join(rel_dir, d)) + "/"] = "dir"
        for f in filenames:
            p = os.path.join(dirpath, f)
            try:
                st = os.lstat(p)
            except FileNotFoundError:
                continue
            flat[os.path.normpath(os.path.join(rel_dir, f))] = _entry(p, st, exact)
    if exact:
        return flat
    groups = {}
    for path in sorted(flat):
        key = "/".join(path.split("/")[:2])
        groups.setdefault(key, []).append("%s\0%s" % (path, flat[path]))
    return {k: _digest("\n".join(v).encode("utf-8", "surrogateescape")) for k, v in groups.items()}


def _file_or_none(p):
    try:
        return _digest(Path(p).read_bytes())
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None


def _janus_git(cwd, *args):
    from janus import gitx
    return gitx.run(list(args), cwd)


def is_repo(path, git=None):
    """A git work tree (its .git may be a file, in a linked work tree)."""
    git = git or _janus_git
    try:
        return bool(path) and os.path.isdir(path) and \
            git(Path(path), "rev-parse", "--is-inside-work-tree").strip() == "true"
    except Exception:
        return False


def inventory(checkout, git=None, *, exact=True, deadline=None):
    """git(cwd, *args) -> stdout; janus's isolated git by default."""
    git = git or _janus_git
    c = Path(checkout)
    args = ["rev-parse"]
    for g in GIT_PATHS:
        args += ["--git-path", g]
    where = dict(zip(GIT_PATHS, (c / p for p in git(c, *args).splitlines())))
    refs = {}
    for line in git(c, "for-each-ref", "--format=%(refname) %(objectname) %(symref)").splitlines():
        name, obj, *sym = line.split(" ")
        refs[name] = (sym[0] if sym and sym[0] else obj)
    hooks = where["hooks"]
    try:
        head = where["HEAD"].read_text().strip()
    except OSError:
        head = None
    return {
        "files": tree(c, exact=exact, deadline=deadline),
        "config": _file_or_none(where["config"]),
        "exclude": _file_or_none(where["info/exclude"]),
        "hooks": tree(hooks) if hooks.is_dir() else {},
        "fetch_head": _file_or_none(where["FETCH_HEAD"]),
        "head": head,
        "index": _digest(git(c, "ls-files", "--stage").encode()),
        "refs": refs,
        "worktrees": sorted(p.name for p in where["worktrees"].iterdir())
        if where["worktrees"].is_dir() else [],
    }


def pattern_regex(pattern):
    """'feature/{slug}' -> ^feature/[a-z0-9][a-z0-9._-]*$"""
    parts = pattern.split("{slug}")
    return re.compile("^" + "[a-z0-9][a-z0-9._-]*".join(re.escape(p) for p in parts) + "$")


def violations(before, after, *, branch_pattern, remote_name, default_branch, in_place=(),
               allow_index=False):
    """What changed in a main checkout that spec 3 does not allow. `in_place`: the
    paths an in-place feature owns there (17.2, the footprint exception); the
    index may change with them when janus commits them."""
    out = []
    fb, fa = before["files"], after["files"]
    allowed = set(in_place)
    for p in sorted(set(fb) | set(fa)):
        if p in allowed:
            continue
        if fb.get(p) != fa.get(p):
            kind = "added" if p not in fb else "removed" if p not in fa else "changed"
            out.append("path %s %s" % (p, kind))
    for key in ("config", "exclude", "fetch_head", "head", "index"):
        if key == "index" and allowed and allow_index:  # only after janus's own commit
            continue
        if before[key] != after[key]:
            out.append("%s changed" % key)
    if before["hooks"] != after["hooks"]:
        out.append("hooks changed")
    allowed_branch = pattern_regex(branch_pattern)
    tracking = "refs/remotes/%s/%s" % (remote_name, default_branch)
    rb, ra = before["refs"], after["refs"]
    for ref in sorted(set(rb) | set(ra)):
        if rb.get(ref) == ra.get(ref) or ref == tracking and ref in rb and ref in ra:
            continue
        if ref.startswith("refs/heads/") and allowed_branch.match(ref[len("refs/heads/"):]):
            continue
        kind = "created" if ref not in rb else "deleted" if ref not in ra else "moved"
        out.append("ref %s %s" % (ref, kind))
    gone = set(before["worktrees"]) - set(after["worktrees"])
    if gone:
        out.append("worktree registrations removed: %s" % ", ".join(sorted(gone)))
    return out


# --- the doctor's baseline ------------------------------------------------------------

def baseline_path(home, repo):
    from janus import paths
    return home.local("footprint") / ("%s.json" % paths.check_name("repo", repo))


def record(home, repo, checkout, *, deadline=None):
    """Write the compact baseline for one main checkout. Returns True if written."""
    from janus import store
    try:
        inv = inventory(checkout, exact=False, deadline=deadline)
    except Exception:  # TimeUp, a git or OS error: no baseline, and the doctor says so
        return False
    store.write_text(baseline_path(home, repo), json.dumps(inv, sort_keys=True))
    return True


def record_registered(home, *, budget_s=REGISTER_BUDGET_S):
    """At registration, before janus first touches a repo (spec 18): the baseline of
    every registered main checkout that has none. A repo the time box cannot cover
    gets none, and the doctor says so."""
    from janus import store
    deadline = time.monotonic() + budget_s
    ws = store.read_json(home.workspace_json, "workspace") or {}
    local = (store.read_json(home.workspace_local_json, "workspace_local") or {}).get("repos", {})
    done = []
    for r in ws.get("repos", []):
        p = (local.get(r["id"]) or {}).get("path")
        if p and not baseline_path(home, r["id"]).exists() and \
                record(home, r["id"], p, deadline=deadline):
            done.append(r["id"])
    return done
