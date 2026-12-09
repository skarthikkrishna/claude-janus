"""Rendering (spec 7.5, 9.1, 19 row 0.4; P1-12): card input within the question
tool's limits, card digests, status text, the status line with its verbs, and the
operator's surface, which decides where status can go.

Probe 0.4: `systemMessage` reaches the operator on the terminal and nobody on
desktop (IDE assumed as desktop). So the status line goes to `systemMessage` only
on a known terminal; everywhere else verbs must also appear in card text and
`janus status`.
"""
import json
import os

MAX_QUESTIONS, MIN_OPTIONS, MAX_OPTIONS, MAX_HEADER = 4, 2, 4, 12
MAX_QUESTION_CHARS = 900   # janus's own cap: the digest rides in the question text
MAX_LABEL_CHARS = 60
MAX_DESCRIPTION_CHARS = 200
TERMINAL, DESKTOP, IDE, HEADLESS, UNKNOWN = "terminal", "desktop", "ide", "headless", "unknown"


class RenderError(ValueError):
    pass


# --- the question tool's input ------------------------------------------------------

def question(header, text, options):
    """options: [(label, description)]."""
    return {"question": text, "header": header,
            "options": [{"label": l, "description": d} for l, d in options],
            "multiSelect": False}


def tool_input(questions):
    doc = {"questions": list(questions)}
    validate(doc)
    return doc


def validate(doc):
    """The tool's limits [probed from its schema, 2.1.332] plus janus's own caps."""
    qs = doc.get("questions")
    if not isinstance(qs, list) or not 1 <= len(qs) <= MAX_QUESTIONS:
        raise RenderError(f"a card has 1 to {MAX_QUESTIONS} questions")
    texts = set()
    for q in qs:
        h, t, opts = q.get("header", ""), q.get("question", ""), q.get("options")
        if not h or len(h) > MAX_HEADER:
            raise RenderError(f"header {h!r} must be 1 to {MAX_HEADER} characters")
        if not t or len(t) > MAX_QUESTION_CHARS:
            raise RenderError(f"question text must be 1 to {MAX_QUESTION_CHARS} characters")
        if t in texts:
            raise RenderError("question texts must differ (answers are keyed by them)")
        texts.add(t)
        if not isinstance(opts, list) or not MIN_OPTIONS <= len(opts) <= MAX_OPTIONS:
            raise RenderError(f"{h}: {MIN_OPTIONS} to {MAX_OPTIONS} options")
        labels = [o.get("label", "") for o in opts]
        if len(set(labels)) != len(labels) or not all(labels):
            raise RenderError(f"{h}: labels must be unique and non-empty")
        for o in opts:
            if len(o["label"]) > MAX_LABEL_CHARS or len(o.get("description", "")) > MAX_DESCRIPTION_CHARS:
                raise RenderError("{}: option {!r} too long".format(h, o["label"]))
        if q.get("multiSelect"):
            raise RenderError("janus cards are single-choice")
    return doc


