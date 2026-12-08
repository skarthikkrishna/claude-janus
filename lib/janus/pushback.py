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


# --- the challenge round (10 steps 3, 5, 6; P3-04) -----------------------------------

def _rank(it):
    return (0 if not it.get("reversible") else 1, SEVERITIES.index(it["severity"]),
            -int(it.get("consumers") or 0), it.get("topic", ""))


def _question(it, n):
    rec = it["options"][it["recommend"]]["label"].strip()
    text = "%s\n%s Recommended: %s.%s" % (it["question"].strip(), it["why"].strip(), rec,
                                         " Cannot be undone easily (%s)." % it["irreversible"]
                                         if it.get("irreversible") else "")
    desc = {o["label"].strip(): ("%s %s" % (("+ " + o["pros"]) if o.get("pros") else "",
                                           ("- " + o["cons"]) if o.get("cons") else "")).strip()[:200]
            for o in it["options"]}
    if it.get("reversible"):
        desc[YOU_DECIDE] = "Janus takes the recommendation and records it as delegated."
    return {"header": "Q%d" % n, "question": text[:900], "options": card_options(it),
            "descriptions": desc, "topic": it["topic"], "anchor": it["anchor"],
            "recommended": rec, "reversible": bool(it.get("reversible"))}


def _ruling(it, origin):
    return {"topic": it["topic"], "anchor": it["anchor"], "severity": it["severity"],
            "answer": it["options"][it["recommend"]]["label"].strip(), "origin": origin,
            "reversible": bool(it.get("reversible")), "question": it["question"][:300]}


def _cards(asked, behind):
    """Cards of up to three questions; a fourth question on the first card when
    reversible P0/P1 items wait behind it. Irreversible items are always asked."""
    cards, queue = [], list(asked)
    while queue:
        chunk, queue = queue[:QUESTIONS_PER_CARD], queue[QUESTIONS_PER_CARD:]
        qs = [_question(it, i + 1) for i, it in enumerate(chunk)]
        cards.append({"labels": qs[0]["options"], "detail": {"questions": qs}})
    if behind:
        topics = ", ".join(sorted({it["topic"] for it in behind}))[:400]
        more = {"header": MORE_HEADER, "question": "%d more point%s (%s). Take the reviewer's "
                "recommendations, or go through them?" % (len(behind), "" if len(behind) == 1 else "s",
                                                         topics),
                "options": [ACCEPT_ALL, GO_THROUGH], "descriptions": {}}
        if not cards:
            cards.append({"labels": more["options"], "detail": {"questions": [more]}})
        elif len(cards[0]["detail"]["questions"]) < 4:
            cards[0]["detail"]["questions"].append(more)
        else:  # never happens with three per card; kept for safety
            cards.append({"labels": more["options"], "detail": {"questions": [more]}})
    return cards


def compose(items, *, closed=(), delegation_reversible=False, previous_anchors=None,
            anchor_text=None):
    """One challenge round: (card or None, record). The record lists what was dropped
    (closed topic, unchanged anchor in a later round), ruled automatically (P2, by
    recommendation), delegated (standing delegation over reversible items), and the
    cards to show, the first being the one issued now; the rest ride in its detail."""
    record = {"dropped": [], "auto": [], "delegated": [], "asked": [], "behind": [],
              "demoted": sum(1 for it in items if it.get("demoted_from"))}
    live = []
    for it in items:
        if it["topic"] in closed:
            record["dropped"].append({"topic": it["topic"], "why": "closed topic"})
            continue
        if previous_anchors is not None and anchor_text is not None and \
                previous_anchors.get(it["anchor"]) == anchor_text(it["anchor"]):
            record["dropped"].append({"topic": it["topic"], "why": "anchor unchanged since the last round"})
            continue
        live.append(it)
    asked, behind = [], []
    for it in sorted(live, key=_rank):
        if it["severity"] == "P2":
            record["auto"].append(_ruling(it, "auto"))
        elif it.get("reversible") and delegation_reversible:
            record["delegated"].append(_ruling(it, "delegated"))
        elif not it.get("reversible") or len(asked) < QUESTIONS_PER_CARD:
            asked.append(it)
        else:
            behind.append(it)
    record["asked"] = [it["topic"] for it in asked]
    record["behind"] = [_ruling(it, "accepted") for it in behind]
    cards = _cards(asked, behind)
    if not cards:
        return None, record
    first = cards[0]
    first["detail"].update(next_cards=cards[1:], behind=record["behind"], auto=record["auto"],
                           delegated=record["delegated"], dropped=record["dropped"],
                           go_through=_cards(behind, []))
    return first, record


def rulings_from(detail, answers, option):
    """(rulings, follow-up cards, unanswered questions) for one answered challenge card.
    `answers` is keyed by question header; `option` is the first question's answer."""
    rulings, unanswered = [], []
    more = None
    for i, q in enumerate(detail.get("questions") or []):
        ans = option if i == 0 else answers.get(q["header"])
        if q["header"] == MORE_HEADER:
            more = ans if ans in (ACCEPT_ALL, GO_THROUGH) else None
            if more is None:
                unanswered.append(q)
            continue
        if ans == YOU_DECIDE and q.get("reversible"):
            rulings.append({"topic": q["topic"], "anchor": q["anchor"], "answer": q["recommended"],
                            "origin": "delegated", "reversible": True, "question": q["question"][:300]})
        elif ans in q["options"]:
            rulings.append({"topic": q["topic"], "anchor": q["anchor"], "answer": ans,
                            "origin": "operator", "reversible": q.get("reversible", True),
                            "question": q["question"][:300], "recommended": q.get("recommended")})
        else:
            unanswered.append(q)
    rulings += list(detail.get("auto") or []) + list(detail.get("delegated") or [])
    queue = list(detail.get("next_cards") or [])
    if more == ACCEPT_ALL:
        rulings += list(detail.get("behind") or [])
    elif more == GO_THROUGH:
        queue += list(detail.get("go_through") or [])
    if unanswered:  # asked again, never assumed
        n = 0
        renumbered = []
        for q in unanswered:
            if q["header"] != MORE_HEADER:
                n += 1
                q = dict(q, header="Q%d" % n)
            renumbered.append(q)
        queue.insert(0, {"labels": renumbered[0]["options"],
                         "detail": {"questions": renumbered,
                                    "behind": detail.get("behind") if more is None else [],
                                    "go_through": detail.get("go_through") if more is None else []}})
    return rulings, queue


def metrics(feature_dir, state):
    """4.6 per feature: asked, demoted, dropped, auto-ruled, delegated, accepted,
    overridden (the operator chose other than the recommendation), undone."""
    import glob
    import os
    asked = demoted = dropped = 0
    for p in sorted(glob.glob(os.path.join(os.fspath(feature_dir), "challenge-*.json"))):
        try:
            with open(p, encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        asked += len(rec.get("asked") or [])
        demoted += int(rec.get("demoted") or 0)
        dropped += len(rec.get("dropped") or [])
    rs = state.get("rulings") or []
    count = lambda origin: sum(1 for r in rs if r.get("origin") == origin)  # noqa: E731
    return {"asked": asked, "demoted": demoted, "dropped": dropped, "auto-ruled": count("auto"),
            "delegated": count("delegated"), "accepted": count("accepted"),
            "overridden": sum(1 for r in rs if r.get("origin") == "operator" and r.get("recommended")
                              and r.get("answer") != r.get("recommended")),
            "undone": sum(1 for r in rs if r.get("undone"))}
