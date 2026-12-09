"""Planner orders for spec and design, scouting, and the read-only verbs a planner
or reviewer reads code with (spec 6.2, 8.3; P3-02).

Before plan approval a feature has no work tree, so a planner cannot read the repo
with its file tools (8.5 fences reads to the feature's work trees and state). It
reads code at the feature's base commit instead, from git objects, never from the
operator's checkout: the order carries scouting hits (`git grep` on words from the
request), and `janus grep <repo> <word>` and `janus show <repo> <path>[:<a>-<b>]`
print more. Both are request verbs, so only a planner or reviewer holding a
released order in this feature can run them.
"""
import re

from janus import checks, compiler, fences, gitx, graph, imports, judge, knowledge, machine, owners, \
    provision, pushback, session, store, tokens, workspace
from janus.drafts import SPEC_CAPS
from janus.hook.decision import Decision

STOP_WORDS = frozenset("""about after again also because before being between both could
does doing each from have having into just like make more most must only other over
same should some such than that their them then there these they this those through
under until very want were what when where which while will with would your change
changes adding added janus feature should""".split())
MAX_TERMS, HITS_PER_TERM, MAX_HITS, LINE_CHARS, MAX_FILES = 6, 8, 40, 160, 60
SHOW_LINES = 400
ANCHOR_FILES, CITABLE_FILES, NEAR_CHARS = 12, 50, 5000
MAP_SHAPE = ('owners.json: a JSON list of rows, at most %d, [] when there is no code to map: '
             '{"concept": "ShortName", "paths": ["a/dir/ or a/file.py"], "surface": [{"name": "<a '
             'definition from the list>", "path": "<its file>"}], "does": "what only this owner '
             'does", "not": "what it leaves to others"} (each at most %d characters). One row per idea; '
             'one owner per path; group the files that do one job' % (owners.ROWS_PER_ORDER, owners.TEXT_CHARS))

SPEC_SHAPE = ("spec.md: a `# <title>` line, two or three sentences on why, then one "
              "requirement per line as `R<n>: <one testable statement>`, numbered from R1. Under "
              "each requirement, at least one example of it being met, on its own line: `Observe: "
              "<a command, or a step in the running app, and what it shows>` for new behaviour, `Keep: "
              "<the same>` for behaviour that exists today and must still hold (no regression), or "
              "`By eye: <what to look at>` where no command can show it. Last, `## Out of scope` with what is "
              "left out, one per line (`- none` if nothing). Requirements are what the operator "
              "asked for, in their words: do not add others, such as clearing findings the repo's "
              "linters already report (those tools judge only what a change adds)")
DESIGN_SHAPE = (
    "design.md: the approach in prose, citing existing code as path:line ranges. "
    "delta.json, written FIRST: what this feature changes in the ownership map shown below, a "
    "JSON list, [] when it changes nothing: {\"concept\": \"ShortName\", \"repo\": \"<repo id>\", "
    "\"change\": \"new\" (no owner does this yet; add \"reason\": why none of the existing owners "
    "takes it) or \"changed\" (a map row whose job changes) or \"mapped\" (code that exists and "
    "the map lacks), \"paths\": [\"a/dir/ or a/file\"], \"surface\": [\"names others call\"], "
    "\"does\": \"...\", \"not\": \"...\"} (each at most %d characters). One concept has one owner: look in the map for an owner "
    "that already does the job before adding one. "
    "slices.json: a JSON list, one object per repository in build order (a single-repo feature "
    "has one): {\"n\": 1, \"repo\": \"<repo id>\", \"title\": \"...\", \"depends_on_release_of\": [], "
    "\"gate_requirements\": []}; `gate_requirements` lists requirement ids met by the slice's "
    "gates (a release, a commit), not by code; every other requirement needs a task. "
    "tasks.jsonl: one JSON object per line: {\"id\": \"t01\", \"slice\": 1, \"title\": \"...\", "
    "\"requirement_ids\": [\"R1\"], \"owner\": \"<the ONE concept this task changes, from the map or "
    "the delta>\", \"uses\": [\"<concepts it must call and not write again>\"], \"new\": "
    "[\"new/path\"], \"pointers\": [{\"path\": \"existing/path\", \"lines\": [a, b], \"why\": \"...\"}], "
    "\"checks\": [\"<approved check id>\"], \"consumes_topics\": [], \"depends_on\": []}. A task "
    "edits its owner's paths and its own test files, nothing else; add \"owns\": [...] only to "
    "narrow that, naming files that exist at the base (a file the task creates goes in \"new\"). "
    "Tasks are small: one builder session each, a few files. "
    "acceptance.json: a JSON list with one entry for each `Observe:` and `Keep:` line of the spec, counted "
    "per requirement from 1: {\"requirement\": \"R1\", \"example\": 1, \"repo\": \"<repo id>\", "
    "\"argv\": [\"program\", \"arg\"], \"expect\": {\"exit\": 0, \"stdout_contains\": \"text\"}}, "
    "run without a shell in the repo; add \"start\": [argv] for an app that must be running "
    "while it is checked. An `Observe:` check must fail today and pass once the feature is built "
    "(a test a task writes is a good argv). A `Keep:` check adds \"keep\": true; it must pass "
    "today and still pass when the feature is built: run the existing behaviour itself. Where no command can show the example: {\"requirement\": "
    "\"R1\", \"example\": 1, \"prose\": \"why\"}") % owners.TEXT_CHARS
