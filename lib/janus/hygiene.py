"""The built-in hygiene scan: structure checks on what a task added, with no toolchain.
It is the fallback (spec 23.4): a repo's own copy-paste detector, approved as a check,
replaces it, and every line it puts on a card or in an order starts `built-in scan:`.

Two findings, both read from the work tree's files as text:

- duplicate: a run of WINDOW or more added lines that also stands somewhere else in
  the repository, compared with whitespace, comments, string contents and numbers
  ignored. The builder is sent back once to reuse what is there; a duplicate that
  remains is named on the diff card and given to the judge, who may reject with it.
- unused: a function or class the task added whose name appears nowhere else. This is
  shown and never blocks, because a task may add what a later task will call.

Pattern breaks need a reader and stay with the judge and the knowledge cards. The scan
is per repository (`hygiene: false` in its workspace.json record turns it off) and is
bounded: past MAX_BYTES of code it stops and says so instead of guessing.
"""
import os
import re

from janus import definitions

CODE = (".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".kt", ".go", ".rb", ".rs",
        ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".php", ".swift", ".scala", ".sh")
WINDOW = 6            # lines; shorter repeats are too often coincidence
MIN_CHARS = 100       # a window of brackets and one-word lines is not a finding
MAX_BYTES = 20 * 1024 * 1024
MAX_FINDINGS = 12
COMMENT = re.compile(r"^(#|//|/\*|\*|--|<!--)")
STRING = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'")
NUMBER = re.compile(r"\b\d+(?:\.\d+)?\b")
MIN_NAME = 4  # shorter names are too often found by chance
ENTRY = re.compile(r"^(main|test|Test|setUp|tearDown|__)")


def normalise(text):
    """[(line number, the line with what does not matter removed)], code lines only."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or COMMENT.match(s):
            continue
        s = NUMBER.sub("0", STRING.sub("S", s))
        out.append((n, re.sub(r"\s+", " ", s)))
    return out


def _windows(lines):
    for k in range(len(lines) - WINDOW + 1):
        win = tuple(l for _, l in lines[k:k + WINDOW])
        if sum(len(l) for l in win) >= MIN_CHARS:
            yield k, win


def scan(root, paths, added):
    """Findings for a task. `root` is the work tree, `paths` every file in it (relative),
    `added` is {path: [(first, last)]}, the line ranges the task added or changed.
    Returns {"duplicates": [...], "unused": [...], "skipped": reason or None}."""
    texts, size = {}, 0
    for p in sorted(paths):
        if not p.endswith(CODE):
            continue
        try:
            with open(os.path.join(os.fspath(root), p), encoding="utf-8") as f:
                texts[p] = f.read()
        except (OSError, UnicodeDecodeError):
            continue
        size += len(texts[p])
        if size > MAX_BYTES:
            return {"duplicates": [], "unused": [],
                    "skipped": f"more than {MAX_BYTES // (1024 * 1024)} MB of code"}
    norm = {p: normalise(t) for p, t in texts.items()}
    mine = {p: {n for a, b in ranges for n in range(a, b + 1)}
            for p, ranges in added.items() if p in norm}
    index = {}
    for p, lines in norm.items():
        for k, win in _windows(lines):
            index.setdefault(win, []).append((p, lines[k][0], lines[k + WINDOW - 1][0]))
    return {"duplicates": _duplicates(norm, mine, index), "unused": _unused(texts, mine),
            "skipped": None}


def _duplicates(norm, mine, index):
    out = []
    for p in sorted(mine):
        lines, last_end = norm[p], 0
        for k, win in _windows(lines):
            first, end = lines[k][0], lines[k + WINDOW - 1][0]
            if first <= last_end or not all(n in mine[p] for n, _ in lines[k:k + WINDOW]):
                continue  # inside the previous finding, or not wholly the task's own lines
            other = None
            for q, a, b in index.get(win, ()):
                if (q, a) == (p, first) or (q == p and a <= end and b >= first):
                    continue  # this window itself, or an overlap with it
                theirs = set(n for n, _ in norm[q] if a <= n <= b)
                if not theirs <= mine.get(q, set()) or (q, a) < (p, first):
                    other = (q, a)  # code that was there, or the first of two copies added
                    break
            if other:
                out.append({"file": p, "line": first, "to": end, "of_file": other[0],
                            "of_line": other[1]})
                last_end = end
                if len(out) >= MAX_FINDINGS:
                    return out
    return out


DECORATOR = re.compile(r"^\s*@")  # registered by a decorator: reached through a table


def _unused(texts, mine):
    """Functions, classes and methods on added lines whose name appears nowhere else.
    Definitions come from their owner (definitions.py); a language it does not read is
    not scanned for this."""
    out = []
    everything = None
    for p in sorted(mine):
        lines = texts[p].splitlines()
        for d in definitions.extract(p, texts[p])[0]:
            n, name = d["line"], d["name"].rsplit(".", 1)[-1]
            if d["kind"] == "constant" or n not in mine[p] or len(name) < MIN_NAME \
                    or ENTRY.match(name) or (n > 1 and DECORATOR.match(lines[n - 2])):
                continue
            if everything is None:
                everything = "\n".join(texts.values())
            if len(re.findall(rf"\b{re.escape(name)}\b", everything)) < 2:
                out.append({"file": p, "line": n, "name": name})
                if len(out) >= MAX_FINDINGS:
                    return out
    return out


def duplicate_text(d):
    return "%s:%d-%d repeats %s:%d" % (d["file"], d["line"], d["to"], d["of_file"], d["of_line"])


LABEL = "built-in scan"  # 23.4: the fallback where a repo has no tool of its own, and said so


def summary(found, limit=3):
    """One or two lines for a card, or '' when there is nothing to say. `unread` rides
    with the scan's findings: source files whose definitions nothing here reads, so
    ownership (23.4) was not checked in them."""
    parts = []
    dups, unused = found.get("duplicates") or [], found.get("unused") or []
    if dups:
        parts.append("duplicated code: {}{}".format(
            "; ".join(duplicate_text(d) for d in dups[:limit]),
            f" +{len(dups) - limit} more" if len(dups) > limit else ""))
    if unused:
        parts.append("added and not used yet: {}{}".format(
            ", ".join("%s (%s:%d)" % (u["name"], u["file"], u["line"]) for u in unused[:limit]),
            f" +{len(unused) - limit} more" if len(unused) > limit else ""))
    if found.get("skipped"):
        parts.append("not scanned: {}".format(found["skipped"]))
    out = f"{LABEL}: " + ". ".join(parts) + "." if parts else ""
    if found.get("unread"):
        out += "{}ownership not checked (no reader for the language): {}.".format(
            " " if out else "", ", ".join(found["unread"][:limit]))
    return out
