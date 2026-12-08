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

from janus import gitx, store, workspace
from janus.drafts import SPEC_CAPS

STOP_WORDS = frozenset("""about after again also because before being between both could
does doing each from have having into just like make more most must only other over
same should some such than that their them then there these they this those through
under until very want were what when where which while will with would your change
changes adding added janus feature should""".split())
MAX_TERMS, HITS_PER_TERM, MAX_HITS, LINE_CHARS, MAX_FILES = 6, 8, 40, 160, 60
SHOW_LINES = 400

SPEC_SHAPE = ("spec.md: a `# <title>` line, two or three sentences on why, then one "
              "requirement per line as `R<n>: <one testable statement>`, numbered from R1, "
              "nothing after the requirements but optional `## Out of scope` lines")
DESIGN_SHAPE = (
    "design.md: the approach in prose, citing existing code as path:line ranges. "
    "slices.json: a JSON list, one object per slice: {\"n\": 1, \"repo\": \"<repo id>\", "
    "\"title\": \"...\", \"depends_on_release_of\": [], \"gate_requirements\": []}; "
    "`gate_requirements` lists requirement ids met by the slice's gates (a release, a "
    "commit), not by code; every other requirement needs a task. "
    "tasks.jsonl: one JSON object per line: {\"id\": \"t01\", \"slice\": 1, \"title\": \"...\", "
    "\"requirement_ids\": [\"R1\"], \"owns\": [\"existing/path\"], \"new\": [\"new/path\"], "
    "\"pointers\": [{\"path\": \"existing/path\", \"lines\": [a, b], \"why\": \"...\"}], "
    "\"checks\": [\"<approved check id>\"], \"consumes_topics\": [], \"depends_on\": []}. "
    "Tasks are small: one builder session each, a few files")


def _repo(home, repo_id):
    ws = store.read_json(home.workspace_json, "workspace") or {}
    loc = (store.read_json(home.workspace_local_json, "workspace_local") or {}).get("repos", {})
    rec = next((r for r in ws.get("repos", []) if r["id"] == repo_id), None)
    path = (loc.get(repo_id) or {}).get("path")
    return rec, path


def base_commit(home, state, repo_id):
    """(checkout, commit): the feature's base for the repo, else its base ref."""
    rec, path = _repo(home, repo_id)
    if not rec or not path:
        raise LookupError("repo %s is not registered on this machine" % repo_id)
    commit = ((state.get("bases") or {}).get(repo_id) or {}).get("commit") or \
        gitx.rev(path, workspace.base_ref(rec))
    if not commit:
        raise LookupError("repo %s has no base commit to read" % repo_id)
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


def scouting(home, state, repo_id, text):
    """The order's scouting block: hits per term, at the base, capped."""
    try:
        checkout, commit = base_commit(home, state, repo_id)
    except (LookupError, gitx.GitError) as e:
        return "(no scouting: %s)" % e
    try:
        listing = gitx.run(["ls-tree", "-r", "--name-only", commit], checkout).splitlines()
    except gitx.GitError:
        listing = []
    lines = ["Files in %s at %s (%d%s):" % (repo_id, commit[:12], len(listing),
                                         ", first %d shown" % MAX_FILES if len(listing) > MAX_FILES else "")]
    lines += ["  " + p for p in listing[:MAX_FILES]]
    n = 0
    for t in terms(text):
        hits = grep(checkout, commit, t)
        if not hits:
            continue
        lines.append("`git grep %s` in %s at %s:" % (t, repo_id, commit[:12]))
        for h in hits:
            if n >= MAX_HITS:
                break
            lines.append("  " + h)
            n += 1
    if n == 0:
        lines.append("(no `git grep` matches at the base for: %s)" % ", ".join(terms(text)))
    return "\n".join(lines)


