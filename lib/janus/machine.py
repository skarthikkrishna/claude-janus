"""The state machine (spec 6), small path (6.1) for Phase 1. Pure: no I/O.

Three parts:
- FOLD: ledger events -> state. Any event whose data carries "stage" moves the
  stage there; the rest update cards, orders, parks and the ship record.
- Guards, called inside ledger.transact(): each takes the folded state and
  returns the events to append, or raises Refused. Nothing else decides a
  transition, and a gate passes only on a card the hook showed and the operator
  answered with one of its labels.
- next_action(state): the single legal next action. Every live stage has one.
"""
from dataclasses import dataclass, field

from janus.ledger import Fold, event

TERMINAL = ("done", "abandoned")
S_STAGES = ("setup", "prepare", "build", "diff_review", "ship_prep") + TERMINAL
S_CAPS = {"repos": 1, "files": 5, "lines": 150}  # [assumed] spec 6.1; tuned in the beta
MAX_NEEDS = 2  # needs_decision / needs_context twice on S parks resize

# Card kinds and their fixed labels (spec 9.1). Phase 1: the S path's gates.
LABELS = {
    "setup": ("Approve", "Not now"),
    "diff": ("Approve and commit", "Approve", "Request changes", "Park"),
    "park": ("Resume", "Abandon"),  # default; PARK_LABELS has reason-specific options
}
# Reason-specific park options (6.3); Abandon is always last. "{age}" is filled from
# the park's detail. Reasons not listed get the default pair.
PARK_LABELS = {
    "fetch_stale": ("Try again", "Use the base fetched {age} ago", "Abandon"),
    "env_blocked": ("Re-run setup", "Edit the recipe", "Abandon"),
    # over the S caps: "Re-size to a feature" joins when the feature path exists (Phase 2)
    "resize": ("Raise the cap for this change", "Abandon"),
}
RAISE_CAP = "Raise the cap for this change"
# park options that leave the wrapped stage for another (not a plain resume)
REDIRECTS = ("Abandon", "Edit the recipe", RAISE_CAP)
GATE_OF_STAGE = {"setup": "setup", "diff_review": "diff"}

# Table 6.1 as data: (stage, cause) -> stages it may lead to. "parked" means a
# park wrapping the stage; a park's Resume returns to the stage it wrapped.
# The guards below implement the rows; tests/unit/test_machine.py checks that
# every transition they produce is a row here and that every row is reachable.
TABLE = {
    (None, "intake"): {"setup", "prepare"},
    ("setup", "card:Approve"): {"prepare"},
    ("setup", "card:Not now"): {"parked"},
    ("prepare", "prepared"): {"build", "parked"},
    ("build", "release"): {"build"},
    ("build", "order_done"): {"diff_review", "parked"},
    ("diff_review", "card:Approve"): {"ship_prep"},
    ("diff_review", "card:Approve and commit"): {"ship_prep"},
    ("diff_review", "card:Request changes"): {"build"},
    ("diff_review", "card:Park"): {"parked"},
    ("ship_prep", "commit_seen"): {"done", "parked"},
    ("ship_prep", "commit_failed"): {"parked"},
    ("parked", "card:Resume"): {"setup", "prepare", "build", "diff_review", "ship_prep"},
    ("parked", "card:Abandon"): {"abandoned"},
    ("parked", "card:Edit the recipe"): {"setup"},
    ("parked", "card:" + RAISE_CAP): {"diff_review"},
    ("build", "change_note"): {"build"},
}

PARK_REASONS = frozenset((
    "check_failed", "check_hung", "env_blocked", "test_defect", "needs_decision",
    "needs_context", "judge_reject", "turn_cap", "obligation_armed", "irreversible",
    "fresh_unverified", "repo_missing", "artifact_edited", "budget_80", "budget_100",
    "context_hard", "permission_mode", "conductor_drift", "resize", "operator_stop", "denials",
    "worktree_missing", "fetch_stale", "default_branch", "head_moved", "outside_ownership",
    "test_edited", "foreign_change", "in_place_moved", "in_place_foreign", "commit_failed",
    "changed_since_evaluation", "wrong_output"))


