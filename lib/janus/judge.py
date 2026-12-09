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
import os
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


def test_paths(ctx, tree, rows, roots=()):
    """{path: blob} for test files the task added or changed (D14), read from the
    evaluated tree in janus's own object directory."""
    out = {}
    for path, _a, _r in rows:
        if is_test_path(path, roots):
            blob = gitx.blob_in_tree(ctx["worktree"], ctx["objdir"], ctx["index"], tree, path)
            if blob:
                out[path] = blob
    return out


# (file suffixes, a test function, an assertion): the tripwire of spec 12
ASSERTIONS = (
    ((".py",), re.compile(r"^\s*(?:async\s+)?def test_\w+", re.M),
     re.compile(r"\bassert\b|\.assert\w+\(|pytest\.raises|\.assert_called")),
    ((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"), re.compile(r"\b(?:it|test)\s*\(", re.M),
     re.compile(r"\bexpect\s*\(|\bassert\s*[.(]")),
    ((".java", ".kt"), re.compile(r"@Test\b"),
     re.compile(r"\bassert\w*\s*\(|\bverify\s*\(|\bfail\s*\(")),
)


def weak_tests(worktree, paths):
    """Test files with fewer assertions than test functions (12). A tripwire for empty
    tests, counted per file: it reads no syntax and proves nothing about a file it
    passes."""
    out = []
    for path in sorted(paths):
        for suffixes, test, assertion in ASSERTIONS:
            if path.endswith(suffixes):
                try:
                    with open(os.path.join(os.fspath(worktree), path), encoding="utf-8") as f:
                        text = f.read()
                except (OSError, UnicodeDecodeError):
                    break
                if len(assertion.findall(text)) < len(test.findall(text)):
                    out.append(path)
                break
    return out


def requirements(state, task):
    """(id, text) pairs. The S task has one requirement: the operator's text."""
    if task.get("requirement_ids"):  # a feature task: the spec's text rides with the id
        texts = task.get("requirement_texts") or {}
        return [(r, texts.get(r, "")) for r in task["requirement_ids"]]
    return [("R1", (state.get("text") or "").strip())]


def pack(state, task, diff_text, out_of_scope=(), map_rows=()):
    """The judge order's DO text and its CONTEXT block (the diff). `map_rows` are the
    task's ownership rows as text (its owner, then each owner it uses): with them the
    judge answers two questions (23.4), without them the first only."""
    reqs = "; ".join(f"{r}: {t}" if t else r for r, t in requirements(state, task))
    scope = ", ".join(f"{p} ({owner})" for p, owner in out_of_scope) or "nothing listed"
    do = ("Judge task {}'s diff below against its requirements: {}. Out of scope, owned by "
          "later tasks: {}. For each requirement, check the boundaries it names (zero, empty, "
          "out of range, invalid input) against the changed lines.".format(
                  task.get("id", "t01"), reqs, scope))
    if map_rows:
        do = ("Two questions. One: {} Two: does the diff call the owners this task must use "
              "instead of writing their job again? The task changes {}; it must use: {}. Code "
              "in the diff that does a used owner's job is a reject with {{\"uses\": "
              "\"<that owner>\", \"file\": \"...\", \"line\": <where>}}.".format(
                  do, map_rows[0], "; ".join(map_rows[1:]) or "no other owner"))
    rul = active_rulings(state)
    if rul:  # the builder was told them; a judge that is not rejects the ruling (live P5-09)
        do += f" The operator ruled (this overrides the requirements where they conflict): {rul}."
    lines = number_diff(diff_text)
    block = {"path": "evaluated diff", "lines": [1, len(lines)], "text": "\n".join(lines),
             "why": "base to evaluated tree; the numbers are each file's own line numbers",
             "raw": True}
    return do, block


def active_rulings(state, cap=600):
    """The operator's standing rulings (4.6): not undone, not superseded."""
    out = ["{}: {}".format(r.get("topic", "?"), r.get("answer", "")) for r in state.get("rulings") or []
           if not r.get("undone") and not r.get("superseded_by")]
    text = "; ".join(out)
    return text if len(text) <= cap else text[:cap - 3] + "..."


HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def number_diff(diff_text):
    """The diff with the new file's line number in front of every context and added
    line, so that the `file:line` a judge cites is the one `checkable` tests. Numbering
    the diff's own lines (as other context blocks are numbered) made the judge cite
    diff positions: found by calibration (P2-11)."""
    out, n, old_left, new_left = [], 0, 0, 0
    for line in diff_text.splitlines():
        if old_left <= 0 and new_left <= 0:
            m = HUNK.match(line)
            if m:
                old_left = int(m.group(1) if m.group(1) is not None else 1)
                n = int(m.group(2))
                new_left = int(m.group(3) if m.group(3) is not None else 1)
            out.append("       " + line)
        elif line.startswith("-"):
            old_left -= 1
            out.append("       " + line)
        elif line.startswith("\\"):
            out.append("       " + line)
        else:  # context (" ") or added ("+")
            if not line.startswith("+"):
                old_left -= 1
            new_left -= 1
            out.append(f"{n:5d}  {line}")
            n += 1
    return out or ["(empty diff)"]


def _match_check(command, approved):
    """(check, args) if `command` is an approved check's argv with slots filled."""
    try:
        argv = shlex.split(command)
    except ValueError:
        return None
    for c in approved:
        if c["id"] == "setup" or c.get("ratchet"):  # a ratchet's exit code proves nothing (23.4)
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


MAX_COMMANDS = 3


def _arg_ok(arg, changed):
    """A slot argument must name something in the diff: a changed path, or a changed
    file's name or stem. Options and arbitrary words would make a check fail for a
    reason that proves nothing about the change."""
    if arg.startswith("-"):
        return False
    names = set()
    for p in changed:
        base = p.rsplit("/", 1)[-1]
        names |= {p, base, base.split(".", 1)[0]}
    return arg in names or any(arg.startswith(p + "::") for p in changed)


def checkable(evidence, *, changed, approved, run_check, requirement_ids=None, duplicates=(),
              uses=()):
    """Which evidence items janus could check. `changed` is gitx.changed_lines;
    `run_check(check, args)` returns the exit code on the evaluated tree, or None
    for a timeout (which proves nothing). At most MAX_COMMANDS distinct commands run.
    `duplicates` are the hygiene scan's findings for the evaluated tree; `uses` the
    owners the task must call (23.4): a copy of one is cited by a changed line."""
    good, ran = [], set()
    for e in evidence or ():
        if e.get("command"):
            m = _match_check(e["command"], approved)
            if not m or not all(_arg_ok(a, changed) for a in m[1]):
                continue
            key = (m[0]["id"], tuple(m[1]))
            if key in ran or len(ran) >= MAX_COMMANDS:
                continue
            ran.add(key)
            code = run_check(*m)
            if code not in (None, 0):
                good.append(e)
        elif e.get("duplicate"):  # one the scan recorded for this very tree
            if any(d["file"] == e["duplicate"] and d["line"] == e.get("line") for d in duplicates):
                good.append(e)
        elif (e.get("requirement") or e.get("uses")) and e.get("file") in changed and \
                isinstance(e.get("line"), int) and not isinstance(e["line"], bool):
            if e.get("uses") and e["uses"] not in uses:
                continue
            if not e.get("uses") and requirement_ids is not None and \
                    e["requirement"] not in requirement_ids:
                continue
            if any(a <= e["line"] <= b for a, b in changed[e["file"]]):
                good.append(e)
    return good
