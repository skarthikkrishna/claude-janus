"""The judge (plan 4.10, spec 8.3-8.4, 11, D14; P2-05).

- `pack()`: what the judge's order carries: the evaluated diff, the requirement
  ids with their text, and what is out of scope with the task that owns it.
- `checkable()`: the evidence rule. A reject stands only with evidence janus can
  check: a command that is one of the repo's approved checks (its argv with
  slots filled, never a shell line) and fails when janus runs it on the
  evaluated tree, or a requirement id with a `file:line` inside the diff's
  changed lines. Otherwise it becomes a concern, which does not block.
- `test_paths()`: tests the task added or changed, for the feature-wide lock.
"""
import re
import shlex

from janus import checks, gitx

TEST_NAME = re.compile(r"(^|/)(tests?|__tests__|spec|src/test)(/|$)|(^|/)test_[^/]*$|"
                       r"_test\.[A-Za-z0-9]+$|\.(test|spec)\.[A-Za-z0-9]+$|Tests?\.[A-Za-z]+$")


def is_test_path(path, roots=()):
    """Under one of the repo's `test_roots`; with none recorded, by common layout."""
    if roots:
        return any(path == r.rstrip("/") or path.startswith(r.rstrip("/") + "/") for r in roots)
    return bool(TEST_NAME.search(path))


def test_paths(worktree, rows, roots=()):
    """{path: blob} for test files the task added or changed (D14), hashed from the
    work tree as evaluated (nothing is written)."""
    out = {}
    for path, _a, _r in rows:
        if is_test_path(path, roots):
            blob = gitx.hash_file(worktree, path)
            if blob:
                out[path] = blob
    return out


def requirements(state, task):
    """(id, text) pairs. The S task has one requirement: the operator's text."""
    if task.get("requirement_ids"):
        return [(r, "") for r in task["requirement_ids"]]
    return [("R1", (state.get("text") or "").strip())]


def pack(state, task, diff_text, out_of_scope=()):
    """The judge order's DO text and its CONTEXT block (the diff)."""
    reqs = "; ".join("%s: %s" % (r, t) if t else r for r, t in requirements(state, task))
    scope = ", ".join("%s (%s)" % (p, owner) for p, owner in out_of_scope) or "nothing listed"
    do = ("Judge task %s's diff below against its requirements: %s. Out of scope, owned by "
          "later tasks: %s." % (task.get("id", "t01"), reqs, scope))
    lines = diff_text.splitlines() or ["(empty diff)"]
    block = {"path": "evaluated diff", "lines": [1, len(lines)], "text": "\n".join(lines),
             "why": "base to evaluated tree"}
    return do, block


def _match_check(command, approved):
    """(check, args) if `command` is an approved check's argv with slots filled."""
    try:
        argv = shlex.split(command)
    except ValueError:
        return None
    for c in approved:
        if c["id"] == "setup":
            continue
        fixed = [a for a in c["argv"] if a != checks.SLOT]
        slots = c["argv"].count(checks.SLOT)
        if argv[:len(fixed)] == fixed and len(argv) - len(fixed) <= slots and \
                c["argv"][:len(fixed)] == fixed:
            args = argv[len(fixed):]
            try:
                checks.fill(c, args)
            except checks.CheckError:
                continue
            return c, args
    return None


def checkable(evidence, *, changed, approved, run_check):
    """Which evidence items janus could check. `changed` is gitx.changed_lines;
    `run_check(check, args)` returns the exit code on the evaluated tree."""
    good = []
    for e in evidence or ():
        if e.get("command"):
            m = _match_check(e["command"], approved)
            if m and run_check(*m) != 0:
                good.append(e)
        elif e.get("requirement") and e.get("file") in changed:
            if any(a <= e["line"] <= b for a, b in changed[e["file"]]):
                good.append(e)
    return good
