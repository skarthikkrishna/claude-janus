"""Draft schemas and the ingest step for non-builder roles (spec 8.3-8.5, 13.4,
D12; P2-04).

A role agent writes `status.json` and, for the planner and cartographer, draft
files under `local/drafts/<token>/`. `read_status(role, ...)` checks the status
shape per role; `validate(kind, draft_dir, ctx)` checks a draft and returns
(files to ingest, problems). `ingest()` copies valid files into the feature's
directory (or the workspace's knowledge directory) and returns the
`artifact_ingested` event data. Size caps per spec size are P3-02's.
"""
import json
import os
import re

from janus import pushback, slices, store

STATUS = {
    "builder": ("done", "needs_decision", "needs_context", "test_defect", "env_blocked"),
    "judge": ("approve", "reject", "concern"),
    "planner": ("done", "needs_context"),
    "reviewer": ("done", "needs_context"),
    "cartographer": ("done", "needs_context"),
}
KNOWLEDGE_KINDS = ("style", "rules", "reuse")  # commands and tests come from manifests (13.4)
KNOWLEDGE_MAX_LINES = 40
CITATION = re.compile(r"\[([^\[\]@\s]+)@([0-9a-f]{7,64})\]\s*$")
REQ_LINE = re.compile(r"^\s*(?:[-*]\s*)?\**(R\d+)\**[:.)\s]")
NOTE_MAX = 2000
EVIDENCE_MAX = 10


# the three kinds of evidence a reject may cite, each of which janus can check
JUDGE_SHAPE = ('{"status": "approve | reject | concern", "evidence": [{"command": "..."} or '
               '{"requirement": "R1", "file": "...", "line": 1} or '
               '{"duplicate": "<file>", "line": 1}], "note": "..."}')


def requirements(text):
    """[(id, the whole line, the text after the id)] for a spec's requirement lines."""
    out = []
    for line in (text or "").splitlines():
        m = REQ_LINE.match(line)
        if m:
            out.append((m.group(1), line.strip(), line[m.end():].strip(" :.)*")))
    return out


def requirement_ids(text):
    return [r for r, _, _ in requirements(text)]


def shape_text(role, draft):
    if role == "judge":
        return JUDGE_SHAPE
    return '{"status": "%s", "note": "..."}' % " | ".join(STATUS[role])


def read_status(role, draft):
    """(doc, problem). doc is the cleaned status; problem is None when valid."""
    path = os.path.join(os.fspath(draft), "status.json")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except OSError:
        return None, "%s/status.json is missing" % draft
    except ValueError:
        return None, "%s/status.json is not JSON" % draft
    if not isinstance(doc, dict) or doc.get("status") not in STATUS[role]:
        return None, "status must be one of %s" % ", ".join(STATUS[role])
    out = {"status": doc["status"], "note": str(doc.get("note", ""))[:NOTE_MAX]}
    if role == "judge":
        ev = doc.get("evidence", [])
        if not isinstance(ev, list) or len(ev) > EVIDENCE_MAX:
            return None, "evidence must be a list of at most %d items" % EVIDENCE_MAX
        clean = []
        for i, e in enumerate(ev, 1):
            if isinstance(e, dict) and isinstance(e.get("command"), str) and e["command"].strip():
                clean.append({"command": e["command"][:500]})
            elif (isinstance(e, dict) and isinstance(e.get("file"), str)
                  and isinstance(e.get("requirement"), str) and e["requirement"].strip()
                  and isinstance(e.get("line"), int) and not isinstance(e["line"], bool)
                  and e["line"] >= 1):
                clean.append({"requirement": str(e.get("requirement", ""))[:20],
                              "file": e["file"][:300], "line": e["line"]})
            elif (isinstance(e, dict) and isinstance(e.get("duplicate"), str) and e["duplicate"]
                  and isinstance(e.get("line"), int) and not isinstance(e["line"], bool)):
                clean.append({"duplicate": e["duplicate"][:300], "line": e["line"]})
            else:
                return None, ("evidence item %d must be {\"command\": ...}, "
                              "{\"requirement\": ..., \"file\": ..., \"line\": n} or "
                              "{\"duplicate\": \"<file>\", \"line\": n}" % i)
        out["evidence"] = clean
    return out, None


# --- drafts ------------------------------------------------------------------------

class NotText(Exception):
    pass