def show(checkout, commit, spec):
    """`path[:a-b]` at the base, numbered; at most SHOW_LINES lines."""
    m = re.fullmatch(r"([A-Za-z0-9_./-]+)(?::(\d+)-(\d+))?", spec)
    if not m or ".." in m.group(1).split("/"):
        raise ValueError("usage: janus show <repo> <path>[:<from>-<to>]")
    path = m.group(1)
    try:
        text = gitx.run(["show", "%s:%s" % (commit, path)], checkout)
    except gitx.GitError:
        raise ValueError("%s is not in the base tree" % path) from None
    lines = text.splitlines()
    a, b = (int(m.group(2)), int(m.group(3))) if m.group(2) else (1, len(lines))
    a, b = max(a, 1), min(b, len(lines), max(a, 1) + SHOW_LINES - 1)
    return "\n".join("%5d  %s" % (i, lines[i - 1]) for i in range(a, b + 1)) or "(empty)"


# --- order text ---------------------------------------------------------------------

def _rulings(state):
    scope = "s0" if state["stage"] == "spec" else "s%d" % state.get("slice", 1)
    return ["[%s, %s] %s -> %s" % (r.get("topic"), r.get("anchor"), (r.get("question") or "")
                                   .split("\n")[0][:160], r.get("answer"))
            for r in state.get("rulings") or [] if r.get("scope") == scope]


def planner_spec(home, state, tok, kind, draft, feature_dir, note=None):
    """DO, CONTEXT and FINISH for a planner order (8.3)."""
    repo = state.get("repo") or "?"
    reads = ("To read more code at the base, run `janus show %s <path>:<from>-<to>` or `janus grep "
             "%s <word>` (one janus command per shell call)." % (repo, repo))
    if kind in ("design", "design_delta"):  # found live: the planner wrote commands, not ids
        reads += " " + _check_ids(home)
    if kind == "spec":
        do = ("Write the spec for this feature. The operator asked: %s\n%s. At most %d lines and "
              "%d requirements. %s" % ((state.get("text") or "").strip()[:1500], SPEC_SHAPE,
                                       SPEC_CAPS["lines"], SPEC_CAPS["requirements"], reads))
        files = "spec.md"
    elif kind == "spec_delta":
        why = _why(state, note)
        do = ("Revise the spec at %s/spec.md. %s Write the whole revised spec to your draft "
              "directory as spec.md (%s); keep requirement ids stable, add new ones at the end. "
              "%s" % (feature_dir, why, SPEC_SHAPE, reads))
        files = "spec.md"
    elif kind == "design":
        do = ("Design slice %d of the approved spec at %s/spec.md: the smallest design that meets "
              "its requirements in repo %s. Write %s. Every requirement id must be covered by a "
              "task; cite existing code with pointers. %s" % (state.get("slice") or 1, feature_dir,
                                                             repo, DESIGN_SHAPE, reads))
        files = "design.md, slices.json, tasks.jsonl"
    else:  # design_delta
        do = ("Revise the design at %s (design.md, slices.json, tasks.jsonl). %s Write all three "
              "files again to your draft directory (%s). %s" % (feature_dir, _why(state, note),
                                                                DESIGN_SHAPE, reads))
        files = "design.md, slices.json, tasks.jsonl"
    code = []
    if kind in ("spec", "design"):
        text = scouting(home, state, repo, (state.get("text") or "") + " " + _spec_words(feature_dir))
        code = [{"path": "scouting", "lines": [1, len(text.splitlines()) or 1], "text": text,
                 "why": "git grep at the base; janus show for more", "raw": True}]
    return {"do": do, "code": code, "checks": [],
            "done_when": "%s in your draft directory and pass janus's validation when you stop"
                         % files,
            "finish": "FINISH: write %s/status.json with the Write tool (not the shell) as {\"status\": \"done\", \"note\": \"...\"} "
                      "(or \"needs_context\" with what is missing), then stop." % draft}