class Refused(Exception):
    """A guard said no. The message is the one line the actor is shown."""


# --- fold -----------------------------------------------------------------------

def initial():
    return {"feature": None, "slug": None, "size": None, "repo": None, "stage": None,
            "park": None, "attempt": 0, "needs": 0, "cards": {}, "orders": {},
            "authorised": None, "commit_requested": False, "ship": {}, "seq": 0,
            "park_choice": None, "bases": {}, "checks_run": [], "recover_choice": None,
            "awaiting_note": False, "preset": None, "task": None}


def _card(state, gate):
    return state["cards"].setdefault(gate, {"epoch": 0, "status": None})


def apply(state, ev):
    name, d = ev["ev"], ev.get("data", {})
    state["seq"] = ev.get("seq", state["seq"])
    if name == "feature_created":
        state.update(feature=d["id"], slug=d["slug"], size=d["size"], repo=d["repo"],
                     text=d.get("text", ""), preset=d.get("preset", "standard"),
                     task=d.get("task"))
        state["ship"] = {d["repo"]: "none"}
    elif name == "card_issued":
        c = _card(state, d["gate"])
        c.update(epoch=d["epoch"], status="issued", kind=d["kind"], labels=list(d["labels"]),
                 detail=d.get("detail") or {}, tool_use_id=None, option=None, hash=None,
                 artifacts={}, seq=ev.get("seq", state["seq"]))
    elif name == "card_shown":
        c = _card(state, d["gate"])
        c.update(status="shown", tool_use_id=d["tool_use_id"], shown_epoch=c["epoch"],
                 hash=d.get("hash"), artifacts=d.get("artifacts") or {})
    elif name == "card_answered":
        _card(state, d["gate"]).update(status="answered", option=d["option"],
                                       answers=d.get("answers") or {})
    elif name == "card_unanswered":
        _card(state, d["gate"])["status"] = "unanswered"
    elif name == "card_voided":
        _card(state, d["gate"])["status"] = "voided"
    elif name == "gate_passed":
        _card(state, d["gate"])["status"] = "passed"
        if d["gate"] == "recover":
            state["recover_choice"] = d.get("option")
    elif name == "order_authorised":
        state["orders"][d["token"]] = {"status": "authorised", "agent": None}
        state["authorised"] = d["token"]
    elif name == "order_released":
        state["orders"][d["token"]].update(status="released", agent=d["agent_id"])
    elif name == "order_completed":
        state["orders"][d["token"]].update(status="completed", result=d["status"])
        if state["authorised"] == d["token"]:
            state["authorised"] = None
        state["recover_choice"] = None
        if d["status"] in ("needs_decision", "needs_context"):
            state["needs"] += 1
    elif name == "order_orphaned":
        state["orders"][d["token"]]["status"] = "orphaned"
        if state["authorised"] == d["token"]:
            state["authorised"] = None
        state["recover_choice"] = None
    elif name == "recovered":
        state["recover_choice"] = None
    elif name == "changes_requested":
        state["attempt"] = d["attempt"]
        state["change_note"] = d.get("note", "")
        state["awaiting_note"] = bool(d.get("awaiting_note"))
    elif name == "value_set" and d.get("field") == "change_note":
        state["change_note"] = d.get("value", "")
        state["awaiting_note"] = False
    elif name == "task_done":
        state["evaluated"] = {k: d.get(k) for k in ("tree", "files", "lines", "diff")}
    elif name == "commit_requested":
        state["commit_requested"] = True
    elif name == "commit_failed":
        state["commit_requested"] = False
    elif name == "ship_committed":
        state["ship"][d["repo"]] = "committed"
    elif name == "parked":
        state["park"] = {"reason": d["reason"], "stage": state["stage"]}
    elif name in ("resumed", "abandoned"):
        state["park"] = None
        if name == "resumed":
            state["park_choice"] = d.get("option")
    elif name == "prepared":
        state["park_choice"] = None
        if "checks" in d and state.get("task"):
            state["task"] = dict(state["task"], checks=d["checks"])
    elif name == "base_taken":
        state.setdefault("bases", {})[d["repo"]] = {"commit": d["commit"], "mode": d["mode"],
                                                    "fetched_at": d.get("fetched_at")}
    elif name == "check_run":
        state.setdefault("checks_run", []).append(
            {k: d.get(k) for k in ("repo", "id", "tree", "exit", "timed_out", "phase")})
    if "stage" in d and name != "parked":
        state["stage"] = d["stage"]
    return state


