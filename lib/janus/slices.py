"""Slices and tasks: schema, validation, pointer stamping (spec 5.4; P2-02).

The planner's design draft carries `slices.json` and `tasks.jsonl`. `validate()`
checks both against each other and against the repos' trees and returns every
problem it finds (an empty list is a pass); a task's `owner` and `uses` are checked
against the ownership map by owners.py (23.3); `stamp()` is the ingest step's
pointer stamping: a blob sha from the base tree, or `late` for a pointer into a
file that a task it depends on owns. `stamp_late()` stamps those at release
from the work tree. Pure apart from read-only git calls on a given tree.
"""
import json
import re

from janus import gitx

TASK_ID = re.compile(r"^t\d{2,4}$")
GLOB = re.compile(r"[*?\[\]{}]")
TASK_KEYS = {"id", "slice", "title", "requirement_ids", "owner", "uses", "owns", "new", "pointers",
             "checks", "check_args", "consumes_topics", "depends_on"}
REQUIRED = ("id", "slice", "title")  # `owner` is checked against the map (owners.task_problems)
LIST_KEYS = ("requirement_ids", "uses", "owns", "new", "pointers", "checks", "check_args",
             "consumes_topics", "depends_on")


def path_problem(p):
    if not isinstance(p, str) or not p.strip():
        return "is not a path"
    if GLOB.search(p):
        return "is a glob; give paths or directory prefixes"
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p) or "\\" in p:
        return "is not a relative path with forward slashes"
    if any(part in ("..", "") for part in p.rstrip("/").split("/")) and p != ".":
        return "has an empty or `..` part"
    return None


def norm(p):
    return "." if p in (".", "./") else p.rstrip("/")


def covers(prefix, path):
    """True if `path` is `prefix` or under it (prefix "." covers everything)."""
    prefix, path = norm(prefix), norm(path)
    return prefix == "." or path == prefix or path.startswith(prefix + "/")


def validate_slices(slices, repo_ids):
    out = []
    if not isinstance(slices, list) or not slices:
        return ["slices.json is not a non-empty list"]
    seen = set()
    for i, s in enumerate(slices):
        where = f"slice {i + 1}"
        if not isinstance(s, dict) or not isinstance(s.get("n"), int) or s["n"] < 1:
            out.append(f"{where}: `n` must be a positive integer")
            continue
        n = s["n"]
        if n in seen:
            out.append(f"slice {n} appears twice")
        if s.get("repo") not in repo_ids:
            out.append("slice %d: repo %r is not registered" % (n, s.get("repo")))
        deps = s.get("depends_on_release_of", [])
        if not isinstance(deps, list) or not all(isinstance(d, int) for d in deps):
            out.append(f"slice {n}: `depends_on_release_of` must list slice numbers")
        else:
            for d in deps:
                if d not in seen:
                    out.append(f"slice {n} depends on slice {d}, which does not come before it "
                               f"(provider slices come first)")
        seen.add(n)
    return out


def parse_tasks(text):
    """tasks.jsonl text -> (tasks, problems)."""
    tasks, out = [], []
    for i, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            t = json.loads(line)
        except ValueError:
            out.append(f"tasks.jsonl line {i} is not JSON")
            continue
        if not isinstance(t, dict):
            out.append(f"tasks.jsonl line {i} is not an object")
            continue
        tasks.append(t)
    return tasks, out


def _dep_closure(by_id, tid):
    seen, todo = set(), list(by_id[tid].get("depends_on", []))
    while todo:
        d = todo.pop()
        if d in seen or d not in by_id:
            continue
        seen.add(d)
        todo.extend(by_id[d].get("depends_on", []))
    return seen