MAP_ROWS, OTHER_REPO_ROWS = 20, 8


def base_commit(home, state, repo_id):
    """(checkout, commit): the feature's base for the repo, else its base ref."""
    rec, path = workspace.located(home, repo_id)
    if not rec or not path:
        raise LookupError(f"repo {repo_id} is not registered on this machine")
    commit = ((state.get("bases") or {}).get(repo_id) or {}).get("commit") or \
        gitx.rev(path, workspace.base_ref(rec))
    if not commit:
        raise LookupError(f"repo {repo_id} has no base commit to read")
    return path, commit


def terms(text):
    seen = []
    for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", text or ""):
        lw = w.lower()
        if lw not in STOP_WORDS and lw not in (s.lower() for s in seen):
            seen.append(w)
        if len(seen) >= MAX_TERMS:
            break
    return seen


def grep(checkout, commit, word, limit=HITS_PER_TERM):
    """['path:line: text', ...] for a fixed-string, case-insensitive word match."""
    try:
        out = gitx.run(["grep", "-n", "-I", "-i", "-F", "-w", "-e", word, commit, "--"],
                       checkout, check=False)
    except gitx.GitError:
        return []
    hits = []
    for line in out.splitlines():
        line = line[len(commit) + 1:] if line.startswith(commit + ":") else line
        hits.append(line[:LINE_CHARS])
        if len(hits) >= limit:
            break
    return hits


def anchor_files(checkout, commit, text):
    """A feature's anchor files (23.1): source files, tests aside, that hold the
    request's words at the base; those holding most of the words first."""
    score, words = {}, terms(text)
    for t in words:
        try:
            out = gitx.run(["grep", "-l", "-I", "-i", "-F", "-w", "-e", t, commit, "--"], checkout,
                           check=False)
        except gitx.GitError:
            continue
        for line in out.splitlines():
            path = line.split(":", 1)[-1]
            if path.endswith(imports.LANGUAGES) and not judge.is_test_path(path):
                score[path] = score.get(path, 0) + 1
    for path in score:  # a file named for a word is about it more than one that mentions it
        score[path] += sum(1 for t in words if t.lower() in path.lower())
    return [p for p, _ in sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))][:ANCHOR_FILES]


def near_text(near, anchors):
    """The cartographer's list: each file near the feature with its top-level
    definitions and what it imports, anchors first, inside NEAR_CHARS."""
    out_of = {}
    for a, b, _ in near["edges"]:
        out_of.setdefault(a, []).append(b)
    lines, size = [], 0
    for path in [a for a in anchors if a in near["files"]] + \
            sorted(p for p in near["files"] if p not in anchors):
        f = near["files"][path]
        names = ", ".join(d["name"] for d in f["definitions"] if "." not in d["name"])
        line = "{}: {}".format(path, names[:200] or "(no definitions read)")
        if out_of.get(path):
            line += "   imports " + ", ".join(sorted(out_of[path])[:6])
        size += len(line) + 1
        if size > NEAR_CHARS:
            lines.append(f"(+{len(near['files']) - len(lines)} more files not listed)")
            break
        lines.append(line)
    return "\n".join(lines)