def canonical(doc):
    """The card's canonical JSON (9.1): what is hashed and compared."""
    return json.dumps(validate(doc), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


# --- digests --------------------------------------------------------------------

def clip(text, limit):
    """Shorten for display with a visible marker. Cards only: orders never truncate."""
    text = text.strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def digest_diff(files, branch, message_first_line, *, max_files=6, checks=None, drift=None,
                notes=None):
    """files: [(path, added, removed)]. checks, drift: ship prep's notes (17.4);
    notes: acknowledged compatibility notes, when there are any."""
    added = sum(a for _, a, _ in files)
    removed = sum(r for _, _, r in files)
    lines = ["%d file%s, +%d −%d, on %s" % (len(files), "" if len(files) == 1 else "s",
                                           added, removed, branch)]
    for path, a, r in files[:max_files]:
        lines.append("  %s  +%d −%d" % (path, a, r))
    if len(files) > max_files:
        lines.append("  … and %d more" % (len(files) - max_files))
    lines.append("Commit message: %s" % (message_first_line or "(none drafted)"))
    if checks:
        lines.append(f"Checks at this tree: {checks}")
    if drift:
        lines.append(f"Base: {drift}")
    for n in notes or []:
        lines.append(f"Compatibility: {n}")
    return "\n".join(lines)


def digest_repos(rows):
    """Registration digest; rows are workspace.effective() entries."""
    lines = []
    for r in rows:
        bits = [r["id"], r.get("remote") or "no remote",
                "base %s" % (r.get("default_branch") or "?"), r.get("role", "service")]
        if r.get("set_fields"):
            bits.append("set: " + ", ".join(r["set_fields"]))
        line = " · ".join(bits)
        if r.get("needs"):
            line += "  NEEDS " + " ".join(f"`set {n}: <repo> <value>`" for n in r["needs"])
        lines.append(line)
    return "\n".join(lines) or "No repositories found. Stage one with `set path: <dir>`."


PARK_TEXT = {
    "default_branch": "The work tree is on the default branch or detached. Switch it back, then re-check.",
    "env_blocked": "Setting up the work tree failed.",
    "fetch_stale": "No recent successful fetch of the base.",
    "resize": "This change is bigger than a small fix allows.",
    "operator_stop": "Stopped on your request.",
    "commit_failed": "The commit did not go through.",
    "changed_since_evaluation": "The tree to commit is not the tree that was checked.",
    "denials": "The session kept trying something janus does not allow.",
}


def digest_park(reason, stage, detail=""):
    text = "Parked at {}: {}".format(stage, PARK_TEXT.get(reason, reason.replace("_", " ") + "."))
    return text + ("\n" + detail if detail else "")


# --- the eval card (plan 4.10, spec 11.5, 17.4, 17.5) ------------------------------

def weak_tests_line(paths):
    return "Tripwire: fewer assertions than tests in {}{}".format(
        ", ".join(paths[:3]), f" +{len(paths) - 3} more" if len(paths) > 3 else "")


def eval_card(d):
    """Text the CLI prints for the operator when a change lands (`janus commit` at
    done, and `janus card <feature>` afterwards): what landed, what is now testable
    and how to try it, where the work tree is, who committed it and how to push,
    main-checkout changes seen while the builder worked, and what the kept work
    tree blocks. Plain text, not a question: nothing on it is answered."""
    files = d.get("files") or []
    added = sum(a for _, a, _ in files)
    removed = sum(r for _, _, r in files)
    branch = d.get("branch") or "?"
    lines = ["janus eval, for the operator · {} {} · repo {}".format(
                 d.get("feature") or "?", d.get("slug") or "?", d.get("repo") or "?"),
             "Landed: %d file%s, +%d −%d, on %s" % (len(files), "" if len(files) == 1 else "s",
                                                    added, removed, branch)]
    for path, a, r in files[:6]:
        lines.append("  %s  +%d −%d" % (path, a, r))
    if len(files) > 6:
        lines.append("  … and %d more" % (len(files) - 6))
    if d.get("checks"):
        lines.append("Checks at this tree: {}".format(d["checks"]))
    wt = d.get("worktree")
    for cmd in (d.get("try") or [])[:3]:  # the operator's, in their own terminal
        lines.append(f"To try it yourself, in your terminal: cd '{wt}' && {cmd}")
    if wt:
        lines.append(f"Work tree: {wt}")
    if d.get("commit"):
        lines.append("Committed as {} on {}: {} (by {})".format(
            d.get("committer") or "your git identity", branch, d["commit"][:12],
            d.get("by") or "operator"))
        if d.get("remote"):
            lines.append("Janus never pushes; when ready: git push -u {} {}".format(d["remote"], branch))
    else:
        lines.append("Not committed yet.")
    if d.get("checkout_changed"):
        ch = d["checkout_changed"]
        lines.append("Your main checkout changed while the builder worked: {}{}".format(
            ", ".join(ch[:8]), " …" if len(ch) > 8 else ""))
    if d.get("uncalibrated"):
        lines.append("Uncalibrated: {}".format(", ".join(d["uncalibrated"])))
    if d.get("weak_tests"):
        lines.append(weak_tests_line(d["weak_tests"]))
    if wt and not d.get("cleaned"):
        lines.append("While the work tree exists, {} cannot be checked out in your main "
                     "checkout; `janus clean {}` removes it (the branch stays).".format(
                         branch, d.get("slug") or "<feature>"))
    return "\n".join(lines)


# --- status ----------------------------------------------------------------------

VERBS = {
    None: ["/janus <what to change>"],
    "setup": ["set check: <argv>", "stop"],
    "prepare": ["status", "stop"],
    "build": ["status", "stop"],
    "diff_review": ["set message: <text>", "scope: <text>", "stop"],
    "ship_prep": ["janus ship <feature>", "status", "stop"],
    "parked": ["status"],
    "spec": ["status", "scope: <text>", "refresh knowledge", "stop"],
    "design": ["status", "scope: <text>", "refresh knowledge", "stop"],
    "slice_ready": ["status", "refresh knowledge", "stop"],
    "awaiting_external": ["status", "stop"],
    "done": ["janus clean <feature>", "/janus new <what to change>"],
    "abandoned": ["/janus new <what to change>"],
}


def verbs_for(state):
    if state.get("feature") is None:
        return VERBS[None]
    return VERBS.get("parked" if state.get("park") else state.get("stage"), ["status", "stop"])


def where(state):
    """Where a feature stands, in one phrase: its stage, and its park if any."""
    park = " (parked: {})".format(state["park"]["reason"]) if state.get("park") else ""
    return "{}{}".format(state.get("stage"), park)


def status_line(state, next_text):
    """One line; always ends with the verbs that make sense now (7.5)."""
    if state.get("feature") is None:
        head = "janus: no feature"
    else:
        head = "janus {} · {} · next: {}".format(state["slug"], where(state), next_text)
    return "{}  |  {}".format(head, " · ".join(verbs_for(state)))


def status_text(features, workspace_name, next_of, pending=None):
    """`janus status`. features: [(slug, state)]; next_of(state) -> text; pending: the
    workspace ledger's next action (a register or intake card), if any."""
    if not features:
        nxt = f"next: {pending}\n" if pending else ""
        return f"no open feature in workspace {workspace_name}\n{nxt}verbs: /janus <what to change>\n"
    out = []
    for slug, st in features:
        out.append("{} ({})  stage {}\n  next: {}\n  verbs: {}\n".format(
            slug, st["feature"], where(st), next_of(st), " · ".join(verbs_for(st))))
    return "".join(out)


# --- surface ----------------------------------------------------------------------

def surface(environ=None, transcript_path=None):
    """Where the operator sits: CLAUDE_CODE_ENTRYPOINT, else the transcript's entrypoint."""
    environ = os.environ if environ is None else environ
    ep = (environ.get("CLAUDE_CODE_ENTRYPOINT") or _transcript_entrypoint(transcript_path) or "").lower()
    if ep == "cli":
        return TERMINAL
    if ep == "claude-desktop":
        return DESKTOP
    if "vscode" in ep or "jetbrains" in ep or "ide" in ep:
        return IDE
    if ep.startswith("sdk"):
        return HEADLESS
    return UNKNOWN


def _transcript_entrypoint(path):
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(tail):
        try:
            ep = json.loads(line).get("entrypoint")
        except ValueError:
            continue
        if ep:
            return ep
    return None


def status_message(surface_name, line):
    """The systemMessage to send, or '' where it would reach nobody (0.4)."""
    return line if surface_name == TERMINAL else ""
