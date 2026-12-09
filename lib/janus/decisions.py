"""Decision records (plan 4.6): the operator's rulings on a feature, which topics are
still open, and which finished tasks a withdrawn ruling or a changed requirement left
stale. Pure functions of the folded state.
"""


def record_rulings(state, rulings, scope):
    """Decision records (4.6): each ruling gets an id; a later ruling on the same
    topic supersedes the active one."""
    have = state.setdefault("rulings", [])
    for r in rulings or []:
        r = dict(r, scope=scope, id="d%d" % (len(have) + 1))
        for old in have:
            if old.get("topic") == r.get("topic") and not old.get("undone") and \
                    not old.get("superseded_by"):
                old["superseded_by"] = r["id"]
                r["supersedes"] = old["id"]
        have.append(r)


def open_topics(state):
    """Topics with no active ruling that the feature still needs decided: undone
    decisions, and a builder's needs_decision question while its card is pending."""
    active = {r.get("topic") for r in state.get("rulings") or []
              if not r.get("undone") and not r.get("superseded_by")}
    out = {r.get("topic") for r in state.get("rulings") or [] if r.get("undone")} - active
    c = state["cards"].get("challenge") or {}
    if c.get("status") in ("issued", "shown", "unanswered", "voided"):
        d = c.get("detail") or {}
        qs = list(d.get("questions") or [])
        for card in list(d.get("next_cards") or []) + list(d.get("go_through") or []):
            qs += (card.get("detail") or {}).get("questions") or []
        out |= {q.get("topic") for q in qs + list(d.get("behind") or []) if q.get("topic")}
    return out


def stale_done(state):
    """Finished tasks built on a decision that was undone since (4.6): the slice and
    ship cards name them, so the operator approves knowing it or asks for changes."""
    done = set(state.get("tasks_done") or [])
    return [t for t in state.get("stale_tasks") or [] if t in done]
