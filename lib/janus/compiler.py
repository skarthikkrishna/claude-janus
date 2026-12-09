"""The order compiler in full (spec 8.3; P2-03).

`compile_order(spec)` lays out one order from plain inputs and fails, never
truncates, when a part is over its budget. Budgets are in tokens and converted
with a characters-per-token factor: the model profile's when one exists (P2-09),
else the model family's default from `data/families.json`. The inputs are
gathered by `orders.py`; `inline()` reads the code a task's pointers name.
"""
import json
import os

from janus import gitx

INSTRUCTION_TOKENS = 1500
CODE_TOKENS = 2500
USES_SHARE = 5          # a task's `uses` surfaces take at most a fifth of the code budget (23.3)
MAX_RULES = 12
NOTE_CHARS = 1200       # a previous-attempt note longer than this fails the release
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "families.json")


class CompileError(Exception):
    pass


RATCHET_NOTE = (" (a ratchet: it passes when your change adds no finding; what it found before "
                "your change does not count, so leave that alone)")


def family_of(model):
    m = (model or "").lower()
    for fam in ("haiku", "sonnet", "opus"):
        if fam in m:
            return fam
    return "default"


def chars_per_token(model, profile=None):
    """The profile's measured factor, else the family default."""
    if profile and isinstance(profile.get("chars_per_token"), (int, float)) \
            and profile["chars_per_token"] > 0:
        return float(profile["chars_per_token"])
    with open(DATA) as f:
        table = json.load(f)["chars_per_token"]
    return float(table.get(family_of(model), table["default"]))


def uses_budget(cpt):
    """Characters the `USE` block of an order may take."""
    return int(CODE_TOKENS * cpt / USES_SHARE)


def _scope_line(spec):
    if spec["role"] != "builder":
        return "YOU MAY WRITE: only under {}".format(spec["draft"])
    owns, new = spec.get("owns") or [], spec.get("new") or []
    if owns == ["."] and not new:
        return "YOU MAY EDIT: . (this small change; at most %d files, %d changed lines)" % (
            spec.get("cap_files", 5), spec.get("cap_lines", 150))
    line = "YOU MAY EDIT: %s" % (" ".join(owns) if owns else "(nothing existing)")
    if new:
        line += "   NEW: {}".format(" ".join(new))
    return line


def _rules(cards):
    """At most MAX_RULES lines, each with path@blob; stale cards are left out and named."""
    lines, stale = [], []
    for c in cards or ():
        if c.get("stale"):
            stale.append("{}@{}".format(c["path"], (c.get("blob") or "?")[:12]))
            continue
        if len(lines) < MAX_RULES:
            lines.append("- {} [{}@{}]".format(c["text"], c["path"], (c.get("blob") or "?")[:12]))
    return lines, stale


def _code(blocks):
    out = []
    for b in blocks or ():
        head = "--- %s lines %d-%d" % (b["path"], b["lines"][0], b["lines"][1])
        if b.get("late"):
            head += " (late: as left by the tasks this one depends on)"
        if b.get("why"):
            head += " ({})".format(b["why"])
        out.append(head)
        if b.get("raw"):  # the block numbers its own lines (judge.number_diff)
            out += b["text"].splitlines()
            continue
        for i, text in enumerate(b["text"].splitlines(), b["lines"][0]):
            out.append(f"{i:5d}  {text}")
    return out


DONE_SHAPE = '{"status": "done", "note": "..."}'


def finish(draft, shape=DONE_SHAPE):
    """The last line of every order: where the status goes, and in what shape."""
    return f"FINISH: write {draft}/status.json with the Write tool (not the shell) as {shape}, then stop."