FOLD = Fold("machine/1", initial, apply)


# --- helpers --------------------------------------------------------------------

def token(state, attempt=None):
    """S path: one synthesised task, t01, in scope s0 (spec 8.1)."""
    return "%s.s0.t01.b%d" % (state["feature"], (state["attempt"] if attempt is None else attempt) + 1)


def live_orders(state):
    return [t for t, o in state["orders"].items() if o["status"] == "released"]


def _issue(state, gate, *, kind=None, labels=None, detail=None):
    epoch = state["cards"].get(gate, {}).get("epoch", 0) + 1
    return event("card_issued", {"gate": gate, "epoch": epoch, "kind": kind or gate,
                                 "labels": list(labels or LABELS[gate]), "detail": detail or {}})


def park_labels(reason, detail=None):
    labels = PARK_LABELS.get(reason, LABELS["park"])
    if reason == "resize" and not (detail or {}).get("over_caps"):
        labels = LABELS["park"]  # needs_* twice: there is no diff to raise the cap for
    return [l.replace("{age}", str((detail or {}).get("age", "?"))) for l in labels]


def _enter(state, stage, attempt=None):
    """Events a stage's entry brings: its gate's card, or the builder's order."""
    if stage in GATE_OF_STAGE:
        return [_issue(state, GATE_OF_STAGE[stage])]
    if stage == "build":
        return [event("order_authorised", {"token": token(state, attempt)})]
    return []


def _require_live(state):
    if state["feature"] is None:
        raise Refused("no feature")
    if state["stage"] in TERMINAL:
        raise Refused("feature is %s" % state["stage"])


def _require_stage(state, *stages):
    _require_live(state)
    if state["park"] is not None:
        raise Refused("feature is parked (%s)" % state["park"]["reason"])
    if state["stage"] not in stages:
        raise Refused("stage is %s, not %s" % (state["stage"], " or ".join(stages)))


# --- guards: intake, prepare, build, ship ----------------------------------------

def synthesise_task(check_ids):
    """The S task (6.1): owns the whole repo, the repo's approved checks, no
    pointers. Its guard is the cap, not the ownership set."""
    return {"id": "t01", "slice": 0, "owns": ["."], "new": [], "pointers": [],
            "checks": list(check_ids)}


def intake_small(state, *, feature_id, slug, repo, checks_approved, text="", preset="standard",
                 delegation="Ask me", check_ids=()):
    """Intake card answered `Small fix` (6.1). The caller has resolved the repo and
    checked that its branch pattern cannot name the default branch (17.1)."""
    if state["feature"] is not None:
        raise Refused("feature already exists")
    stage = "prepare" if checks_approved else "setup"
    created = event("feature_created", {"id": feature_id, "slug": slug, "size": "S",
                                        "repo": repo, "text": text, "preset": preset,
                                        "delegation": delegation,
                                        "task": synthesise_task(check_ids), "stage": stage})
    after = apply(_copy(state), created)
    return [created] + _enter(after, stage)


def prepared(state, *, repo, ok, reason=None, detail=None, check_ids=None):
    """`check_ids`: the repo's approved checks, now known for certain; the S task
    takes them (6.1: its checks are the repo's approved defaults)."""
    _require_stage(state, "prepare")
    if ok:
        data = {"repo": repo, "stage": "build"}
        if check_ids is not None:
            data["checks"] = list(check_ids)
        return _move(state, event("prepared", data), "build")
    if reason not in ("fetch_stale", "env_blocked"):
        raise Refused("prepare can park only fetch_stale or env_blocked")
    return park(state, reason, detail)