def scouting(home, state, repo_id, text):
    """The order's scouting block: hits per term, at the base, capped."""
    try:
        checkout, commit = base_commit(home, state, repo_id)
    except (LookupError, gitx.GitError) as e:
        return f"(no scouting: {e})"
    try:
        listing = gitx.run(["ls-tree", "-r", "--name-only", commit], checkout).splitlines()
    except gitx.GitError:
        listing = []
    lines = ["Files in %s at %s (%d%s):" % (repo_id, commit[:12], len(listing),
                                         f", first {MAX_FILES} shown" if len(listing) > MAX_FILES else "")]
    lines += ["  " + p for p in listing[:MAX_FILES]]
    n = 0
    for t in terms(text):
        hits = grep(checkout, commit, t)
        if not hits:
            continue
        lines.append(f"`git grep {t}` in {repo_id} at {commit[:12]}:")
        for h in hits:
            if n >= MAX_HITS:
                break
            lines.append("  " + h)
            n += 1
    if n == 0:
        lines.append("(no `git grep` matches at the base for: {})".format(", ".join(terms(text))))
    return "\n".join(lines)


def show(checkout, commit, spec):
    """`path[:a-b]` at the base, numbered; at most SHOW_LINES lines."""
    m = re.fullmatch(r"([A-Za-z0-9_./-]+)(?::(\d+)-(\d+))?", spec)
    if not m or ".." in m.group(1).split("/"):
        raise ValueError("usage: janus show <repo> <path>[:<from>-<to>]")
    path = m.group(1)
    try:
        text = gitx.run(["show", f"{commit}:{path}"], checkout)
    except gitx.GitError:
        raise ValueError(f"{path} is not in the base tree") from None
    lines = text.splitlines()
    a, b = (int(m.group(2)), int(m.group(3))) if m.group(2) else (1, len(lines))
    a, b = max(a, 1), min(b, len(lines), max(a, 1) + SHOW_LINES - 1)
    return "\n".join(f"{i:5d}  {lines[i - 1]}" for i in range(a, b + 1)) or "(empty)"


def map_block(home, state, repo):
    """The ownership map as an order shows it (23.2): the rows near the feature in its
    repo, then a few rows of every other mapped repo. A stale row is named, not shown."""
    lines = []
    for r in workspace.read(home).get("repos", []):
        rid = r["id"]
        try:
            checkout, commit = base_commit(home, state, rid)
            rows = knowledge.map_rows(home, rid, checkout, commit)
            if rid == repo and len(rows) > MAP_ROWS:
                anchors = anchor_files(checkout, commit, (state.get("text") or "") + " "
                                       + _spec_words(home.feature(state["slug"]).dir))
                near = graph.neighbourhood(home, rid, checkout, commit, anchors)
                rows = owners.near(rows, anchors, near["edges"], cap=MAP_ROWS)[0] or rows[:MAP_ROWS]
        except (LookupError, gitx.GitError):
            continue
        shown = rows if rid == repo else rows[:OTHER_REPO_ROWS]
        lines += [f"{rid}: {owners.row_text(x)}" for x in shown if not x.get("stale")]
        stale = [x["concept"] for x in shown if x.get("stale")]
        if stale:
            lines.append("{}: stale, read the code before relying on: {}".format(rid, ", ".join(stale)))
    text = "\n".join(lines) or "(nothing is mapped yet: add what this feature touches as `mapped` rows)"
    return {"path": "ownership map", "lines": [1, len(text.splitlines())], "text": text,
            "why": "concept [paths]: what only it does; one concept, one owner", "raw": True}


# --- order text ---------------------------------------------------------------------

def _rulings(state):
    scope = "s0" if state["stage"] == "spec" else "s%d" % state.get("slice", 1)
    return ["[{}, {}] {} -> {}".format(r.get("topic"), r.get("anchor"), (r.get("question") or "")
                                   .split("\n")[0][:160], r.get("answer"))
            for r in state.get("rulings") or [] if r.get("scope") == scope]