def compile_order(spec):
    """spec keys: role, feature, scope, task, attempt, worktree, draft, do, and
    optionally owns, new, cap_files, cap_lines, previous, rules (knowledge card
    lines), code (inlined blocks), checks ([{id, argv}]), done_when (text, for
    roles without checks), finish (text), cpt (characters per token), uses (lines: the
    surfaces of the owners a task must call)."""
    wt = str(spec["worktree"])
    cpt = float(spec.get("cpt") or 4.0)
    head = [
        "ROLE %s   TASK %s.%s.%s   ATTEMPT %d" % (spec["role"], spec["feature"], spec["scope"],
                                               spec["task"], spec["attempt"]),
        "WORKTREE {}{}".format(wt, "" if spec["role"] == "builder" else " (read only)"),
    ]
    if spec["role"] == "builder":
        head.append(f"EVERY SHELL COMMAND STARTS: cd '{wt}' &&")
    else:
        head.append("SHELL: only `janus` commands")
    head += [_scope_line(spec), "DO: %s" % (spec.get("do") or "(no task text)")]
    prev = (spec.get("previous") or "").strip()
    if prev and spec["attempt"] > 1:
        if len(prev) > NOTE_CHARS:
            raise CompileError(f"the previous-attempt note is {len(prev)} characters, over "
                               f"{NOTE_CHARS}; nothing is truncated")
        head.append(f"PREVIOUS ATTEMPT: {prev}")
    rules, stale = _rules(spec.get("rules"))
    if rules:
        head.append("RULES:")
        head += rules
    if stale:
        head.append("RULES LEFT OUT (stale): {}".format(", ".join(stale)))
    if spec.get("checks"):
        done = "; ".join("{} runs `{}`{}".format(c["id"], " ".join(c["argv"]), RATCHET_NOTE if c.get("ratchet") else "")
                         for c in spec["checks"])
        tail = [f"DONE WHEN: these checks pass (the hook runs them when you stop): {done}"]
    else:
        tail = ["DONE WHEN: %s" % (spec.get("done_when")
                                   or "the repo's approved checks pass (the hook runs them when "
                                      "you stop)")]
    tail.append(spec.get("finish") or finish(spec["draft"]))
    instruction = "\n".join(head + tail) + "\n"
    budget = int(INSTRUCTION_TOKENS * cpt)
    if len(instruction) > budget:
        raise CompileError(f"order is {len(instruction)} characters, over the {budget} budget; "
                           f"nothing is truncated")
    code = _code(spec.get("code"))
    code_text = ("CONTEXT:\n" + "\n".join(code) + "\n") if code else ""
    uses = list(spec.get("uses") or ())
    if uses:  # 23.3: signatures of the owners this task calls; never the bodies
        block = "USE, DO NOT RE-IMPLEMENT (call these; write no second copy):\n" + "\n".join(uses) + "\n"
        if len(block) > uses_budget(cpt):
            raise CompileError(f"the `uses` surfaces are {len(block)} characters, over the "
                               f"{uses_budget(cpt)} share; nothing is truncated")
        code_text = block + code_text
    cbudget = int(CODE_TOKENS * cpt)
    if len(code_text) > cbudget:
        raise CompileError(f"inlined code is {len(code_text)} characters, over the {cbudget} "
                           f"budget; nothing is truncated (narrow the task's pointers)")
    # CONTEXT goes before DONE WHEN / FINISH so the order ends with what to do last
    body = "\n".join(head) + "\n" + code_text + "\n".join(tail) + "\n"
    return body


def work_text(worktree, path):
    """A work tree file's text as it is now, or None when it is not there."""
    try:
        with open(os.path.join(os.fspath(worktree), path), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def work_files(worktree, directory, limit=40):
    """Files under a work tree directory, relative to the work tree, at most `limit`."""
    out, root = [], os.fspath(worktree)
    for d, _, names in os.walk(os.path.join(root, directory)):
        out += [os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/") for n in sorted(names)]
        if len(out) >= limit:
            break
    return sorted(out)[:limit]


def inline(task, *, repo_dir, worktree):
    """Code blocks for a task's stamped pointers: a blob from the object store, or
    for a `late` pointer the work tree's file as it is at release."""
    blocks = []
    for p in task.get("pointers", []):
        first, last = p["lines"]
        if p.get("late"):
            text = work_text(worktree, p["path"])
            if text is None:
                raise CompileError("pointer {} is missing from the work tree".format(p["path"]))
        else:
            if not p.get("blob"):
                raise CompileError("pointer {} was never stamped".format(p["path"]))
            try:
                text = gitx.run(["cat-file", "blob", p["blob"]], repo_dir)
            except gitx.GitError:
                raise CompileError("pointer {} names blob {}, which is gone".format(
                        p["path"], p["blob"][:12])) from None
        lines = text.splitlines()
        if first > len(lines):
            raise CompileError("pointer %s lines %d-%d are past the end (%d lines)"
                               % (p["path"], first, last, len(lines)))
        blocks.append({"path": p["path"], "lines": [first, min(last, len(lines))],
                       "text": "\n".join(lines[first - 1:last]), "late": bool(p.get("late")),
                       "why": p.get("why", "")})
    return blocks