def release_order(state, tok, agent_id):
    """`janus order <token>`: exactly one authorised order, released once."""
    _require_stage(state, "build")
    if tok != state["authorised"]:
        raise Refused("token %s is not the authorised order" % tok)
    if state["orders"][tok]["status"] != "authorised":
        raise Refused("order %s already released" % tok)
    if live_orders(state):
        raise Refused("another order is live")
    return [event("order_released", {"token": tok, "agent_id": agent_id})]


def order_done(state, tok, *, status, checks_green=False, reconciled=False, files=0, lines=0,
               evidence=None):
    """The stop pipeline's verdict for the S task (spec 8.4, 6.1). `evidence` (the
    evaluated tree, diff size) rides on task_done for the diff card."""
    _require_stage(state, "build")
    o = state["orders"].get(tok)
    if not o or o["status"] != "released":
        raise Refused("order %s is not live" % tok)
    done = event("order_completed", {"token": tok, "status": status})
    if status == "done":
        if not (checks_green and reconciled):
            raise Refused("done needs green checks and a clean reconcile")
        data = dict(evidence or {}, task="t01", files=files, lines=lines)
        if files > S_CAPS["files"] or lines > S_CAPS["lines"]:
            # the diff is kept and evaluated; the park card offers to raise the cap
            text = "%d files, %d changed lines; a small fix allows %d files, %d lines." % (
                files, lines, S_CAPS["files"], S_CAPS["lines"])
            return [done, event("task_done", data)] + park(
                state, "resize", {"over_caps": True, "files": files, "lines": lines, "text": text})
        data["stage"] = "diff_review"
        return [done] + _move(state, event("task_done", data), "diff_review")
    if status in ("needs_decision", "needs_context"):
        after = apply(_copy(state), done)
        if after["needs"] >= MAX_NEEDS:
            return [done] + park(after, "resize")
        return [done] + park(after, status)
    if status in ("test_defect", "env_blocked", "turn_cap", "wrong_output"):
        return [done] + park(state, status)
    raise Refused("unknown status %r" % status)


STOP_PARKS = ("check_failed", "check_hung", "outside_ownership", "test_edited", "head_moved",
              "default_branch", "foreign_change", "irreversible", "worktree_missing")


def order_parked(state, tok, reason, detail=None):
    """The stop pipeline ends an order on a park (8.4): order_completed with the
    reason as its status, then the park."""
    _require_stage(state, "build")
    o = state["orders"].get(tok)
    if not o or o["status"] != "released":
        raise Refused("order %s is not live" % tok)
    if reason not in STOP_PARKS:
        raise Refused("the stop pipeline cannot park %r" % reason)
    return [event("order_completed", {"token": tok, "status": reason})] + park(state, reason, detail)


def orphan_retry(state, tok):
    """`Roll back and retry` on the recover card (8.2): the order is orphaned and
    attempt n+1 is authorised (the work tree was rolled back to the release baseline)."""
    _require_stage(state, "build")
    o = state["orders"].get(tok)
    if not o or o["status"] != "released":
        raise Refused("order %s is not live" % tok)
    n = state["attempt"] + 1
    orphaned = event("order_orphaned", {"token": tok})
    retry = event("changes_requested", {"attempt": n, "stage": "build",
                                        "note": "the previous attempt was lost; start again"})
    after = apply(apply(_copy(state), orphaned), retry)
    return [orphaned, retry] + _enter(after, "build", n)


def stage_note(state, text):
    """`Request changes` was clicked: the operator's next prompt is the change text
    (7.2 staging); it goes into attempt n+1's order, which is authorised now."""
    _require_stage(state, "build")
    if not state.get("awaiting_note"):
        raise Refused("no change text is being waited for")
    text = (text or "").strip()
    if not text:
        raise Refused("the change text is empty")
    ev = event("value_set", {"field": "change_note", "value": text[:2000]})
    return [ev] + _enter(apply(_copy(state), ev), "build")