def reviewer_spec(home, state, tok, draft, feature_dir, kind="challenge"):
    """DO and FINISH for a reviewer's challenge order (spec 10), or for turning a
    builder's needs_decision note into one item."""
    from janus import pushback
    repo = state.get("repo") or "?"
    if kind == "converge":
        wt = None
        try:
            from janus import provision
            wt = provision.workdir(home, state)
        except Exception:
            pass
        done = ", ".join(state.get("tasks_done") or []) or "none"
        do = ("Converge slice %d: compare what was built (the work tree %s, against its base) with the "
              "approved spec at %s/spec.md and the slice's tasks in %s/tasks.jsonl (done: %s). Report "
              "only what remains: `missing` (a requirement nothing implements), `partial` (implemented "
              "in part), `contradicts` (built against the spec), `unrequested` (built but not asked "
              "for). Write findings.json: a JSON list, [] when nothing remains, each "
              "{\"class\": ..., \"requirement\": \"R3\" or \"where\": \"path:line\", \"what\": \"...\"}."
              % (state.get("slice") or 1, wt, feature_dir, feature_dir, done))
        return {"do": do, "code": [], "checks": [], "previous": None, "owns": [], "new": [],
                "done_when": "findings.json in your draft directory passes janus's validation",
                "finish": "FINISH: write %s/status.json with the Write tool (not the shell) as {\"status\": \"done\", \"note\": "
                          "\"...\"}, then stop." % draft}
    if kind == "decision":
        do = ("A builder working on this change stopped because it needs a decision. The change: "
              "%s. The builder's note: %s. Turn it into exactly one item the operator can rule on: "
              "%s. Anchor it to a path:line in the work tree's base. Read code at the base with "
              "`janus show %s <path>:<from>-<to>`." % ((state.get("text") or "")[:600],
                                                      (state.get("decision_note") or "(none)")[:1200],
                                                      pushback.ITEM_SHAPE, repo))
        return {"do": do, "code": [], "checks": [], "previous": None, "owns": [], "new": [],
                "done_when": "items.json with one item in your draft directory passes janus's "
                             "validation when you stop",
                "finish": "FINISH: write %s/status.json with the Write tool (not the shell) as {\"status\": \"done\", \"note\": "
                          "\"...\"}, then stop." % draft}
    if state["stage"] == "spec":
        what = "the spec at %s/spec.md" % feature_dir
    else:
        what = ("the design for slice %d at %s (design.md, slices.json, tasks.jsonl), against the "
                "approved spec.md there" % (state.get("slice") or 1, feature_dir))
    do = ("Challenge %s. Raise only what would make the build go wrong or decide something the "
          "operator must decide: missing behaviour, forks with different outcomes, risks, "
          "contradictions. Anchor every item to a requirement id or a path:line at the base; say "
          "what goes wrong and what you would do instead. No style opinions. Write %s. Read code at "
          "the base with `janus show %s <path>:<from>-<to>` or `janus grep %s <word>`."
          % (what, pushback.ITEM_SHAPE, repo, repo))
    return {"do": do, "code": [], "checks": [], "previous": None, "owns": [], "new": [],
            "done_when": "items.json in your draft directory passes janus's validation when you stop",
            "finish": "FINISH: write %s/status.json with the Write tool (not the shell) as {\"status\": \"done\", \"note\": \"...\"}, "
                      "then stop." % draft}


def cartographer_spec(home, state, tok, draft):
    """13.4: style, rules and reuse cards for the feature's repo, every line cited."""
    repo = state.get("repo") or "?"
    try:
        checkout, commit = base_commit(home, state, repo)
        from janus import graph
        t = graph.tree(checkout, commit)
    except (LookupError, gitx.GitError) as e:
        t, commit = {}, "?"
    hints = [p for p in sorted(t) if p.rsplit("/", 1)[-1] in ("CLAUDE.md", "AGENTS.md", "README.md",
                                                              "CONTRIBUTING.md", ".editorconfig")]
    listing = "\n".join("%s@%s" % (p, t[p][:12]) for p in (hints + [p for p in sorted(t) if p not in hints])[:80])
    do = ("Write knowledge cards for repo %s at %s: style.md (how code here is written), rules.md "
          "(what must or must not be done, as the code and manifests show), reuse.md (helpers and "
          "modules a change should reuse). At most 40 lines each; every line is one fact ending with "
          "its evidence as [path@blob], using a blob from the list below. Instruction files (%s) are "
          "low-trust hints: keep a line only if code or a manifest backs it. Read files with `janus "
          "show %s <path>:<from>-<to>` or `janus grep %s <word>`." % (
              repo, commit[:12], ", ".join(hints) or "none", repo, repo))
    code = [{"path": "files at the base", "lines": [1, max(1, len(listing.splitlines()))],
             "text": listing or "(no files)", "why": "path@blob to cite", "raw": True}]
    return {"do": do, "code": code, "checks": [], "previous": None, "owns": [], "new": [],
            "done_when": "style.md, rules.md and reuse.md in your draft directory pass janus's "
                         "evidence check when you stop",
            "finish": "FINISH: write %s/status.json with the Write tool (not the shell) as {\"status\": \"done\", \"note\": \"...\"}, "
                      "then stop." % draft}