def _read(draft, name):
    """The file's text, or None when absent. Raises NotText for bytes that are not UTF-8."""
    try:
        with open(os.path.join(os.fspath(draft), name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None
    except UnicodeDecodeError:
        raise NotText("%s is not UTF-8 text" % name) from None


SPEC_CAPS = {"lines": 250, "requirements": 40}  # [assumed] P3-02; one cap for M and L


def validate_spec(draft, ctx):
    text = _read(draft, "spec.md")
    if text is None or not text.strip():
        return {}, ["spec.md is missing or empty"]
    ids = requirement_ids(text)
    out = []
    n = len(text.splitlines())
    if n > SPEC_CAPS["lines"]:
        out.append("spec.md has %d lines, over the cap of %d: cut it down" % (n, SPEC_CAPS["lines"]))
    if len(set(ids)) > SPEC_CAPS["requirements"]:
        out.append("spec.md has %d requirements, over the cap of %d: merge or move some out of "
                   "scope" % (len(set(ids)), SPEC_CAPS["requirements"]))
    if not ids:
        out.append("spec.md has no requirement lines (`R1: ...`)")
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        out.append("requirement ids repeat: %s" % ", ".join(dup))
    return {"spec.md": text}, out


def validate_design(draft, ctx):
    files, out = {}, []
    design = _read(draft, "design.md")
    if design is None or not design.strip():
        out.append("design.md is missing or empty")
    else:
        files["design.md"] = design
    raw = _read(draft, "slices.json")
    try:
        sl = json.loads(raw) if raw is not None else None
    except ValueError:
        sl = None
    if sl is None:
        out.append("slices.json is missing or not JSON")
        sl = []
    else:
        out += slices.validate_slices(sl, set(ctx.get("repo_ids") or ()))
        files["slices.json"] = raw
    traw = _read(draft, "tasks.jsonl")
    if traw is None:
        out.append("tasks.jsonl is missing")
        return files, out
    tasks, probs = slices.parse_tasks(traw)
    out += probs
    if not tasks:
        out.append("tasks.jsonl has no tasks")
    repo_of = {x.get("n"): x.get("repo") for x in sl if isinstance(x, dict)}
    ex, ck = ctx.get("exists_in"), ctx.get("checks_of")
    for repo in sorted({r for r in repo_of.values() if isinstance(r, str)}):
        why = (ctx.get("unreadable") or {}).get(repo)
        if why:
            out.append("repo %s: %s" % (repo, why))
    out += slices.validate_tasks(
        tasks, sl,
        exists=(lambda n, p: ex(repo_of.get(n), p)) if ex else None,
        check_ids=(lambda n: ck(repo_of.get(n))) if ck else None)
    reqs = set(ctx.get("requirement_ids") or ())
    if reqs:
        for t in tasks:
            for r in t.get("requirement_ids", []) if isinstance(t.get("requirement_ids"), list) else []:
                if r not in reqs:
                    out.append("%s names requirement %s, which the spec does not have"
                               % (t.get("id"), r))
        covered = {r for t in tasks if isinstance(t.get("requirement_ids"), list)
                   for r in t["requirement_ids"]}
        # a release or commit requirement is met by a slice gate, not a task (live P6-07)
        covered |= {r for x in sl if isinstance(x, dict) and isinstance(x.get("gate_requirements"), list)
                    for r in x["gate_requirements"] if isinstance(r, str)}
        missing = sorted(reqs - covered, key=lambda r: (len(r), r))
        # live P5-09: a design of half the spec, with no later slice, went to ship prep.
        # A later slice in slices.json that has no tasks yet is designed when it opens.
        designed = {t.get("slice") for t in tasks}
        top = max([n for n in designed if isinstance(n, int)] or [0])
        later = [x.get("n") for x in sl if isinstance(x, dict) and isinstance(x.get("n"), int)
                 and x["n"] > top and x["n"] not in designed]
        if missing and not later:
            out.append("no task covers %s: every requirement of the spec needs a task, here or "
                       "in a later slice listed in slices.json" % ", ".join(missing))
    files["tasks.jsonl"] = traw
    return files, out


def validate_knowledge(draft, ctx):
    files, out = {}, []
    citable = ctx.get("citation_ok")  # (path, blob) -> bool, or None to skip
    for kind in KNOWLEDGE_KINDS:
        text = _read(draft, kind + ".md")
        if text is None:
            continue
        # a markdown heading is a title, not a claim: it needs no citation (found live)
        lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
        if not lines:
            out.append("%s.md is empty" % kind)
        if len(lines) > KNOWLEDGE_MAX_LINES:
            out.append("%s.md has %d lines, over %d" % (kind, len(lines), KNOWLEDGE_MAX_LINES))
        for i, l in enumerate(lines, 1):
            m = CITATION.search(l)
            if not m:
                out.append("%s.md line %d has no [path@blob] citation" % (kind, i))
            elif slices.path_problem(m.group(1)):
                out.append("%s.md line %d cites %r, which is not a repo path" % (kind, i, m.group(1)))
            elif citable and not citable(m.group(1), m.group(2)):
                out.append("%s.md line %d cites %s@%s, which does not match the repo"
                           % (kind, i, m.group(1), m.group(2)[:12]))
        files[kind + ".md"] = text
    if not files:
        out.append("no card files (%s)" % ", ".join(k + ".md" for k in KNOWLEDGE_KINDS))
    return files, out


def validate_challenge(draft, ctx):
    raw = _read(draft, "items.json")
    if raw is None:
        return {}, ["items.json is missing (write [] if nothing matters)"]
    items, problems = pushback.validate(raw)
    if problems:
        return {}, problems
    admitted = pushback.admit(items, ctx)
    return {"items.json": json.dumps(admitted, indent=1, sort_keys=True) + "\n"}, []


def validate_decision(draft, ctx):
    """A builder's needs_decision as exactly one item (10)."""
    files, problems = validate_challenge(draft, ctx)
    if not problems and len(json.loads(files["items.json"])) != 1:
        return {}, ["items.json must hold exactly one item for this decision"]
    return files, problems


CONVERGE_CLASSES = ("missing", "partial", "contradicts", "unrequested")


def validate_converge(draft, ctx):
    """4.10: converge findings, each in one of four classes, anchored."""
    raw = _read(draft, "findings.json")
    if raw is None:
        return {}, ["findings.json is missing (write [] when nothing remains)"]
    try:
        items = json.loads(raw)
    except ValueError:
        return {}, ["findings.json is not JSON"]
    if not isinstance(items, list):
        return {}, ["findings.json must be a list"]
    out = []
    reqs = set(ctx.get("requirement_ids") or ())
    for i, f in enumerate(items, 1):
        if not isinstance(f, dict):
            out.append("finding %d is not an object" % i)
            continue
        if f.get("class") not in CONVERGE_CLASSES:
            out.append("finding %d: class must be one of %s" % (i, ", ".join(CONVERGE_CLASSES)))
        if not isinstance(f.get("what"), str) or not f["what"].strip():
            out.append("finding %d: what must say what is wrong" % i)
        anchor = f.get("requirement") or f.get("where")
        if not isinstance(anchor, str) or not anchor.strip():
            out.append("finding %d: needs a requirement id or a where (path:line)" % i)
        elif f.get("requirement") and reqs and f["requirement"] not in reqs:
            out.append("finding %d names requirement %s, which the spec does not have" % (i, f["requirement"]))
    return ({"findings.json": raw} if not out else {}), out


VALIDATORS = {"challenge": validate_challenge, "decision": validate_decision,
              "converge": validate_converge, "spec": validate_spec, "design": validate_design, "knowledge": validate_knowledge,
              "spec_delta": validate_spec, "design_delta": validate_design}


def validate(kind, draft, ctx=None):
    if kind not in VALIDATORS:
        return {}, []  # a verdict-only role (the judge) has no draft files
    try:
        return VALIDATORS[kind](draft, ctx or {})
    except NotText as e:
        return {}, [str(e)]


def ingest(kind, files, *, feature_dir, knowledge_dir=None, epoch=1):
    """Copy validated draft files into place. Returns artifact_ingested data."""
    dest = knowledge_dir if kind == "knowledge" else feature_dir
    if dest is None:
        raise ValueError("no destination for %s" % kind)
    os.makedirs(os.fspath(dest), exist_ok=True)
    out = []
    for name, text in sorted(files.items()):
        path = os.path.join(os.fspath(dest), name)
        store.write_text(path, text)
        out.append({"path": name, "hash": store.sha(text)})
    return {"kind": kind, "files": out, "epoch": epoch}