def commit_seen(state, *, repo, commit, tree_matches):
    _require_stage(state, "ship_prep")
    if not tree_matches:
        return park(state, "changed_since_evaluation")
    return [event("ship_committed", {"repo": repo, "commit": commit, "by": "janus"
                                     if state["commit_requested"] else "operator"}),
            event("done", {"stage": "done"})]


def commit_failed(state, *, repo, excerpt_hash):
    _require_stage(state, "ship_prep")
    if not state["commit_requested"]:
        raise Refused("no commit was requested")
    return [event("commit_failed", {"repo": repo, "excerpt_hash": excerpt_hash})] + \
        park(state, "commit_failed")


def park(state, reason, detail=None):
    _require_live(state)
    if reason not in PARK_REASONS:
        raise Refused("unknown park reason %r" % reason)
    if state["park"] is not None:
        raise Refused("already parked (%s)" % state["park"]["reason"])
    detail = dict(detail or {}, reason=reason, stage=state["stage"])
    return [event("parked", {"reason": reason})] + \
        [_issue(state, "park", labels=park_labels(reason, detail), detail=detail)]


def _move(state, ev, stage):
    after = apply(_copy(state), ev)
    return [ev] + _enter(after, stage)


def _copy(state):
    import copy
    return copy.deepcopy(state)


# --- cards (spec 9.2) -----------------------------------------------------------
# A gate is a named card slot. Machine gates (setup, diff, park) move the stage;
# any other gate (register, intake, confirm, ...) is generic: answering it records
# card_answered and gate_passed, and the caller acts on the option.

def current_gate(state):
    if state["feature"] is None or state["stage"] in TERMINAL:
        return None
    return "park" if state["park"] else GATE_OF_STAGE.get(state["stage"])


def pending_gate(state):
    """The gate whose card the main session must show now, if any: the machine's
    current gate first, else the most recently issued generic card."""
    live = {g: c for g, c in state["cards"].items() if c.get("status") in ("issued", "shown")}
    cur = current_gate(state)
    if cur in live:
        return cur
    generic = [(c.get("seq", 0), g) for g, c in live.items() if g not in ON_ANSWER]
    return max(generic)[1] if generic else None


def issue_card(state, gate, *, kind, labels, detail=None):
    """Issue a generic card (register, intake, confirm, ...)."""
    if gate in ON_ANSWER:
        raise Refused("%s cards are issued by the machine" % gate)
    if state["cards"].get(gate, {}).get("status") in ("issued", "shown"):
        raise Refused("a %s card is already pending" % gate)
    return [_issue(state, gate, kind=kind, labels=labels, detail=detail)]


def reissue_card(state, gate=None):
    """On the operator's next prompt: a card that went unanswered, was voided, or was
    shown and dismissed with no answer coming back (terminal) is issued again with a
    new epoch. Silence never re-asks by itself (spec 6.3)."""
    candidates = [gate] if gate else ([current_gate(state)] if current_gate(state) else []) + \
        sorted(g for g in state["cards"] if g not in ON_ANSWER)
    for g in candidates:
        c = state["cards"].get(g) if g else None
        if c and c.get("status") in ("unanswered", "voided", "shown"):
            if g in ON_ANSWER and g != current_gate(state):
                continue
            labels = park_labels(state["park"]["reason"], c.get("detail")) if g == "park" \
                else c["labels"]
            return [_issue(state, g, kind=c["kind"], labels=labels, detail=c.get("detail"))]
    raise Refused("no card to re-issue")