def validate_tasks(tasks, slices, *, exists=None, check_ids=None):
    """Every problem with `tasks`. `exists(slice_n, path) -> bool` answers whether a
    path exists in that slice's base tree; `check_ids(slice_n) -> set` the repo's
    approved check ids. Either may be None to skip that test."""
    out = []
    slice_ns = {s.get("n") for s in slices if isinstance(s, dict)}
    by_id = {}
    for t in tasks:
        tid = t.get("id")
        if not isinstance(tid, str) or not TASK_ID.match(tid):
            out.append(f"task {tid!r}: id must look like t01")
            continue
        if tid in by_id:
            out.append(f"task {tid} appears twice")
        by_id[tid] = t
    for tid, t in by_id.items():
        for k in REQUIRED:
            if k not in t:
                out.append(f"{tid}: `{k}` is missing")
        for k in sorted(set(t) - TASK_KEYS):
            out.append(f"{tid}: unknown key `{k}`")
        for k in LIST_KEYS:
            if k in t and not isinstance(t[k], list):
                out.append(f"{tid}: `{k}` must be a list")
                t = dict(t, **{k: []})
        n = t.get("slice")
        if n not in slice_ns:
            out.append(f"{tid}: slice {n!r} does not exist")
        if not isinstance(t.get("title", ""), str) or not t.get("title", "x").strip():
            out.append(f"{tid}: `title` must be text")
        for k in ("owns", "new"):
            for p in t.get(k, []):
                why = path_problem(p)
                if why:
                    out.append(f"{tid}: {k} path {p!r} {why}")
                elif exists and n in slice_ns:
                    there = exists(n, norm(p))
                    created = any(covers(q, norm(p)) for d in _dep_closure(by_id, tid)
                                  if d in by_id for q in by_id[d].get("new", []))
                    if k == "owns" and not there and not created:  # a dependency may create it
                        out.append(f"{tid}: owns {p!r}, which does not exist")
                    if k == "new" and there:
                        out.append(f"{tid}: new path {p!r} already exists")
        for j, ptr in enumerate(t.get("pointers", [])):
            where = f"{tid}: pointer {j + 1}"
            if not isinstance(ptr, dict):
                out.append(f"{where} is not an object")
                continue
            why = path_problem(ptr.get("path"))
            lines = ptr.get("lines")
            if why:
                out.append("{}: path {!r} {}".format(where, ptr.get("path"), why))
            if not (isinstance(lines, list) and len(lines) == 2
                    and all(isinstance(x, int) for x in lines) and 1 <= lines[0] <= lines[1]):
                out.append(f"{where}: `lines` must be [first, last] with 1 <= first <= last")
            if not isinstance(ptr.get("why", ""), str):
                out.append(f"{where}: `why` must be text")
        for d in t.get("depends_on", []):
            if d not in by_id:
                out.append(f"{tid} depends on {d}, which does not exist")
            elif by_id[d].get("slice") != n and not _slice_before(slices, by_id[d].get("slice"), n):
                out.append(f"{tid} depends on {d} in a later slice")
        if check_ids and n in slice_ns:
            known = check_ids(n)
            for c in t.get("checks", []):
                if c not in known:
                    out.append(f"{tid}: check {c!r} is not an approved check of its repo")
    for tid in by_id:
        if tid in _dep_closure(by_id, tid):
            out.append(f"{tid} depends on itself through depends_on")
    # pointer paths must exist, except into a file a dependency creates (late)
    if exists:
        for tid, t in by_id.items():
            created = {norm(p) for d in _dep_closure(by_id, tid) for p in by_id[d].get("new", [])}
            for j, ptr in enumerate(t.get("pointers", [])):
                if isinstance(ptr, dict) and not path_problem(ptr.get("path")):
                    p = norm(ptr["path"])
                    if p not in created and t.get("slice") in slice_ns and not exists(t["slice"], p):
                        out.append("%s: pointer %d names %r, which does not exist"
                                   % (tid, j + 1, ptr["path"]))
    return out


def _slice_before(slices, a, b):
    order = [s.get("n") for s in slices if isinstance(s, dict)]
    return a in order and b in order and order.index(a) < order.index(b)


def is_late(by_id, tid, path):
    """A pointer into a file that a task this one depends on owns or creates."""
    for d in _dep_closure(by_id, tid):
        if any(covers(p, path) for p in by_id[d].get("owns", []) + by_id[d].get("new", [])):
            return True
    return False


def stamp(tasks, blob_of):
    """The ingest stamp (5.4): returns new task dicts whose pointers carry `blob`
    (from `blob_of(slice_n, path)`, the base tree) or `late: true` and `blob: null`."""
    by_id = {t["id"]: t for t in tasks}
    out = []
    for t in tasks:
        ptrs = []
        for ptr in t.get("pointers", []):
            p = dict(ptr)
            if is_late(by_id, t["id"], norm(ptr["path"])):
                p.update(late=True, blob=None)
            else:
                p.update(late=False, blob=blob_of(t["slice"], norm(ptr["path"])))
            ptrs.append(p)
        out.append(dict(t, pointers=ptrs))
    return out


def stamp_late(task, worktree):
    """At release: stamp `late` pointers from the work tree's file as it is now."""
    ptrs = []
    for ptr in task.get("pointers", []):
        p = dict(ptr)
        if p.get("late") and p.get("blob") is None:
            p["blob"] = gitx.hash_file(worktree, norm(p["path"]))
        ptrs.append(p)
    return dict(task, pointers=ptrs)


def reopens(tasks, locked, is_test):
    """5.4: {task: [test paths]} a task's `owns` reaches that are locked: in the feature's
    test lock, or written by an earlier task of this design (locked once that task is
    approved). The plan card lists them; approving reopens them for that task only."""
    out, earlier = {}, set()
    for t in tasks:
        owns = [o for o in t.get("owns") or [] if isinstance(o, str)]
        hit = sorted({p for p in set(locked) | earlier for o in owns if covers(o, p)})
        if hit:
            out[t["id"]] = hit
        earlier |= {p for k in ("new", "owns") for p in t.get(k) or []
                    if isinstance(p, str) and is_test(p)}
    return out


def tree_reader(repo_dir, commit):
    """(exists, blob_of) for one commit of one repo, by read-only git calls."""
    def blob_of(path):
        return gitx.blob_at(repo_dir, commit, path)

    def exists(path):
        return path == "." or gitx.blob_at(repo_dir, commit, path) is not None
    return exists, blob_of