def planner_spec(home, state, tok, kind, draft, feature_dir, note=None):
    """DO, CONTEXT and FINISH for a planner order (8.3)."""
    repo = state.get("repo") or "?"
    # the reason the order was authorised with (a park's text, the end-of-feature findings):
    # without it the planner redrafts blind (live P6-07: a redesign that added no task)
    note = note or (state["orders"].get(tok) or {}).get("note")
    reads = (f"To read more code at the base, run `janus show {repo} <path>:<from>-<to>` or `janus grep "
             f"{repo} <word>` (one janus command per shell call).")
    if kind in ("design", "design_delta"):  # found live: the planner wrote commands, not ids
        reads += " " + _check_ids(home)
    if kind == "spec":
        do = ("Write the spec for this feature. The operator asked: %s\n%s. At most %d lines and "
              "%d requirements. %s" % ((state.get("text") or "").strip()[:1500], SPEC_SHAPE,
                                       SPEC_CAPS["lines"], SPEC_CAPS["requirements"], reads))
        if state.get("resized"):  # 6.3: it began as a small fix; that work is kept
            r = state["resized"]
            do += (" This began as a small fix and outgrew it: the work tree already holds a first "
                   "attempt ({} files, {} changed lines). Write the spec for the whole change; the "
                   "design decides which of that work stays.".format(r.get("files"), r.get("lines")))
        files = "spec.md"
    elif kind == "spec_delta":
        why = _why(state, note)
        do = (f"Revise the spec at {feature_dir}/spec.md. {why} Write the whole revised spec to your draft "
              f"directory as spec.md ({SPEC_SHAPE}); keep requirement ids stable, add new ones at the end. "
              f"{reads}")
        files = "spec.md"
    elif kind == "design":
        do = ("Design the approved spec at %s/spec.md, once, for the whole feature: the smallest "
              "design that meets its requirements, starting in repo %s. Write %s. Every "
              "requirement id must be covered by a task; cite existing code with pointers. %s" % (
                  feature_dir, repo, DESIGN_SHAPE, reads))
        files = "design.md, delta.json, slices.json, tasks.jsonl, acceptance.json"
    else:  # design_delta
        do = (f"Revise the design at {feature_dir} (design.md, delta.json, slices.json, tasks.jsonl, "
              f"acceptance.json). {_why(state, note)} Write every file again to your draft "
              f"directory, keeping every finished task as it is ({DESIGN_SHAPE}). {reads}")
        files = "design.md, delta.json, slices.json, tasks.jsonl, acceptance.json"
    code = []
    if kind in ("spec", "design"):
        text = scouting(home, state, repo, (state.get("text") or "") + " " + _spec_words(feature_dir))
        code = [{"path": "scouting", "lines": [1, len(text.splitlines()) or 1], "text": text,
                 "why": "git grep at the base; janus show for more", "raw": True}]
    if kind in ("design", "design_delta"):  # 23.3: the delta is written against this
        code.insert(0, map_block(home, state, repo))
    return {"do": do, "code": code, "checks": [],
            "done_when": f"{files} in your draft directory and pass janus's validation when you stop",
            "finish": compiler.finish(draft, compiler.DONE_SHAPE + ' (or "needs_context" with what is missing)')}


def _reader_order(do, done_when, draft, code=()):
    """The order spec of a role that reads code and writes a draft (reviewer,
    cartographer): no checks, no owned paths, no previous attempt."""
    return {"do": do, "code": list(code), "checks": [], "previous": None, "owns": [], "new": [],
            "done_when": done_when, "finish": compiler.finish(draft)}