def bump_card(state, gate, *, detail=None):
    """A staged value changed what a card is about (7.5): void the card if it is
    pending, issue it again with a new epoch. `detail` replaces the issued detail."""
    c = state["cards"].get(gate)
    if not c or c.get("status") in (None, "passed", "answered"):
        raise Refused("no %s card to re-issue" % gate)
    if gate in ON_ANSWER and gate != current_gate(state):
        raise Refused("the %s card no longer applies" % gate)
    out = []
    if c["status"] in ("issued", "shown"):
        out.append(event("card_voided", {"gate": gate, "why": "a staged value changed it"}))
    labels = park_labels(state["park"]["reason"], c.get("detail")) if gate == "park" else c["labels"]
    out.append(_issue(state, gate, kind=c["kind"], labels=labels,
                      detail=c.get("detail") if detail is None else detail))
    return out


def show_card(state, tool_use_id, *, hash=None, artifacts=None, gate=None):
    gate = gate or pending_gate(state)
    if gate is None:
        raise Refused("no card is pending")
    c = state["cards"].get(gate) or {}
    if c.get("status") != "issued":
        raise Refused("the %s card is not waiting to be shown (%s)" % (gate, c.get("status")))
    return [event("card_shown", {"gate": gate, "tool_use_id": tool_use_id, "hash": hash,
                                 "artifacts": artifacts or {}})]


def shown_gate(state, tool_use_id):
    for g, c in state["cards"].items():
        if c.get("status") == "shown" and c.get("tool_use_id") == tool_use_id:
            return g
    return None


NO_ANSWER = (None, "", "[No preference]")


def answer_card(state, tool_use_id, option, *, answers=None, artifacts_now=None):
    """PostToolUse(AskUserQuestion). Returns card_answered plus what follows, or
    card_unanswered / card_voided; never passes a gate without card_shown for this
    tool_use_id. Free text never approves."""
    gate = shown_gate(state, tool_use_id)
    if gate is None:
        raise Refused("no card was shown for %s" % tool_use_id)
    c = state["cards"][gate]
    if c.get("shown_epoch") != c["epoch"]:
        return [event("card_voided", {"gate": gate, "why": "epoch"})]
    if artifacts_now is not None and artifacts_now != c.get("artifacts", {}):
        return [event("card_voided", {"gate": gate, "why": "artifact changed"})]
    if option in NO_ANSWER:
        return [event("card_unanswered", {"gate": gate})]
    if option not in c["labels"]:
        option = "Request changes" if "Request changes" in c["labels"] else None
        if option is None:  # free text where no change request exists: no answer
            return [event("card_unanswered", {"gate": gate, "why": "free text"})]
    answered = event("card_answered", {"gate": gate, "tool_use_id": tool_use_id,
                                       "option": option, "answers": answers or {}})
    after = apply(_copy(state), answered)
    if gate in ON_ANSWER:
        if gate != current_gate(state):
            raise Refused("the %s card no longer applies" % gate)
        return [answered] + ON_ANSWER[gate](after, option)
    return [answered, event("gate_passed", {"gate": gate, "option": option})]


def answer_cause(gate, option):
    """The TABLE cause for a card answer: every park option but Abandon resumes."""
    if gate == "park" and option not in REDIRECTS:
        return "card:Resume"
    return "card:%s" % option


def _on_setup(state, option):
    if option == "Not now":
        return park(state, "operator_stop")
    return _move(state, event("gate_passed", {"gate": "setup", "stage": "prepare"}), "prepare")


def _on_diff(state, option):
    if option == "Park":
        return park(state, "operator_stop")
    if option == "Request changes":
        # typed text is the change note at once; a click waits for the next prompt
        typed = (state["cards"]["diff"].get("answers") or {}).get("Diff")
        n = state["attempt"] + 1
        passed = event("gate_passed", {"gate": "diff", "option": option})
        if typed and typed not in state["cards"]["diff"]["labels"]:
            ev = event("changes_requested", {"attempt": n, "stage": "build", "note": typed[:2000]})
            return [passed, ev] + _enter(apply(_copy(state), ev), "build", n)
        return [passed, event("changes_requested", {"attempt": n, "stage": "build",
                                                    "awaiting_note": True})]
    out = [event("gate_passed", {"gate": "diff", "option": option, "stage": "ship_prep"})]
    if option == "Approve and commit":
        out.append(event("commit_requested", {"repo": state["repo"]}))
    return out


