"""Every git call (spec 4, 11, D15, D21). argv only, never a shell.

Each child runs through hostos.spawn: stdin closed, new session (no controlling
terminal), process group killed on timeout. Prompting is off in every form git
and ssh know. `--no-optional-locks` keeps read-only calls from refreshing a main
checkout's index.

Snapshots (11, D15) write objects only under the state home: GIT_OBJECT_DIRECTORY
is objects/<repo>/ with the repository's own store as an alternate, and the
index is a temp copy under local/ with assume-unchanged and skip-worktree bits
cleared, so those files are seen.
"""
import hashlib
import os
import re
import shutil
import sys

from janus import hostos

DEFAULT_TIMEOUT = 30
STRIP = ("GIT_ASKPASS", "SSH_ASKPASS", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
         "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR",
         "GIT_PREFIX", "GIT_NAMESPACE")


class GitError(Exception):
    def __init__(self, argv, exit_code, stderr):
        self.argv, self.exit, self.stderr = argv, exit_code, stderr
        first = (stderr.strip().splitlines() or [""])[0]
        super().__init__("git {}: exit {}: {}".format(" ".join(argv[1:4]), exit_code, first))


class GitTimeout(GitError):
    pass


class GitNotFound(GitError):
    pass


def child_env(base=None, *, ssh_command_set=False, extra=None):
    """The prompt-free environment of spec 4."""
    env = dict(os.environ if base is None else base)
    for k in STRIP:
        env.pop(k, None)
    env.update(GIT_TERMINAL_PROMPT="0", SSH_ASKPASS_REQUIRE="never", GCM_INTERACTIVE="never")
    if not ssh_command_set and "GIT_SSH_COMMAND" not in env:
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    if extra:
        env.update(extra)
    return env


def run(args, cwd, *, timeout=DEFAULT_TIMEOUT, extra_env=None, check=True, grace=5.0,
        base_env=None, ssh_command_set=False):
    """Run `git <args>` in cwd. Returns stdout as text; raises a typed GitError."""
    argv = ["git", "--no-optional-locks", "-c", "credential.interactive=false"] + list(args)
    r = _spawn(argv, cwd, child_env(base_env, ssh_command_set=ssh_command_set, extra=extra_env),
               timeout, grace)
    err = r.stderr.decode("utf-8", "replace")
    if r.timed_out:
        raise GitTimeout(argv, r.exit, f"timed out after {timeout}s")
    if check and r.exit != 0:
        raise GitError(argv, r.exit, err)
    return r.stdout.decode("utf-8", "surrogateescape")


def _spawn(argv, cwd, env, timeout, grace):
    """Every git process starts here (through the platform seam)."""
    try:
        return hostos.spawn(argv, cwd=os.fspath(cwd), env=env, timeout=timeout, grace=grace)
    except FileNotFoundError as e:
        raise GitNotFound(argv, None, str(e)) from None


def version_text():
    """`git --version` of the git on PATH."""
    return run(["--version"], os.getcwd(), timeout=10)


def ok(args, cwd, **kw):
    """True if git exits 0."""
    try:
        run(args, cwd, **kw)
        return True
    except GitTimeout:
        raise
    except GitError:
        return False


def detach_janus(module, args, *, environ=None):
    """Start `python3 -m janus.<module> <args>` detached (spec 4, 13.5): the hook
    that starts it returns at once. The child finds this janus via PYTHONPATH."""
    lib = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ if environ is None else environ)
    env["PYTHONPATH"] = lib + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return hostos.detach([sys.executable, "-m", "janus." + module] + list(args), env=env)


# --- small reads ----------------------------------------------------------------

def is_checkout(path):
    """A main checkout: `.git` is a directory (a linked work tree's is a file)."""
    return bool(path) and os.path.isdir(os.path.join(os.fspath(path), ".git"))


def is_work_tree(path):
    """A main checkout or a linked work tree (its `.git` is a directory or a file)."""
    return bool(path) and os.path.exists(os.path.join(os.fspath(path), ".git"))


def rev(cwd, name):
    """The object name of `name`, or None."""
    out = run(["rev-parse", "--verify", "--quiet", name + "^{object}"], cwd, check=False).strip()
    return out or None


def blob_at(cwd, commit, path):
    """The object name at `commit:path` (a blob, or a tree for a directory), or None."""
    out = run(["rev-parse", "--verify", "--quiet", f"{commit}:{path}"], cwd,
              check=False).strip()
    return out or None