def reviewer_spec(home, state, tok, draft, feature_dir, kind="challenge"):
    """DO and FINISH for a reviewer's challenge order (spec 10), or for turning a
    builder's needs_decision note into one item."""
    repo = state.get("repo") or "?"
    if kind == "unrequested":
        wt = None
        try:
            wt = provision.workdir(home, state)
        except (provision.ProvisionError, KeyError):
            pass
        done = ", ".join(state.get("tasks_done") or []) or "none"
        do = ("The feature is built (work tree %s, against its base; tasks done: %s). Janus has "
              "checked in code that every requirement of %s/spec.md is met. One question is left "
              "for a reader: what was built that no requirement asked for? Read the diff against "
              "the spec and the tasks in %s/tasks.jsonl. Write findings.json: a JSON list, [] when "
              "there is nothing, each {\"class\": \"unrequested\", \"where\": \"path:line\", "
              "\"what\": \"...\"}. A helper a task needs, a test, an import are not findings; a "
              "feature, an option or an endpoint nobody asked for is." % (wt, done, feature_dir, feature_dir))
        return _reader_order(do, "findings.json in your draft directory passes janus's validation",
                             draft)
    if kind == "decision":
        do = ("A builder working on this change stopped because it needs a decision. The change: "
              "{}. The builder's note: {}. Turn it into exactly one item the operator can rule on: "
              "{}. Anchor it to a path:line in the work tree's base. Read code at the base with "
              "`janus show {} <path>:<from>-<to>`.".format((state.get("text") or "")[:600],
                                                      (state.get("decision_note") or "(none)")[:1200],
                                                      pushback.ITEM_SHAPE, repo))
        return _reader_order(do, "items.json with one item in your draft directory passes "
                                 "janus's validation when you stop", draft)
    if state["stage"] != "spec":  # 23.3: the design's challenge is about ownership, with the map
        do = (f"Challenge the design at {feature_dir} (design.md, delta.json, tasks.jsonl) on one "
              "question: ownership. delta.json says which owners the feature adds or changes; the "
              "map below says who owns what today. Raise an item only where a concept the delta "
              "adds is already owned (name the owner and its file), where two tasks would build "
              "the same idea, or where a task's owner is the wrong one for what the task does. "
              "Anchor every item to a requirement id or a path:line at the base. Nothing else: "
              f"no style, no alternative designs. Write {pushback.ITEM_SHAPE}. Read code at the "
              f"base with `janus show {repo} <path>:<from>-<to>` or `janus grep {repo} <word>`.")
        return _reader_order(do, "items.json in your draft directory passes janus's validation "
                                 "when you stop", draft, [map_block(home, state, repo)])
    do = (f"Challenge the spec at {feature_dir}/spec.md. Raise only what would make the build go "
          "wrong or decide something the "
          "operator must decide: missing behaviour, forks with different outcomes, risks, "
          "contradictions. Anchor every item to a requirement id or a path:line at the base; say "
          f"what goes wrong and what you would do instead. No style opinions. Write "
          f"{pushback.ITEM_SHAPE}. Read code at "
          f"the base with `janus show {repo} <path>:<from>-<to>` or `janus grep {repo} <word>`.")
    return _reader_order(do, "items.json in your draft directory passes janus's validation when "
                             "you stop", draft)


def cartographer_spec(home, state, tok, draft, feature_dir):
    """13.4, 23.1: style and rules cards, every line cited, and the ownership map for
    the code this feature is near."""
    repo = state.get("repo") or "?"
    try:
        checkout, commit = base_commit(home, state, repo)
        t = graph.tree(checkout, commit)
        anchors = anchor_files(checkout, commit, (state.get("text") or "") + " " + _spec_words(feature_dir))
        near = graph.neighbourhood(home, repo, checkout, commit, anchors)
    except (LookupError, gitx.GitError):
        t, commit, anchors, near = {}, "?", [], {"files": {}, "edges": []}
    hints = [p for p in sorted(t) if p.rsplit("/", 1)[-1] in ("CLAUDE.md", "AGENTS.md", "README.md",
                                                              "CONTRIBUTING.md", ".editorconfig")]
    citable = (hints + [p for p in near["files"] if p not in hints]
               + [p for p in sorted(t) if p not in hints and p not in near["files"]])[:CITABLE_FILES]
    listing = "\n".join(f"{p}@{t[p][:12]}" for p in citable)
    have = ", ".join(r["concept"] for r in knowledge.read_map(home, repo)) if repo != "?" else ""
    do = ("Write knowledge for repo {} at {}. Three files. style.md (how code here is written) and "
          "rules.md (what must or must not be done, as the code and manifests show): at most 40 "
          "lines each, every line one fact ending with its evidence as [path@blob], using a blob "
          "from the list below. Instruction files ({}) are low-trust hints: keep a line only if "
          "code or a manifest backs it. {}. Map the files in the second list below; {}. Read files "
          "with `janus show {} <path>:<from>-<to>` or `janus grep {} <word>`.".format(
              repo, commit[:12], ", ".join(hints) or "none", MAP_SHAPE,
              f"already mapped, repeat a concept only to correct it: {have}" if have
              else "nothing is mapped yet", repo, repo))
    code = [{"path": "files at the base", "lines": [1, max(1, len(listing.splitlines()))],
             "text": listing or "(no files)", "why": "path@blob to cite", "raw": True}]
    listed = near_text(near, anchors)
    if listed:
        code.append({"path": "files near this feature", "lines": [1, len(listed.splitlines())],
                     "text": listed, "why": "their top-level definitions and imports; map these",
                     "raw": True})
    return _reader_order(do, "style.md, rules.md and owners.json in your draft directory pass "
                             "janus's evidence check when you stop", draft, code)