def _on_park(state, option):
    stage = state["park"]["stage"]
    if option == "Edit the recipe":  # env_blocked: back to setup with a fresh setup card
        resumed = event("resumed", {"reason": state["park"]["reason"], "stage": "setup",
                                    "option": option})
        return [event("gate_passed", {"gate": "park", "option": option}), resumed] + \
            _enter(apply(_copy(state), resumed), "setup")
    if option == RAISE_CAP:  # resize over the caps: review the kept diff after all
        resumed = event("resumed", {"reason": "resize", "stage": "diff_review", "option": option})
        return [event("gate_passed", {"gate": "park", "option": option}), resumed] + \
            _enter(apply(_copy(state), resumed), "diff_review")
    if option == "Abandon":
        return [event("gate_passed", {"gate": "park", "option": option}),
                event("abandoned", {"stage": "abandoned"})]
    resumed = event("resumed", {"reason": state["park"]["reason"], "stage": stage,
                                "option": option})
    out = [event("gate_passed", {"gate": "park", "option": option}), resumed]
    after = apply(_copy(state), resumed)
    # re-enter the stage: a fresh card for a gate stage; a fresh order in build
    if stage in GATE_OF_STAGE:
        out += _enter(after, stage)  # a fresh card for the stage's gate
    elif stage == "build" and not after["authorised"] and not after.get("awaiting_note"):
        n = after["attempt"] + 1
        ev = event("changes_requested", {"attempt": n, "stage": "build"})
        out += [ev] + _enter(apply(_copy(after), ev), "build", n)
    return out


ON_ANSWER = {"setup": _on_setup, "diff": _on_diff, "park": _on_park}


# --- next action ----------------------------------------------------------------

@dataclass(frozen=True)
class Action:
    who: str      # main | agent | operator | none
    text: str
    verb: str = field(default="")


def next_action(state, *, orphaned=False):
    """The single legal next action (spec 4.4, 7.6). `orphaned`: the live order's
    holder is gone (the caller checks liveness; the machine is pure)."""
    if state["feature"] is None:  # the workspace ledger: register and intake cards
        gate = pending_gate(state)
        if gate and state["cards"][gate]["status"] == "issued":
            return Action("main", "call AskUserQuestion (janus shows the %s card)" % gate,
                          "AskUserQuestion")
        if gate:
            return Action("operator", "answer the %s card" % gate)
        return Action("operator", "type /janus <what to change>")
    stage, f = state["stage"], state["slug"]
    if stage in TERMINAL:
        return Action("none", "feature %s is %s" % (f, stage))
    gate = pending_gate(state)
    if gate:
        status = state["cards"][gate]["status"]
        if status == "issued":
            return Action("main", "call AskUserQuestion (janus shows the %s card)" % gate,
                          "AskUserQuestion")
        return Action("operator", "answer the %s card" % gate)
    gate = current_gate(state)
    if gate:  # its card went unanswered or was voided: wait for the operator's prompt
        return Action("operator", "send any prompt to see the %s card again" % gate)
    if stage == "prepare":
        return Action("main", "run `janus prepare %s`" % f, "janus prepare")
    if stage == "build":
        tok = state["authorised"]
        if tok and state["orders"][tok]["status"] == "authorised":
            return Action("main", "spawn janus:builder with prompt %s" % tok, "Agent")
        if live_orders(state):
            if state.get("recover_choice") or orphaned:
                return Action("main", "run `janus recover %s`" % f, "janus recover")
            return Action("agent", "wait for the builder (%s)" % live_orders(state)[0])
        if state.get("awaiting_note"):
            return Action("operator", "type what should change; your next prompt goes to "
                          "the builder")
        return Action("main", "run `janus recover %s`" % f, "janus recover")
    if stage == "ship_prep":
        if state["commit_requested"]:
            return Action("main", "run `janus commit %s %s`" % (f, state["repo"]), "janus commit")
        return Action("operator", "commit the change on the feature branch")
    raise AssertionError("stage %r has no next action" % stage)
