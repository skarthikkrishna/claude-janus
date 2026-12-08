"""Pushback (spec 10; P3-03 onward): the reviewer's items, checked in code.

`validate(raw)` is the shape rule: every problem with items.json, so the reviewer
fixes it in one block (more than 3 options is rejected, not cut). `admit(items, ctx)`
is the admission test (a P0/P1 without a resolvable anchor or two distinct outcomes
becomes P2, marked `demoted`) and irreversible forcing (an item in an irreversible
class gets `reversible: false`, and with it loses `You decide`). Pure apart from the
anchor resolver the caller passes in.
"""
import json
import re

SEVERITIES = ("P0", "P1", "P2")
KINDS = ("gap", "fork", "risk", "contradiction")
KEYS = {"topic", "severity", "kind", "anchor", "outcomes", "question", "why", "options",
        "recommend", "reversible"}
MIN_OPTIONS, MAX_OPTIONS = 2, 3
MAX_LABEL = 60
QUESTIONS_PER_CARD = 3
ACCEPT_ALL, GO_THROUGH = "Accept all recommendations", "Go through them"
MORE_HEADER = "More"
MAX_ITEMS = 30
TOPIC = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
REQ = re.compile(r"^R\d+$")
LOC = re.compile(r"^([A-Za-z0-9_./-]+):(\d+)(?:-(\d+))?$")
YOU_DECIDE = "You decide"

# irreversible classes (10 step 4) detectable from an item: paths it names, words it uses
MIGRATION = re.compile(r"(^|/)(migrations?|db/migrate|alembic|flyway|liquibase|changelog)/|\.sql$",
                       re.I)
MIGRATION_WORDS = re.compile(r"\b(migrations?|schema change|alter table|backfill)\b", re.I)
DELETION_WORDS = re.compile(r"\b(delet\w*|drop(s|ped|ping)? (the |a )?(table|column|data)|purg\w*|"
                            r"destroy\w*|erase\w*|remove (the )?(data|records|rows|column|field))\b",
                            re.I)
SURFACE_WORDS = re.compile(r"\b(public api|api|endpoint|exported|contract|wire format|"
                           r"response (shape|field)|field name)\b", re.I)
PATHISH = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+")


def validate(raw):
    """(items, problems) for the text of items.json."""
    try:
        items = json.loads(raw)
    except (TypeError, ValueError):
        return [], ["items.json is not JSON"]
    if not isinstance(items, list):
        return [], ["items.json must be a list of items (an empty list is fine)"]
    out = []
    if len(items) > MAX_ITEMS:
        out.append("items.json has %d items, over %d: raise only what matters" % (len(items), MAX_ITEMS))
    for i, it in enumerate(items, 1):
        where = "item %d" % i
        if not isinstance(it, dict):
            out.append("%s is not an object" % where)
            continue
        for k in sorted(set(it) - KEYS):
            out.append("%s: unknown key %r" % (where, k))
        for k in ("topic", "severity", "kind", "anchor", "question", "why"):
            if not isinstance(it.get(k), str) or not it.get(k).strip():
                out.append("%s: %s must be a non-empty string" % (where, k))
        if isinstance(it.get("topic"), str) and not TOPIC.match(it["topic"]):
            out.append("%s: topic must be a short lower-case slug like retry-semantics" % where)
        if it.get("severity") not in SEVERITIES:
            out.append("%s: severity must be one of %s" % (where, ", ".join(SEVERITIES)))
        if it.get("kind") not in KINDS:
            out.append("%s: kind must be one of %s" % (where, ", ".join(KINDS)))
        if not isinstance(it.get("outcomes"), list) or not all(isinstance(o, str) for o in it["outcomes"]):
            out.append("%s: outcomes must be a list of strings" % where)
        opts = it.get("options")
        if not isinstance(opts, list) or not opts:
            out.append("%s: options must be a non-empty list" % where)
        else:
            if len(opts) > MAX_OPTIONS:
                out.append("%s has %d options; at most %d (janus adds `You decide` itself)"
                           % (where, len(opts), MAX_OPTIONS))
            if len(opts) < MIN_OPTIONS:
                out.append("%s has one option; give at least two real alternatives" % where)
            labels = []
            for o in opts:
                if not isinstance(o, dict) or not isinstance(o.get("label"), str) or not o["label"].strip():
                    out.append("%s: each option needs a label" % where)
                    continue
                labels.append(o["label"].strip())
                if len(o["label"].strip()) > MAX_LABEL:
                    out.append("%s: option label over %d characters: %r" % (where, MAX_LABEL,
                                                                            o["label"][:30]))
            if len(set(labels)) != len(labels):
                out.append("%s: option labels repeat" % where)
            if YOU_DECIDE in labels:
                out.append("%s: do not offer `You decide`; janus adds it" % where)
            rec = it.get("recommend")
            if not isinstance(rec, int) or isinstance(rec, bool) or not 0 <= rec < len(opts):
                out.append("%s: recommend must be the index of one option" % where)
        if not isinstance(it.get("reversible"), bool):
            out.append("%s: reversible must be true or false" % where)
    return (items if not out else []), out