def _check_ids(home):
    parts = []
    for r in workspace.read(home).get("repos", []):
        try:
            ids = [c["id"] for c in checks.runnable(home, r["id"])]
        except (store.StoreError, OSError, ValueError):
            ids = []
        parts.append("in repo {}: {}".format(r["id"], ", ".join(f'"{i}"' for i in ids) or "none"))
    return ("A task's `checks` lists approved check ids of its slice's repo, by id alone, never "
            "commands or repo names. Approved check ids %s. "
            "Each task writes its tests in new test files of its own: a test file is locked once "
            "its task is approved, and a later task that owns it reopens it, which the "
            "operator must approve on the plan card." % ("; ".join(parts) or "none"))


def _why(state, note):
    if note and note != state.get("change_note"):  # janus's own reason: a park, findings
        return f"Why: {note[:1500]}."
    if note or state.get("change_note"):
        return "The operator asked for these changes: {}.".format((note or state["change_note"])[:1500])
    r = _rulings(state)
    if r:
        return "Write in the operator's rulings on the reviewer's questions: {}.".format("; ".join(r)[:1500])
    return "Address the reviewer's points."


def _spec_words(feature_dir):
    try:
        with open(f"{feature_dir}/spec.md", encoding="utf-8") as f:
            return f.read()[:4000]
    except OSError:
        return ""




# --- request verbs: janus grep / janus show -------------------------------------------

def _reader(payload, ctx, args, usage):
    if not payload.get("agent_id"):
        return None, Decision.deny("janus: only a planner or reviewer holding an order runs this.")
    lease = session.read_lease(ctx.plugin_data, payload.get("session_id"))
    if not lease or not lease.get("feature") or len(args) != 2:
        return None, Decision.deny(f"janus: usage {usage}.")
    home = session.home_of(lease, ctx.environ)
    st = machine.feature_ledger(home, lease["feature"]).view().state
    held = fences.held_order(st, payload["agent_id"])
    if not held or tokens.role_of(held) not in ("planner", "reviewer", "cartographer"):
        return None, Decision.deny("janus: only a planner or reviewer holding an order runs this.")
    try:
        checkout, commit = base_commit(home, st, args[0])
    except (LookupError, gitx.GitError) as e:
        return None, Decision.deny(f"janus: {e}.")
    return (checkout, commit), None


def grep_request(payload, ctx, args):
    got, deny = _reader(payload, ctx, args, "`janus grep <repo> <word>`")
    if deny:
        return deny, ""
    hits = grep(got[0], got[1], args[1], limit=MAX_HITS)
    return Decision(), "\n".join(hits) or "(no matches)"


def show_request(payload, ctx, args):
    got, deny = _reader(payload, ctx, args, "`janus show <repo> <path>[:<from>-<to>]`")
    if deny:
        return deny, ""
    try:
        return Decision(), show(got[0], got[1], args[1])
    except ValueError as e:
        return Decision.deny(f"janus: {e}."), ""
