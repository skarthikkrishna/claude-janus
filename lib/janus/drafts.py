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

from janus import checks, owners, pushback, slices, store

STATUS = {
    "builder": ("done", "needs_decision", "needs_context", "test_defect", "env_blocked"),
    "judge": ("approve", "reject", "concern"),
    "planner": ("done", "needs_context"),
    "reviewer": ("done", "needs_context"),
    "cartographer": ("done", "needs_context"),
}
KNOWLEDGE_KINDS = ("style", "rules")  # commands and tests come from manifests (13.4)
MAP_FILE = "owners.json"  # the cartographer's third file: the ownership map (23.1)
DELTA_FILE = "delta.json"  # a design's first file: what it changes in the map (23.3)
KNOWLEDGE_MAX_LINES = 40
CITATION = re.compile(r"\[([^\[\]@\s]+)@([0-9a-f]{7,64})\]\s*$")
REQ_LINE = re.compile(r"^\s*(?:[-*]\s*)?\**(R\d+)\**[:.)\s]")
EXAMPLE = re.compile(r"^\s*(?:[-*]\s*)?(Observe|Keep|By eye):\s*(\S.*)$", re.I)
KINDS = {"observe": "observe", "keep": "keep", "by eye": "eye"}  # what the example asks of a check
SCOPE_HEAD = re.compile(r"^##+\s+out of scope\b", re.I | re.M)
ACCEPTANCE_FILE = "acceptance.json"  # a design's last file: the spec's examples as checks (23.5)
NOTE_MAX = 2000
EVIDENCE_MAX = 10


# the three kinds of evidence a reject may cite, each of which janus can check
JUDGE_SHAPE = ('{"status": "approve | reject | concern", "evidence": [{"command": "..."} or '
               '{"requirement": "R1", "file": "...", "line": 1} or '
               '{"duplicate": "<file>", "line": 1} or '
               '{"uses": "<owner>", "file": "...", "line": 1}], "note": "..."}')


def requirements(text):
    """[(id, the whole line, the text after the id)] for a spec's requirement lines."""
    out = []
    for line in _in_scope(text):
        m = REQ_LINE.match(line)
        if m:
            out.append((m.group(1), line.strip(), line[m.end():].strip(" :.)*")))
    return out


def _in_scope(text):
    """A spec's lines up to its `## Out of scope` heading: what is listed there is not a
    requirement, whatever it is numbered."""
    lines = (text or "").splitlines()
    cut = next((i for i, line in enumerate(lines) if SCOPE_HEAD.match(line)), len(lines))
    return lines[:cut]


def requirement_ids(text):
    return [r for r, _, _ in requirements(text)]


def examples(text):
    """[(requirement id, n, kind, text)]: the acceptance examples under each requirement
    of a spec (23.5). kind is `observe` (new behaviour a command or the running app can
    show), `keep` (behaviour that exists and must still hold: no regression) or `eye` (a
    person looks); n counts a requirement's examples from 1."""
    out, req, n = [], None, 0
    for line in _in_scope(text):
        m = REQ_LINE.match(line)
        if m:
            req, n = m.group(1), 0
        elif line.lstrip().startswith("#"):
            req = None  # a heading ends the requirement above it
        elif req and EXAMPLE.match(line):
            e = EXAMPLE.match(line)
            n += 1
            out.append((req, n, KINDS[e.group(1).lower()], e.group(2).strip()))
    return out


def shape_text(role, draft):
    if role == "judge":
        return JUDGE_SHAPE
    return '{{"status": "{}", "note": "..."}}'.format(" | ".join(STATUS[role]))