def _anchor_ok(anchor, ctx):
    a = (anchor or "").strip()
    if REQ.match(a):
        return a in set(ctx.get("requirement_ids") or ())
    m = LOC.match(a)
    if m and ctx.get("line_count"):
        n = ctx["line_count"](m.group(1))
        return n is not None and 1 <= int(m.group(2)) <= n
    return False


def _paths(it):
    found = set()
    m = LOC.match((it.get("anchor") or "").strip())
    if m:
        found.add(m.group(1))
    for k in ("question", "why"):
        found |= set(PATHISH.findall(it.get(k) or ""))
    for o in it.get("outcomes") or []:
        found |= set(PATHISH.findall(o))
    return found


def irreversible_class(it, ctx):
    """The irreversible class an item falls in, or None (10 step 4). Declared security
    paths come from the repo record's `security_paths`; the exported-surface class
    uses `external_consumers` until the graph (Phase 4) can name consumers."""
    paths = _paths(it)
    for p in paths:
        for sec in ctx.get("security_paths") or ():
            s = sec.rstrip("/")
            if p == s or p.startswith(s + "/"):
                return "security"
    text = " ".join([it.get("question") or "", it.get("why") or ""] + list(it.get("outcomes") or []))
    if any(MIGRATION.search(p) for p in paths) or MIGRATION_WORDS.search(text):
        return "migration"
    if DELETION_WORDS.search(text):
        return "deletion"
    if ctx.get("external_consumers") and SURFACE_WORDS.search(text):
        return "exported_surface"
    return None


def admit(items, ctx):
    """Admission and forcing, applied to copies. ctx: requirement_ids, line_count(path)
    -> lines or None, security_paths, external_consumers."""
    out = []
    for it in items:
        it = dict(it)
        if it["severity"] in ("P0", "P1"):
            outcomes = {o.strip().lower() for o in it.get("outcomes") or [] if o.strip()}
            if not _anchor_ok(it.get("anchor"), ctx) or len(outcomes) < 2:
                it["demoted_from"] = it["severity"]
                it["severity"] = "P2"
        cls = irreversible_class(it, ctx)
        if cls:
            it["reversible"] = False
            it["irreversible"] = cls
        out.append(it)
    return out


def card_options(it):
    """The labels an item offers on a card: its options, plus `You decide` only when
    it is reversible (9.1)."""
    labels = [o["label"].strip() for o in it["options"]]
    return labels + ([YOU_DECIDE] if it.get("reversible") else [])


ITEM_SHAPE = (
    "items.json: a JSON list (empty if nothing matters), each item {\"topic\": \"short-slug\", "
    "\"severity\": \"P0\" | \"P1\" | \"P2\", \"kind\": \"gap\" | \"fork\" | \"risk\" | "
    "\"contradiction\", \"anchor\": \"R3\" or \"path:line\", \"outcomes\": [\"what happens one way\", "
    "\"what happens the other way\"], \"question\": \"...\", \"why\": \"...\", \"options\": "
    "[{\"label\": \"...\", \"pros\": \"...\", \"cons\": \"...\"}] (2 to 3, labels under 60 "
    "characters; janus adds `You decide`), "
    "\"recommend\": <index of an option>, \"reversible\": true | false}. A P0 or P1 needs a real "
    "anchor and two different outcomes, or it counts as P2")

