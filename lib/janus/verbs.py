"""Typed verbs in a bound session, gated by provenance (spec 7.4, 7.5, 7.6; P3-07).

Whole message, exact grammar, no prefix matching. Read-only verbs (`status`,
`why <id>`) and `stop` act at once. `go` acts only for an operator-origin prompt,
else raises a confirm card. `scope: <text>`, `undo <id>`, `defer <id>` and
`/janus leave` always raise a confirm card: the card is the commitment, and only
the operator can answer a card the hook showed. `approve <gate>` is the typed
fallback, off unless the doctor holds a passing provenance self-test for this
surface and version (none does: probe 0.3). `set` is staging (intake.handle_set):
the staged value is shown back on, and committed by, the card that consumes it.

Operator origin (7.4): no agent id, no platform wrapper tag, and the transcript row
for this prompt found at hook time with `origin.kind: human`. A missing or late row
means not operator, which on every surface probed so far is every prompt.
"""
import json
import re

from janus import ledger, machine, paths, session, store

READ_ONLY = ("status", "why")
CONFIRM_GATE = "verb"
CONFIRM_LABELS = ("Yes, do it", "No")
ID = r"[A-Za-z0-9_.-]{1,40}"
GRAMMAR = [
    ("status", re.compile(r"status")),
    ("why", re.compile(r"why (%s)" % ID)),
    ("stop", re.compile(r"stop")),
    ("go", re.compile(r"go")),
    # short enough that the confirm card shows all of it (900 characters a question)
    ("scope", re.compile(r"scope: (\S.{0,599})", re.S)),
    ("undo", re.compile(r"undo (d\d{1,6})")),
    ("defer", re.compile(r"defer (d\d{1,6})")),
    ("approve", re.compile(r"approve ([a-z_]{1,20})")),
]


def parse(prompt):
    """(verb, argument or None) for a whole-message verb, else None."""
    text = (prompt or "").strip()
    for verb, rx in GRAMMAR:
        m = rx.fullmatch(text)
        if m:
            return verb, (m.group(1).strip() if m.groups() else None)
    return None


def operator_origin(payload):
    """7.4. True only with a positive transcript row for this very prompt: same
    `promptId` as the payload's `prompt_id` (an older row with the same text is
    another prompt), and `origin.kind: human`."""
    if payload.get("agent_id"):
        return False
    prompt = payload.get("prompt") or ""
    pid = payload.get("prompt_id")
    if prompt.lstrip().startswith("<") or not pid:
        return False
    path = payload.get("transcript_path")
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()[-50:]
    except (OSError, TypeError):
        return False
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("type") != "user" or row.get("promptId") != pid:
            continue
        content = (row.get("message") or {}).get("content")
        text = content if isinstance(content, str) else "".join(
            c.get("text", "") for c in content or [] if isinstance(c, dict))
        return text.strip() == prompt.strip() and \
            (row.get("origin") or {}).get("kind") == "human"
    return False


def _ledger(home, lease, sid):
    return ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD, session=sid, actor="main")


def handle(environ, lease, payload):
    """Returns a hook Decision for a verb prompt, or None if the prompt is not one."""
    from janus.hook.decision import Decision
    parsed = parse(payload.get("prompt"))
    if parsed is None:
        return None
    verb, arg = parsed
    sid = payload.get("session_id")
    prompt = (payload.get("prompt") or "").strip()
    if not lease.get("feature"):
        if verb in READ_ONLY:
            return Decision.block("janus: no feature is bound; type /janus <what to change>.")
        return None
    home = session.home_of(lease, environ)
    L = _ledger(home, lease, sid)
    st = L.view().state

    def show(text):
        d = Decision.block(text)
        d.suppress = True
        return d

    if verb == "status":
        return show(status_text(st))
    if verb == "why":
        return show(why_text(st, arg))
    if verb == "stop":
        try:
            L.transact(lambda s: machine.stop_grant(s))
        except machine.Refused as e:
            return show("janus: stop: %s" % e)
        except Exception as e:  # fail safe: say plainly that nothing was parked
            return show("janus: stop was NOT applied (%s); type stop again." % type(e).__name__)
        return show("janus: stopped; the feature is parked (operator_stop). Resume it on its card.")
    if verb == "approve":
        from janus import doctor, render
        surface = render.surface(environ, payload.get("transcript_path"))
        if not doctor.provenance_ok(surface, doctor.claude_version()):
            return show("janus: typed approve is off on this surface (the provenance self-test has "
                        "no pass for it); answer the card instead.")
        return show("janus: typed approve is not built: no surface has passed probe 0.3.")
    if verb == "go" and (st.get("grant") or {}).get("kind") != "stepwise":
        return show("janus: go: no stepwise grant is running.")
    if verb == "go" and operator_origin(payload) and not prompt.startswith("<"):
        return show(go(L))
    if prompt.startswith("<"):  # a platform-wrapped prompt raises nothing
        return show("janus: ignored a %s from a platform message." % verb)
    return show(raise_confirm(L, verb, arg))


def go(L):
    try:
        L.transact(lambda s: machine.go(s))
    except machine.Refused as e:
        return "janus: go: %s" % e
    return "janus: go: the next task is authorised."