def read_status(role, draft):
    """(doc, problem). doc is the cleaned status; problem is None when valid."""
    path = os.path.join(os.fspath(draft), "status.json")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except OSError:
        return None, f"{draft}/status.json is missing"
    except ValueError:
        return None, f"{draft}/status.json is not JSON"
    if not isinstance(doc, dict) or doc.get("status") not in STATUS[role]:
        return None, "status must be one of {}".format(", ".join(STATUS[role]))
    out = {"status": doc["status"], "note": str(doc.get("note", ""))[:NOTE_MAX]}
    if role == "judge":
        ev = doc.get("evidence", [])
        if not isinstance(ev, list) or len(ev) > EVIDENCE_MAX:
            return None, f"evidence must be a list of at most {EVIDENCE_MAX} items"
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
            elif (isinstance(e, dict) and isinstance(e.get("uses"), str) and e["uses"].strip()
                  and isinstance(e.get("file"), str)
                  and isinstance(e.get("line"), int) and not isinstance(e["line"], bool)):
                clean.append({"uses": e["uses"][:40], "file": e["file"][:300], "line": e["line"]})
            elif (isinstance(e, dict) and isinstance(e.get("duplicate"), str) and e["duplicate"]
                  and isinstance(e.get("line"), int) and not isinstance(e["line"], bool)):
                clean.append({"duplicate": e["duplicate"][:300], "line": e["line"]})
            else:
                return None, (f"evidence item {i} must be {{\"command\": ...}}, {{\"requirement\": "
                              f"..., \"file\": ..., \"line\": n}}, {{\"duplicate\": \"<file>\", "
                              f"\"line\": n}} or {{\"uses\": \"<owner>\", \"file\": ..., \"line\": n}}")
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
        raise NotText(f"{name} is not UTF-8 text") from None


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
        out.append("requirement ids repeat: {}".format(", ".join(dup)))
    bare = sorted(set(ids) - {r for r, _, _, _ in examples(text)}, key=lambda r: (len(r), r))
    if bare:  # 23.5: what "done" looks like is written before any code is
        out.append("no acceptance example under {}: add a line `Observe: <a command, or a step "
                   "in the running app, and what it shows>`, `Keep: <the same, for behaviour that "
                   "exists and must still hold>`, or `By eye: <what to look at>` where no command "
                   "can show it".format(", ".join(bare)))
    if ids and not SCOPE_HEAD.search(text):
        out.append("spec.md has no `## Out of scope` section (write `- none` under it)")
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
            out.append(f"repo {repo}: {why}")
    out += slices.validate_tasks(
        tasks, sl,
        exists=(lambda n, p: ex(repo_of.get(n), p)) if ex else None,
        check_ids=(lambda n: ck(repo_of.get(n))) if ck else None)
    out += _coverage(tasks, sl, set(ctx.get("requirement_ids") or ()))
    out += _ownership(draft, files, tasks, repo_of, ctx)
    out += _acceptance(draft, files, {r for r in repo_of.values() if isinstance(r, str)}, ctx)
    files["tasks.jsonl"] = traw
    return files, out


def _coverage(tasks, sl, reqs):
    """Every requirement has a task or a slice gate, and every slice has tasks: the
    design is written once, for the whole feature (23.3)."""
    out = []
    for t in tasks:
        for r in t.get("requirement_ids", []) if isinstance(t.get("requirement_ids"), list) else []:
            if reqs and r not in reqs:
                out.append("{} names requirement {}, which the spec does not have".format(t.get("id"), r))
    covered = {r for t in tasks if isinstance(t.get("requirement_ids"), list)
               for r in t["requirement_ids"]}
    # a release or commit requirement is met by a slice gate, not a task (live P6-07)
    covered |= {r for x in sl if isinstance(x, dict) and isinstance(x.get("gate_requirements"), list)
                for r in x["gate_requirements"] if isinstance(r, str)}
    missing = sorted(reqs - covered, key=lambda r: (len(r), r))
    if missing:
        out.append("no task covers {}: every requirement of the spec needs a task".format(
            ", ".join(missing)))
    designed = {t.get("slice") for t in tasks}
    empty = [str(x["n"]) for x in sl if isinstance(x, dict) and isinstance(x.get("n"), int)
             and x["n"] not in designed]
    if empty:
        out.append("slice{} {} has no tasks: the design covers every slice, once".format(
            "s" if len(empty) > 1 else "", ", ".join(empty)))
    return out


def _ownership(draft, files, tasks, repo_of, ctx):
    """23.3: the delta against each repo's map, then every task against both. Skipped
    when the caller gives no maps (a unit check of the other rules)."""
    maps_of = ctx.get("maps")
    if maps_of is None:
        return []
    raw = _read(draft, DELTA_FILE)
    if raw is None:
        return [f"{DELTA_FILE} is missing (write [] when every owner is already in the map)"]
    try:
        delta = json.loads(raw)
    except ValueError:
        return [f"{DELTA_FILE} is not JSON"]
    repos = sorted({r for r in repo_of.values() if isinstance(r, str)})
    problems, applied = owners.validate_delta(delta, {r: maps_of(r) for r in repos},
                                              exists=ctx.get("exists_in") or (lambda r, p: True))
    if not problems:
        is_test = ctx.get("is_test") or (lambda repo, path: False)
        problems = owners.task_problems(tasks, repo_of, applied, is_test=is_test)
        over = ctx.get("uses_over")
        problems += over(tasks, repo_of, applied) if over and not problems else []
    files[DELTA_FILE] = raw
    return problems