def hash_file(cwd, path):
    """The blob sha a file in the work tree would have, or None if it is missing.
    Writes nothing (no -w)."""
    if not os.path.isfile(os.path.join(os.fspath(cwd), path)):
        return None
    return run(["hash-object", "--", path], cwd).strip()


def head_branch(cwd):
    """The checked-out branch name, or None when HEAD is detached."""
    out = run(["symbolic-ref", "--quiet", "--short", "HEAD"], cwd, check=False).strip()
    return out or None


def git_path(cwd, what):
    p = run(["rev-parse", "--git-path", what], cwd).strip()
    return os.path.normpath(os.path.join(os.fspath(cwd), p))


def common_dir(cwd):
    p = run(["rev-parse", "--git-common-dir"], cwd).strip()
    return os.path.normpath(os.path.join(os.fspath(cwd), p))


def config_get(cwd, key):
    out = run(["config", "--get", key], cwd, check=False).strip()
    return out or None


# --- snapshots (spec 11, D15) ----------------------------------------------------

def _object_env(cwd, objdir, index):
    os.makedirs(os.path.join(objdir, "info"), exist_ok=True)
    os.makedirs(os.path.join(objdir, "pack"), exist_ok=True)
    return {"GIT_INDEX_FILE": os.fspath(index), "GIT_OBJECT_DIRECTORY": os.fspath(objdir),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": os.path.join(common_dir(cwd), "objects")}


def snapshot(worktree, objdir, index):
    """Tree hash of the work tree as it is now, ignored files excluded.

    Nothing is written into the repository: objects go to `objdir`, the index is
    janus's own file `index`. It is seeded once from the work tree's index (flags
    cleared) and kept between snapshots, so its stat data follows the files and an
    unchanged tree re-hashes nothing. Re-seeding every time would re-hash every
    file the builder edited on every snapshot: nothing stages those edits, so the
    work tree's own index keeps their old stat data.
    """
    index = os.fspath(index)
    os.makedirs(os.path.dirname(index), exist_ok=True)
    env = _object_env(worktree, objdir, index)
    if not os.path.exists(index):
        own = git_path(worktree, "index")
        if os.path.exists(own):
            shutil.copyfile(own, index)
    if os.path.exists(index):
        tagged = [(line[0], line[2:]) for line in
                  run(["ls-files", "-v", "-z"], worktree, extra_env=env).split("\0") if line]
        # one flag per call: update-index applies only the last mode option given
        assumed = [p for t, p in tagged if t.islower()]
        skipped = [p for t, p in tagged if t.upper() == "S"]
        if assumed:
            run(["update-index", "--no-assume-unchanged", "--"] + assumed, worktree, extra_env=env)
        if skipped:
            run(["update-index", "--no-skip-worktree", "--"] + skipped, worktree, extra_env=env)
    run(["add", "-A", "--", "."], worktree, extra_env=env, timeout=120)
    return run(["write-tree"], worktree, extra_env=env).strip()


def diff_names(worktree, objdir, index, old, new):
    """[(status letter, path)] between two snapshot trees."""
    env = _object_env(worktree, objdir, index)
    out = run(["diff-tree", "-r", "-z", "--no-renames", "--name-status", old, new],
              worktree, extra_env=env)
    parts = [p for p in out.split("\0") if p]
    return list(zip(parts[0::2], parts[1::2]))


def diff_text(worktree, objdir, index, old, new, *, context=3):
    """Unified diff between two trees (janus's own object directory)."""
    env = _object_env(worktree, objdir, index)
    return run(["-c", "core.quotepath=off", "diff", "--no-color", "--no-ext-diff",
                "--src-prefix=a/", "--dst-prefix=b/", f"-U{context}", old, new], worktree,
               extra_env=env)


def blob_in_tree(worktree, objdir, index, tree, path):
    """The blob at `tree:path` from janus's own object directory, or None."""
    env = _object_env(worktree, objdir, index)
    out = run(["rev-parse", "--verify", "--quiet", f"{tree}:{path}"], worktree,
              extra_env=env, check=False).strip()
    return out or None


def text_in_tree(worktree, objdir, index, tree, path):
    """The text of `tree:path` from janus's own object directory, or None when the path
    is not in the tree."""
    blob = blob_in_tree(worktree, objdir, index, tree, path)
    if blob is None:
        return None
    return run(["cat-file", "blob", blob], worktree, extra_env=_object_env(worktree, objdir, index))


HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_lines(worktree, objdir, index, old, new):
    """{path: [(first, last)]}: the new-side line ranges each hunk touches."""
    out, path = {}, None
    for line in diff_text(worktree, objdir, index, old, new, context=0).splitlines():
        if line.startswith("+++ "):
            path = line[6:].rstrip("\t") if line.startswith("+++ b/") else None
        elif path and line.startswith("@@"):
            m = HUNK.match(line)
            if m:
                first, count = int(m.group(1)), int(m.group(2) or "1")
                if count:  # a pure deletion changes no line on the new side
                    out.setdefault(path, []).append((first, first + count - 1))
    return out


def numstat(worktree, objdir, index, old, new):
    """[(path, added, removed)] between two trees (binary files count 0 lines)."""
    env = _object_env(worktree, objdir, index)
    out = run(["diff-tree", "-r", "-z", "--no-renames", "--numstat", old, new], worktree, extra_env=env)
    rows, parts = [], out.split("\0")
    for part in parts:
        if not part:
            continue
        cols = part.split("\t")
        if len(cols) == 3:
            a, r, p = cols
            rows.append((p, int(a) if a.isdigit() else 0, int(r) if r.isdigit() else 0))
    return rows


def rollback(worktree, objdir, index, tree):
    """Make the work tree equal `tree` (ignored files untouched). Work tree only."""
    env = _object_env(worktree, objdir, index)
    run(["read-tree", tree], worktree, extra_env=env)
    run(["checkout-index", "-a", "-f"], worktree, extra_env=env, timeout=120)
    extra = [p for p in run(["ls-files", "-z", "--others", "--exclude-standard"], worktree,
                            extra_env=env).split("\0") if p]
    top = os.fspath(worktree)
    for rel in extra:
        p = os.path.join(top, rel)
        if os.path.islink(p) or os.path.isfile(p):
            os.unlink(p)
        d = os.path.dirname(p)
        while d != top and os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
            d = os.path.dirname(d)
    # the work tree's own index stats are stale now; refresh without changing content
    run(["update-index", "-q", "--refresh"], worktree, check=False)


def _scratch_index(worktree, objdir, index, suffix, tree):
    """A throwaway index beside janus's own (`index` + suffix), loaded with `tree`;
    returns the environment that points git at it, paths taken literally."""
    index = os.fspath(index) + suffix
    os.makedirs(os.path.dirname(index), exist_ok=True)
    env = dict(_object_env(worktree, objdir, index), GIT_LITERAL_PATHSPECS="1")
    run(["read-tree", tree], worktree, extra_env=env)
    return env


def owned_snapshot(worktree, objdir, index, base, paths):
    """In place (17.2, 11): the base tree with only `paths` taken from the work tree
    (deleted ones removed). Operator edits elsewhere are not in it. Own index file."""
    env = _scratch_index(worktree, objdir, index, ".owned", base)
    present = [p for p in paths if os.path.lexists(os.path.join(os.fspath(worktree), p))]
    gone = [p for p in paths if p not in present]
    if present:
        run(["add", "-f", "--"] + present, worktree, extra_env=env, timeout=120)
    if gone:
        run(["rm", "-q", "--cached", "--ignore-unmatch", "--"] + gone, worktree, extra_env=env)
    return run(["write-tree"], worktree, extra_env=env).strip()


def restore_paths(worktree, objdir, index, tree, paths):
    """Put `paths` back as they are in `tree`: written if there, deleted if not.
    Nothing else in the work tree is touched (in-place rollback, 11)."""
    env = _scratch_index(worktree, objdir, index, ".restore", tree)
    have = set(p for p in run(["ls-files", "-z", "--"] + list(paths), worktree,
                              extra_env=env).split("\0") if p)
    if have:
        run(["checkout-index", "-f", "--"] + sorted(have), worktree, extra_env=env)
    top = os.fspath(worktree)
    for rel in paths:
        if rel not in have:
            p = os.path.join(top, rel)
            if os.path.islink(p) or os.path.isfile(p):
                os.unlink(p)
    run(["update-index", "-q", "--refresh"], worktree, check=False)


def staged_changes(worktree):
    """Paths staged in the work tree's own index (the operator's), against HEAD."""
    return [p for p in run(["diff", "--cached", "--name-only", "-z"], worktree).split("\0") if p]


# --- commit (spec 17.4) -----------------------------------------------------------

def commit(worktree, message_file, *, timeout, grace=30.0, base_env=None):
    """`git commit -F <file>` in the work tree with the repository's own hooks:
    never --no-verify, no signing flag either way, never --amend; GIT_EDITOR=true.
    On timeout SIGTERM, then `grace` seconds, then SIGKILL. Returns
    (exit, output, timed_out); output is stdout then stderr."""
    argv = ["git", "-c", "credential.interactive=false", "commit", "-F", os.fspath(message_file)]
    r = _spawn(argv, worktree, child_env(base_env, extra={"GIT_EDITOR": "true"}), timeout, grace)
    out = (r.stdout + r.stderr).decode("utf-8", "replace")
    return r.exit, out, r.timed_out


# --- worktrees ------------------------------------------------------------------

def worktree_add(checkout, path, branch, base):
    """New branch at `base`, checked out at `path`. --no-track: a remote-tracking
    base must not set branch.<b>.remote/merge (a footprint, and D21 reads it as a push)."""
    os.makedirs(os.path.dirname(os.fspath(path)), exist_ok=True)
    run(["worktree", "add", "--quiet", "--no-track", "-b", branch, os.fspath(path), base],
        checkout, timeout=300)


def worktree_readd(checkout, path, branch):
    """Re-create a lost work tree on its existing branch (after `worktree prune`)."""
    run(["worktree", "prune"], checkout)
    os.makedirs(os.path.dirname(os.fspath(path)), exist_ok=True)
    run(["worktree", "add", "--quiet", os.fspath(path), branch], checkout, timeout=300)


def worktree_remove(checkout, path, *, force=False):
    run(["worktree", "remove"] + (["--force"] if force else []) + [os.fspath(path)], checkout,
        timeout=120)


# --- digests (spec 11, D21) ------------------------------------------------------

def ref_digest(cwd, branches, remotes):
    """The feature's own branch refs, the remote-tracking refs named after them,
    and the config keys branch.<b>.* and remote.*. Others' refs are not read."""
    names = [f"refs/heads/{b}" for b in branches] + \
        [f"refs/remotes/{r}/{b}" for r in remotes for b in branches]
    refs = dict.fromkeys(names)
    if names:
        out = run(["for-each-ref", "--format=%(refname) %(objectname)"] + names, cwd)
        for line in out.splitlines():
            name, obj = line.split(" ", 1)
            if name in refs:
                refs[name] = obj
    keys = ["^remote\\."] + [f"^branch\\.{_re_escape(b)}\\." for b in branches]
    cfg = run(["config", "--local", "--get-regexp", "|".join(f"({k})" for k in keys)], cwd,
              check=False)
    return {"refs": refs, "config": hashlib.sha256(cfg.encode("utf-8", "surrogateescape")).hexdigest(),
            "upstream": {b: config_get(cwd, f"branch.{b}.remote") for b in branches}}


def _re_escape(s):
    return "".join("\\" + c if c in ".^$*+?()[]{}|\\" else c for c in s)


def fingerprint(checkout):
    """Main-checkout fingerprint (11 step 5): HEAD, the index (by its listing, so
    nothing is written), and `status --porcelain --ignored`."""
    h = rev(checkout, "HEAD")
    idx = run(["ls-files", "--stage", "-z"], checkout)
    st = run(["status", "--porcelain=v1", "--ignored", "-z", "--untracked-files=normal"], checkout)
    return {"head": h, "branch": head_branch(checkout),
            "index": hashlib.sha256(idx.encode("utf-8", "surrogateescape")).hexdigest(),
            "status": hashlib.sha256(st.encode("utf-8", "surrogateescape")).hexdigest(),
            "status_paths": sorted({e[3:] for e in st.split("\0") if len(e) > 3})}


def drop_registration(checkout, wt):
    """The work tree directory is gone but the checkout still lists it: remove that
    one registration (what `git worktree prune` would do for it, and only for it)."""
    common = common_dir(checkout)
    reg = os.path.join(common, "worktrees")
    try:
        names = os.listdir(reg)
    except OSError:
        return False
    for name in names:
        try:
            with open(os.path.join(reg, name, "gitdir"), encoding="utf-8") as f:
                gd = f.read().strip()
        except OSError:
            continue
        if os.path.normpath(os.path.dirname(gd)) == os.path.normpath(os.fspath(wt)):
            shutil.rmtree(os.path.join(reg, name))
            try:
                os.rmdir(reg)  # leave no empty worktrees/ behind
            except OSError:
                pass
            return True
    return False