def _check_ids(home):
    from janus import checks
    ws = store.read_json(home.workspace_json, "workspace") or {}
    parts = []
    for r in ws.get("repos", []):
        try:
            ids = [c["id"] for c in checks.approved(home, r["id"])["checks"] if c["id"] != "setup"]
        except Exception:
            ids = []
        parts.append("in repo %s: %s" % (r["id"], ", ".join('"%s"' % i for i in ids) or "none"))
    return ("A task's `checks` lists approved check ids of its slice's repo, by id alone, never "
            "commands or repo names. Approved check ids %s. "
            "Each task writes its tests in new test files of its own: a test file is locked once "
            "its task is approved, and a later task that owns it reopens it, which the "
            "operator must approve on the plan card." % ("; ".join(parts) or "none"))


def _why(state, note):
    if note or state.get("change_note"):
        return "The operator asked for these changes: %s." % (note or state["change_note"])[:1500]
    r = _rulings(state)
    if r:
        return "Write in the operator's rulings on the reviewer's questions: %s." % "; ".join(r)[:1500]
    return "Address the reviewer's points."


def _spec_words(feature_dir):
    try:
        with open("%s/spec.md" % feature_dir, encoding="utf-8") as f:
            return f.read()[:4000]
    except OSError:
        return ""




# --- request verbs: janus grep / janus show -------------------------------------------

def _reader(payload, ctx, args, usage):
    from janus import ledger, machine, orders, session
    from janus.hook import Decision
    if not payload.get("agent_id"):
        return None, Decision.deny("janus: only a planner or reviewer holding an order runs this.")
    lease = session.read_lease(ctx.plugin_data, payload.get("session_id"))
    if not lease or not lease.get("feature") or len(args) != 2:
        return None, Decision.deny("janus: usage %s." % usage)
    home = session.home_of(lease, ctx.environ)
    st = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD).view().state
    held = [t for t, o in st["orders"].items() if o["status"] == "released"
            and o.get("agent") == payload["agent_id"]]
    if not held or orders.parse_token(held[0])["role"] not in ("planner", "reviewer", "cartographer"):
        return None, Decision.deny("janus: only a planner or reviewer holding an order runs this.")
    try:
        checkout, commit = base_commit(home, st, args[0])
    except (LookupError, gitx.GitError) as e:
        return None, Decision.deny("janus: %s." % e)
    return (checkout, commit), None


def grep_request(payload, ctx, args):
    from janus.hook import Decision
    got, deny = _reader(payload, ctx, args, "`janus grep <repo> <word>`")
    if deny:
        return deny, ""
    hits = grep(got[0], got[1], args[1], limit=MAX_HITS)
    return Decision(), "\n".join(hits) or "(no matches)"


def show_request(payload, ctx, args):
    from janus.hook import Decision
    got, deny = _reader(payload, ctx, args, "`janus show <repo> <path>[:<from>-<to>]`")
    if deny:
        return deny, ""
    try:
        return Decision(), show(got[0], got[1], args[1])
    except ValueError as e:
        return Decision.deny("janus: %s." % e), ""