def _acceptance(draft, files, repos, ctx):
    """23.5: every `Observe:` and `Keep:` example of the spec is translated: one entry each
    in acceptance.json, a check (`argv`, `expect`) or `prose` saying why none can be. A
    `Keep:` example's check says `"keep": true` and an `Observe:` one does not, so the
    guard and the close know which must already pass."""
    kinds = {(r, n): kind for r, n, kind, _ in ctx.get("examples") or () if kind != "eye"}
    want = list(kinds)
    raw = _read(draft, ACCEPTANCE_FILE)
    if raw is None:
        return [f"{ACCEPTANCE_FILE} is missing: one entry for each `Observe:` and `Keep:` example of the "
                f"spec ({', '.join(f'{r} example {n}' for r, n in want[:6])})"] if want else []
    try:
        entries = json.loads(raw)
    except ValueError:
        return [f"{ACCEPTANCE_FILE} is not JSON"]
    if not isinstance(entries, list):
        return [f"{ACCEPTANCE_FILE} is not a list"]
    out, seen = [], set()
    for i, e in enumerate(entries, 1):
        key = (e.get("requirement"), e.get("example")) if isinstance(e, dict) else None
        if key not in want:
            out.append(f"{ACCEPTANCE_FILE} entry {i}: no `Observe:` or `Keep:` example {key} in the spec")
        elif key in seen:
            out.append("{} example {} is translated twice".format(*key))
        else:
            seen.add(key)
            why = checks.acceptance_problem(e, repos)
            if not why and "argv" in e and bool(e.get("keep")) != (kinds[key] == "keep"):
                why = ('a `Keep:` example\'s check says "keep": true' if kinds[key] == "keep"
                       else 'only a `Keep:` example\'s check says "keep": true')
            out += ["{} example {}: {}".format(key[0], key[1], why)] if why else []
    out += ["{} example {} has no entry in {}: translate it into a check, or say in `prose` why "
            "no command can show it".format(r, n, ACCEPTANCE_FILE) for r, n in want if (r, n) not in seen]
    files[ACCEPTANCE_FILE] = raw
    return out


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
            out.append(f"{kind}.md is empty")
        if len(lines) > KNOWLEDGE_MAX_LINES:
            out.append(f"{kind}.md has {len(lines)} lines, over {KNOWLEDGE_MAX_LINES}")
        for i, l in enumerate(lines, 1):
            m = CITATION.search(l)
            if not m:
                out.append(f"{kind}.md line {i} has no [path@blob] citation")
            elif slices.path_problem(m.group(1)):
                out.append(f"{kind}.md line {i} cites {m.group(1)!r}, which is not a repo path")
            elif citable and not citable(m.group(1), m.group(2)):
                out.append(f"{kind}.md line {i} cites {m.group(1)}@{(m.group(2)[:12])}, which does "
                           f"not match the repo")
        files[kind + ".md"] = text
    raw = _read(draft, MAP_FILE)
    if raw is None:
        out.append(f"{MAP_FILE} is missing (write [] when there is no code to map)")
        return files, out
    try:
        rows = json.loads(raw)
    except ValueError:
        return files, out + [f"{MAP_FILE} is not JSON"]
    rows, problems = owners.stamped(rows, ctx.get("defines") or (lambda path, name: None),
                                    ctx.get("path_exists") or (lambda path: False))
    merged = owners.merge(ctx.get("map_rows") or [], rows)
    out += problems or owners.validate(merged)
    files[MAP_FILE] = store.dumps({"schema": store.SCHEMAS["owners"], "rows": merged})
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


# 23.6: the first three classes of plan 4.10 are checked in code now (closing.py); the
# reviewer's pass reports only what was built that nothing asked for
UNREQUESTED_CLASSES = ("unrequested",)


def validate_unrequested(draft, ctx):
    """23.6: the end-of-feature pass's findings, each anchored."""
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
            out.append(f"finding {i} is not an object")
            continue
        if f.get("class") not in UNREQUESTED_CLASSES:
            out.append("finding %d: class must be %s" % (i, ", ".join(UNREQUESTED_CLASSES)))
        if not isinstance(f.get("what"), str) or not f["what"].strip():
            out.append(f"finding {i}: what must say what is wrong")
        anchor = f.get("requirement") or f.get("where")
        if not isinstance(anchor, str) or not anchor.strip():
            out.append(f"finding {i}: needs a requirement id or a where (path:line)")
        elif f.get("requirement") and reqs and f["requirement"] not in reqs:
            out.append("finding %d names requirement %s, which the spec does not have" % (i, f["requirement"]))
    return ({"findings.json": raw} if not out else {}), out


VALIDATORS = {"challenge": validate_challenge, "decision": validate_decision,
              "unrequested": validate_unrequested, "spec": validate_spec, "design": validate_design, "knowledge": validate_knowledge,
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
        raise ValueError(f"no destination for {kind}")
    os.makedirs(os.fspath(dest), exist_ok=True)
    out = []
    for name, text in sorted(files.items()):
        path = os.path.join(os.fspath(dest), name)
        store.write_text(path, text)
        out.append({"path": name, "hash": store.sha(text)})
    return {"kind": kind, "files": out, "epoch": epoch}