CONFIRM_TEXT = {
    "go": "Authorise the next task of the stepwise grant?",
    "scope": "Change the scope to: %s\nThis ends the current grant, re-opens the spec and asks the "
             "planner for a delta. Go ahead?",
    "undo": "Undo decision %s? Its topic re-opens. Tasks not yet built that consume it wait for a "
            "new ruling; finished ones are named as stale on the slice card.",
    "defer": "Defer decision %s? Its topic stays open and blocks the tasks that consume it.",
    "leave": "Leave janus in this session? Nothing will be enforced here until you type /janus again.",
}


def raise_confirm(L, verb, arg):
    text = CONFIRM_TEXT[verb] % arg if "%s" in CONFIRM_TEXT[verb] else CONFIRM_TEXT[verb]
    try:
        L.transact(lambda s: machine.issue_card(s, CONFIRM_GATE, kind="confirm",
                                                labels=CONFIRM_LABELS,
                                                detail={"verb": verb, "arg": arg, "text": text}))
    except machine.Refused as e:
        return "janus: %s: %s" % (verb, e)
    return "janus: %s needs your confirmation on a card; the session will show it." % verb


def on_confirm(environ, home, lease, option, answers, sid, rec):
    """cards.ON_ANSWER[CONFIRM_GATE]: do what the confirmed verb says."""
    if option != CONFIRM_LABELS[0]:
        return "not done"
    d = rec.get("detail") or {}
    verb, arg = d.get("verb"), d.get("arg")
    if verb == "leave":
        return leave(environ, home, lease, sid)
    if verb == "set":  # the confirmed `set` line (7.5)
        from janus import intake
        return intake.apply_set(environ, lease, sid, arg)
    L = _ledger(home, lease, sid)
    try:
        if verb == "go":
            L.transact(lambda s: machine.go(s))
        elif verb == "scope":
            L.transact(lambda s: machine.scope_change(s, arg))
        elif verb == "undo":  # consumers read inside the lock (no race with a new design)
            L.transact(lambda s: machine.undo_decision(s, arg, consumers_of(home, s, next(
                (r.get("topic") for r in s.get("rulings") or [] if r.get("id") == arg), None))))
        elif verb == "defer":
            L.transact(lambda s: machine.defer_decision(s, arg))
    except machine.Refused as e:
        return "%s refused: %s" % (verb, e)
    return "%s done" % verb


def consumers_of(home, st, topic):
    from janus import slices
    try:
        text = (home.feature(st["slug"]).dir / "tasks.jsonl").read_text(encoding="utf-8")
    except OSError:
        return []
    tasks, _ = slices.parse_tasks(text)
    return [t["id"] for t in tasks if topic in (t.get("consumes_topics") or [])]


def leave_request(environ, lease, sid):
    """`/janus leave` (7.6): refused while an order is live; else a confirm card."""
    if not lease.get("feature"):  # still a card: a scheduled `/janus leave` is bare text
        from janus import cards
        home = session.home_of(lease, environ)
        try:
            cards.issue_generic(home, CONFIRM_GATE, "confirm", CONFIRM_LABELS,
                                {"verb": "leave", "arg": None, "text": CONFIRM_TEXT["leave"]},
                                session=sid)
        except machine.Refused as e:
            return "leave: %s" % e
        return "leave needs your confirmation on a card; the session will show it."
    home = session.home_of(lease, environ)
    L = _ledger(home, lease, sid)
    st = L.view().state
    if machine.live_orders(st):
        return "refused: an order is running (%s); wait for it or type stop" % machine.live_orders(st)[0]
    return raise_confirm(L, "leave", None)


def leave(environ, home, lease, sid):
    if lease.get("feature") and machine.live_orders(_ledger(home, lease, sid).view().state):
        return "refused: an order is running"  # 7.6: refused while an order is released
    return _remove_lease(environ, sid)


def _remove_lease(environ, sid):
    import os
    from janus import doctor
    removed = False
    for d in doctor.plugin_data_dirs(environ):
        p = os.path.join(os.fspath(d.path), "sessions", "%s.json" % paths.check_session(sid))
        if os.path.exists(p):
            os.unlink(p)
            removed = True
    return "left; this session is no longer bound" if removed else "no lease to remove"


# --- read-only text -------------------------------------------------------------------

def status_text(st):
    act = machine.next_action(st)
    park = (" (parked: %s)" % st["park"]["reason"]) if st.get("park") else ""
    verbs = "scope: <text> to change scope · stop" if st.get("size") != "S" else "stop"
    return "janus: %s is at %s%s. Next: %s  |  %s" % (st.get("slug"), st.get("stage"), park,
                                                     act.text, verbs)


def why_text(st, ident):
    for r in st.get("rulings") or []:
        if r.get("id") == ident:
            flags = [f for f in ("undone", "deferred") if r.get(f)]
            if r.get("superseded_by"):
                flags.append("superseded by %s" % r["superseded_by"])
            return "janus: %s: topic %s, ruled %r (%s)%s. %s" % (
                ident, r.get("topic"), r.get("answer"), r.get("origin"),
                (" [" + ", ".join(flags) + "]") if flags else "", (r.get("question") or "")[:300])
    o = st["orders"].get(ident)
    if o:
        return "janus: order %s: %s, %s." % (ident, o.get("kind") or "builder", o.get("status"))
    return "janus: nothing is called %s here." % ident
