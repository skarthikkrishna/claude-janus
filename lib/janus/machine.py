"""The state machine (spec 6): small path (6.1); feature path (6.2) through `design`
(Phase 3; the slice driver after the plan card is Phase 5). Pure: no I/O.

Three parts:
- FOLD: ledger events -> state. Any event whose data carries "stage" moves the
  stage there; the rest update cards, orders, parks and the ship record.
- Guards, called inside ledger.transact(): each takes the folded state and
  returns the events to append, or raises Refused. Nothing else decides a
  transition, and a gate passes only on a card the hook showed and the operator
  answered with one of its labels.
- next_action(state): the single legal next action. Every live stage has one.
"""
import json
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
    "hand_edit": ("Adopt my edit", "Exclude it"),  # 11: an edit between orders
    # feature path (6.2, 9.1); the challenge card's labels are its items' (P3-04)
    "spec": ("Approve", "Request changes", "Park"),
    "plan": ("Approve and run to ship prep", "Approve and run this slice", "Approve, stepwise",
             "Request changes"),
    "slice": ("Approve", "Request changes", "Park"),  # the repo's last slice adds Approve and commit
    "ship": ("Commit for me", "I'll commit", "Park"),  # 6.2: after a one-shot grant
    "release": ("Released", "Released, no pin change needed", "Park"),  # 6.2: awaiting_external
}
F_STAGES = ("spec", "design")
# the gates a feature stage can wait on, challenge first (it comes before approval)
FEATURE_GATES = {"spec": ("challenge", "spec"), "design": ("challenge", "plan")}
CARD_HEADER = {"spec": "Spec", "plan": "Plan", "diff": "Diff", "slice": "Slice"}  # typed change text lives here
GRANTS = {"Approve and run to ship prep": "ship_prep", "Approve and run this slice": "slice",
          "Approve, stepwise": "stepwise"}
LARGE = {"tasks": 15, "repos": 1}  # 6.2: more than 15 tasks, or more than one repo, is L
# planner and reviewer order kinds, and the scope their tokens use (8.1): s0 for the
# spec, s<n> for slice n's design
SPEC_KINDS, DESIGN_KINDS = ("spec", "spec_delta"), ("design", "design_delta")
# Reason-specific park options (6.3); Abandon is always last. "{age}" is filled from
# the park's detail. Reasons not listed get the default pair.
PARK_LABELS = {
    "fetch_stale": ("Try again", "Use the base fetched {age} ago", "Abandon"),
    "env_blocked": ("Re-run setup", "Edit the recipe", "Abandon"),
    # over the S caps: "Re-size to a feature" joins when the feature path exists (Phase 2)
    "resize": ("Raise the cap for this change", "Abandon"),
    "commit_failed": ("Try again", "I'll commit", "Abandon"),
    # worktree mode; `They are mine: leave them out` joins with in-place mode (P2-12)
    "changed_since_evaluation": ("Re-run checks on it", "Restore the evaluated tree", "Abandon"),
    "judge_reject": ("Retry with a note", "Accept as is", "Abandon"),
    # 6.3, 14: the built change breaks more exported surface than the plan card showed
    "obligation_armed": ("Acknowledge the wider change", "Retry with a note", "Abandon"),
    # 6.3, the options whose machinery exists by Phase 2; planner deltas (Add pointers,
    # Split the task) and the reviewer route for needs_decision join in Phase 3
    "check_failed": ("Retry with a note", "I fixed it", "Abandon"),
    "check_hung": ("Re-run", "Raise the time box", "Abandon"),
    "test_defect": ("Unlock the named tests for this task", "Retry with a note", "Abandon"),
    "needs_decision": ("Retry with a note", "Abandon"),
    "needs_context": ("Retry with a note", "Abandon"),
    "turn_cap": ("Retry", "Abandon"),
    "wrong_output": ("Retry", "Abandon"),
    "irreversible": ("Acknowledge", "Roll back the task", "Abandon"),
    "fresh_unverified": ("Re-check", "Abandon"),
    "repo_missing": ("Re-check", "Abandon"),
    "worktree_missing": ("Re-create at the last snapshot", "Abandon"),
    "default_branch": ("Re-check", "Abandon"),
    "head_moved": ("Adopt the new HEAD", "Roll back to the base", "Abandon"),
    "outside_ownership": ("Retry with a note", "Accept the paths into this task", "Abandon"),
    "test_edited": ("Retry with a note", "Accept the paths into this task", "Abandon"),
    "foreign_change": ("Re-check", "Adopt it", "Abandon"),
    "artifact_edited": ("Re-open the gate with my edit", "Restore the approved version", "Abandon"),
    "in_place_moved": ("Adopt the new HEAD", "Re-check", "Abandon"),
    "in_place_foreign": ("They are mine: leave them out", "Roll back those paths", "Abandon"),
    "budget_80": ("Continue", "Abandon"),
    "budget_100": ("Re-check", "Abandon"),
    "conductor_drift": ("Re-check", "Abandon"),
    "answer_timeout": ("Re-check", "Abandon"),
}
ADOPT_EDIT, EXCLUDE_EDIT = "Adopt my edit", "Exclude it"
RETRY_NOTE, ACCEPT_AS_IS = "Retry with a note", "Accept as is"
ACK_WIDER = "Acknowledge the wider change"
RERUN, RESTORE = "Re-run checks on it", "Restore the evaluated tree"
CLEAN_LABELS = ("Remove the work trees", "Not now")
# the diff card's second question when the main checkout changed during the order
# (D9, 11 step 5): approving needs it acknowledged
ACK_HEADER, ACK_LABELS = "Checkout", ("Acknowledge", "Not yet")
SHIP_PARKS = ("commit_failed", "changed_since_evaluation")  # a commit seen resolves them
RAISE_CAP = "Raise the cap for this change"
# park options that leave the wrapped stage for another (not a plain resume)
REDIRECTS = ("Abandon", "Edit the recipe", RAISE_CAP, "Accept as is", "Raise the time box")
GATE_OF_STAGE = {"setup": "setup", "diff_review": "diff", "slice_ready": "slice",
                 "awaiting_external": "release"}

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
    ("build", "order_done"): {"diff_review", "parked", "build", "slice_ready", "ship_prep"},
    ("build", "judge_done"): {"diff_review", "build", "parked", "slice_ready", "ship_prep"},
    ("build", "go"): {"build", "slice_ready", "ship_prep", "parked"},
    ("ship_prep", "card:Commit for me"): {"ship_prep"},
    ("ship_prep", "card:I'll commit"): {"ship_prep"},
    ("ship_prep", "card:Park"): {"parked"},
    # stays in diff_review (card re-issued) while a main-checkout change is unacknowledged
    ("diff_review", "card:Approve"): {"ship_prep", "diff_review"},
    ("diff_review", "card:Approve and commit"): {"ship_prep", "diff_review"},
    ("diff_review", "card:Request changes"): {"build"},
    ("diff_review", "card:Park"): {"parked"},
    ("ship_prep", "commit_seen"): {"done", "parked", "design", "awaiting_external"},
    # provider first (6.2, P6-05)
    ("awaiting_external", "card:Released"): {"design"},
    ("awaiting_external", "card:Released, no pin change needed"): {"design"},
    ("awaiting_external", "card:Park"): {"parked"},
    ("awaiting_external", "release_seen"): {"design"},
    ("ship_prep", "commit_failed"): {"parked"},
    ("ship_prep", "commit_blocked"): {"parked"},
    ("ship_prep", "commit_detected"): {"ship_prep"},
    ("ship_prep", "message_changed"): {"diff_review"},
    ("parked", "commit_seen"): {"done", "parked", "design", "awaiting_external"},
    ("parked", "commit_detected"): {"ship_prep"},
    ("parked", "card:Resume"): {"setup", "prepare", "build", "diff_review", "ship_prep",
                                "spec", "design", "slice_ready", "awaiting_external"},
    ("parked", "card:Abandon"): {"abandoned"},
    ("parked", "card:Edit the recipe"): {"setup"},
    ("parked", "card:" + RAISE_CAP): {"diff_review"},
    ("parked", "card:Accept as is"): {"diff_review"},
    ("parked", "card:Raise the time box"): {"setup"},
    ("build", "reevaluated"): {"diff_review", "parked", "build", "slice_ready", "ship_prep"},
    ("build", "retry_builder"): {"build"},
    ("build", "hand_edit"): {"build"},
    ("build", "card:Adopt my edit"): {"build"},
    ("build", "card:Exclude it"): {"build"},
    ("build", "change_note"): {"build"},
    ("build", "card:challenge"): {"build"},  # a needs_decision ruled: builder n+1
    # feature path (6.2) through the plan card
    (None, "intake_feature"): {"spec"},
    # a role's result recorded while parked, or in build (the judge's goes through
    # judge_done): nothing moves but a turn cap or wrong output parking
    ("parked", "role_done"): {"parked"},
    ("build", "role_done"): {"build", "parked", "slice_ready", "design", "ship_prep"},  # converge
    ("spec", "release"): {"spec"},
    ("spec", "role_done"): {"spec", "parked"},
    ("spec", "card:challenge"): {"spec"},
    ("spec", "card:Approve"): {"design"},
    ("spec", "card:Request changes"): {"spec"},
    ("spec", "card:Park"): {"parked"},
    ("spec", "change_note"): {"spec"},
    ("design", "release"): {"design"},
    ("design", "role_done"): {"design", "parked"},
    ("design", "card:challenge"): {"design"},
    ("design", "card:Approve and run to ship prep"): {"build", "prepare"},
    ("design", "card:Approve and run this slice"): {"build", "prepare"},
    ("design", "card:Approve, stepwise"): {"build", "prepare"},
    # slices (6.2, P5-01)
    ("slice_ready", "card:Approve"): {"design", "ship_prep"},
    ("slice_ready", "card:Approve and commit"): {"ship_prep"},
    ("slice_ready", "card:Request changes"): {"design"},
    ("slice_ready", "card:Park"): {"parked"},
    ("design", "card:Request changes"): {"design"},
    ("design", "change_note"): {"design"},
    # `scope: <text>` confirmed (7.5): back to the spec with a planner delta
    ("spec", "scope"): {"spec"},
    ("design", "scope"): {"spec"},
    ("build", "scope"): {"spec"},
    ("parked", "scope"): {"spec"},
    ("prepare", "scope"): {"spec"},
    ("slice_ready", "scope"): {"spec"},
    ("ship_prep", "scope"): {"spec"},
}

PARK_REASONS = frozenset((
    "check_failed", "check_hung", "env_blocked", "test_defect", "needs_decision",
    "needs_context", "judge_reject", "turn_cap", "obligation_armed", "irreversible",
    "fresh_unverified", "repo_missing", "artifact_edited", "budget_80", "budget_100",
    "context_hard", "permission_mode", "conductor_drift", "resize", "operator_stop", "denials",
    "worktree_missing", "fetch_stale", "default_branch", "head_moved", "outside_ownership",
    "test_edited", "foreign_change", "in_place_moved", "in_place_foreign", "commit_failed",
    "changed_since_evaluation", "wrong_output", "answer_timeout"))


class Refused(Exception):
    """A guard said no. The message is the one line the actor is shown."""


# --- fold -----------------------------------------------------------------------

def initial():
    return {"feature": None, "slug": None, "size": None, "repo": None, "stage": None,
            "park": None, "attempt": 0, "needs": 0, "cards": {}, "orders": {},
            "authorised": None, "commit_requested": False, "ship": {}, "seq": 0,
            "park_choice": None, "bases": {}, "checks_run": [], "recover_choice": None,
            "awaiting_note": False, "preset": None, "task": None,
            # ship (17.4, 17.5)
            "message_hash": None, "message_first_line": None, "prepped_tree": None,
            "shipped": None, "to_verify": None, "commit_withheld": None, "cleaned": False,
            "clean_choice": None, "commit_inflight": False, "checkout_changed": [],
            "verify_pending": None,
            "approved": {}, "last_tree": None,
            # judge and test lock (P2-05)
            "test_lock": {}, "judge_rejects": 0, "judge": None,
            # feature path (Phase 3): the slice whose design is open, the grant
            "slice": 0, "grant": None}


def _card(state, gate):
    return state["cards"].setdefault(gate, {"epoch": 0, "status": None})


def apply(state, ev):
    name, d = ev["ev"], ev.get("data", {})
    state["seq"] = ev.get("seq", state["seq"])
    if name == "feature_created":
        state.update(feature=d["id"], slug=d["slug"], size=d["size"], repo=d["repo"],
                     text=d.get("text", ""), preset=d.get("preset", "standard"),
                     task=d.get("task"), mode=d.get("mode") or "worktree",
                     delegation=d.get("delegation") or "Ask me",
                     knowledge_missing=bool(d.get("knowledge_missing")),
                     in_place_branch=d.get("in_place_branch"))
        state["ship"] = {d["repo"]: "none"} if d.get("repo") else {}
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
        if d.get("approved"):  # 9.3: approved artifacts are re-hashed at every release
            state.setdefault("approved", {}).update(d["approved"])
        if d["gate"] == "challenge":
            _record_rulings(state, d.get("rulings"), d.get("scope"))
        if d["gate"] == "recover":
            state["recover_choice"] = d.get("option")
        elif d["gate"] == "clean":
            state["clean_choice"] = d.get("option") if d.get("option") == CLEAN_LABELS[0] else None
    elif name == "rulings_recorded":
        _record_rulings(state, d.get("rulings"), d.get("scope"))
    elif name == "decision_undone":
        for r in state.get("rulings") or []:
            if r.get("id") == d["id"]:
                r["undone"] = True
                if d.get("deferred"):
                    r["deferred"] = True
        state["stale_tasks"] = sorted(set(state.get("stale_tasks") or []) | set(d.get("stale") or []))
    elif name == "order_authorised" and d.get("kind") == "decision":
        state["decision_note"] = d.get("note", "")
        state["orders"][d["token"]] = {"status": "authorised", "agent": None, "kind": "decision",
                                       "repo": d.get("repo"), "seq": ev.get("seq", state["seq"])}
        state["authorised"] = d["token"]
    elif name == "order_authorised":
        state["orders"][d["token"]] = {"status": "authorised", "agent": None,
                                       "kind": d.get("kind"), "repo": d.get("repo"),
                                       "seq": ev.get("seq", state["seq"])}
        state["authorised"] = d["token"]
    elif name == "spawn_seen":  # PreToolUse(Agent) allowed it; release comes at its start
        state["orders"][d["token"]]["spawned"] = True
    elif name == "order_released":
        state["orders"][d["token"]].update(status="released", agent=d["agent_id"])
    elif name == "order_completed":
        state["orders"][d["token"]].update(status="completed", result=d["status"])
        kept = {k: d[k] for k in RESULT_KEYS if k in d}  # what the stage needs on a resume
        if kept:
            state["orders"][d["token"]]["data"] = kept
        if state["authorised"] == d["token"]:
            state["authorised"] = None
        state["recover_choice"] = None
        if d["status"] in ("needs_decision", "needs_context") and _role_of(d["token"]) == "builder":
            state["needs"] += 1
    elif name == "order_orphaned":
        state["orders"][d["token"]]["status"] = "orphaned"
        if state["authorised"] == d["token"]:
            state["authorised"] = None
        state["recover_choice"] = None
    elif name == "recovered":
        state["recover_choice"] = None
        state["park_choice"] = None
    elif name == "changes_requested":
        state["attempt"] = d["attempt"]
        state["change_note"] = d.get("note", "")
        state["change_by"] = d.get("by", "operator")
        if state["change_by"] == "operator":  # a new round from the operator: count afresh
            state["judge_rejects"] = 0
        state["awaiting_note"] = bool(d.get("awaiting_note"))
    elif name == "value_set" and d.get("field") == "change_note":
        state["change_note"] = d.get("value", "")
        state["awaiting_note"] = False
    elif name == "value_set" and d.get("field") == "message":
        state.update(message_hash=d.get("hash"), message_first_line=d.get("first_line"))
    elif name == "rotation_required":
        state["rotation_required"] = d.get("session") or True  # the session that must rotate
    elif name == "lease_transferred":
        state["rotation_required"] = None
    elif name == "value_set" and d.get("field") in ("budget_ack", "conductor_drift",
                                                    "knowledge_missing"):
        state[d["field"]] = d.get("value")
    elif name == "value_set" and d.get("field") == "commit_withheld":
        state["commit_withheld"] = d.get("why") or "withheld"
    elif name == "ship_prepped":
        state.update(prepped_tree=d.get("tree"), message_hash=d.get("message_hash"),
                     message_first_line=d.get("first_line"))
    elif name == "commit_detected":
        state["to_verify"] = {"commit": d["commit"], "tree": d.get("tree"), "by": d.get("by")}
        state["commit_inflight"] = False
    elif name == "rollback_point" and d.get("why") == "commit":
        state["commit_inflight"] = True  # until the result is read
    elif name == "rollback_point" and d.get("verify"):
        # the work tree is about to hold a committed tree for its checks; until the
        # matching reconciled(phase verify), `point` is where it must go back to
        state["verify_pending"] = {"point": d["tree"], "tree": d["verify"]}
    elif name == "reconciled":
        if d.get("tree"):
            state["last_tree"] = d["tree"]  # 11: a release compares the work tree with it
        if "foreign" in d:  # in place: changes that are neither the builder's nor excluded
            state["foreign"] = list(d.get("foreign") or [])
        changed = [v for v in d.get("verdicts") or [] if v.get("kind") == "main_checkout_changed"]
        for v in changed:
            state["checkout_changed"] = sorted(set(state.get("checkout_changed") or []) |
                                               set(v.get("paths") or ["HEAD"]))
        if d.get("phase") == "verify":
            state["verify_pending"] = None
        if d.get("phase") == "ship":
            state["park_choice"] = None
            if d.get("adopt"):  # `Re-run checks on it` went green: this tree is the evaluated one
                state["evaluated"] = dict(state.get("evaluated") or {}, tree=d["tree"],
                                          **{k: d[k] for k in ("files", "lines", "diff") if k in d})
    elif name == "awaiting":
        state["awaiting"] = {"repo": d.get("repo"), "commit": d.get("commit")}
    elif name == "release_confirmed":
        state.setdefault("released", {})[d["repo"]] = {"how": d.get("how"), "at": ev.get("ts"),
                                                      "pin": d.get("pin")}
        state["awaiting"] = None
    elif name == "obligations_acknowledged":
        for o in state.get("obligations") or []:
            o["acknowledged"] = True
        if d.get("files"):  # a wider change accepted on the obligation_armed card
            state.setdefault("obligations", []).append(
                {"task": d.get("task"), "repo": d.get("repo"), "files": list(d["files"]),
                 "acknowledged": True, "wider": True})
        state["migration_note"] = d.get("note")
    elif name == "obligations_discharged":
        state.setdefault("discharges", {})["%s/%s" % (d["repo"], d["slice"])] = d.get("hits")
    elif name == "value_set" and d.get("field") == "retry_note":
        state["retry_note"] = d.get("value")
    elif name == "value_set" and d.get("field") == "migration_note":
        state["migration_note"] = d.get("value")
    elif name == "mode_set":
        state.update(mode=d["mode"], in_place_branch=d.get("in_place_branch"))
        state.setdefault("repo_modes", {})[d.get("repo")] = d["mode"]
    elif name == "slice_opened":
        state["slice"] = d["slice"]
        r = (state.get("slice_repo") or {}).get(str(d["slice"]))
        if r and r != state.get("repo"):  # P6-01: the slice's repo; its own ship record
            state["repo"] = r
            state["ship"].setdefault(r, "none")
            state.update(shipped=None, to_verify=None, prepped_tree=None, message_hash=None,
                         message_first_line=None, commit_requested=False, evaluated=None, last_tree=None,
                         mode=state.get("repo_modes", {}).get(r, "worktree"))
    elif name == "plan_recorded":
        done = set(state.get("tasks_done") or [])
        plan = {str(k): [t for t in v if t not in done] for k, v in d["plan"].items()}
        state["plan"] = plan
        state["consumes"] = dict(d.get("consumes") or {})
        if "reopens" in d:  # 5.4: listed on the plan card; approving reopens them
            state["reopens"] = dict(d["reopens"])
        if "obligations" in d:  # 14: predicted at design ingest, acknowledged on the plan card
            state["obligations"] = [dict(o, acknowledged=False) for o in d["obligations"]]
            state["migration_note"] = None  # each design's acknowledgement takes its own note
        if d.get("slice_repo"):  # P6-01: each slice has its repo
            state["slice_repo"] = {str(k): v for k, v in d["slice_repo"].items()}
            state["depends"] = {str(k): list(v) for k, v in (d.get("depends") or {}).items()}
            r = state["slice_repo"].get(str(state.get("slice")))
            if r:
                state["repo"] = r
                state["ship"].setdefault(r, "none")
        # a slice listed in slices.json with no tasks yet still counts (live P6-07:
        # the feature went to done after slice 1 of 3)
        state["slices"] = sorted({int(k) for k in plan} | {int(k) for k in (d.get("slice_repo") or {})})
    elif name == "task_started":
        state["converge_open"] = None
        if d["id"] in (state.get("stale_tasks") or []):  # built again: no longer stale
            state["stale_tasks"] = [t for t in state["stale_tasks"] if t != d["id"]]
        state.update(task={"id": d["id"], "slice": d["slice"]}, attempt=0, judge_rejects=0, needs=0,
                     evaluated=None, change_note="", change_by="janus", awaiting_note=False,
                     awaiting_go=False)
    elif name == "go":
        state["awaiting_go"] = False
    elif name == "task_finished":
        state.setdefault("tasks_done", []).append(d["id"])
        state["task"] = None
        # the next task's judge reads only that task's change, not the slice so far
        # per repo: a slice in another repo starts from its own base (live P6-07)
        tree = (state.get("evaluated") or {}).get("tree")
        if tree:
            state["task_base_tree"] = {"repo": state.get("repo"), "tree": tree}
    elif name == "converged":
        state.setdefault("converged", []).append(d["slice"])
        state["converge_open"] = None
        state["unresolved"] = d.get("unresolved")
    elif name == "converge_delta":
        state["converged"] = [x for x in state.get("converged") or [] if x != d["slice"]]
        state["task"] = None
        state["converge_open"] = {"slice": d["slice"], "summary": d.get("summary") or ""}
    elif name == "awaiting_go":
        state["awaiting_go"] = True
    elif name == "workflow_started":
        state["workflow"] = d.get("grant")
    elif name == "workflow_finished":
        state["workflow"] = None
    elif name == "size_set":
        state["size"] = d["size"]
    elif name == "grant_given":
        state["grant"] = {k: d.get(k) for k in ("kind", "slice", "id")}
        state["grants"] = state.get("grants", 0) + 1
        state["awaiting_go"] = False
        state["workflow"] = None
    elif name in ("grant_ended", "scope_changed"):
        if name == "grant_ended" and d.get("reason") not in ("slice_ready", "ship_prep", "stop",
                                                              "converge"):
            state["parked_grant"] = {"kind": d.get("kind")}  # a park ended it: Resume re-grants
        state["grant"] = None
        state["awaiting_go"] = False
        if name == "scope_changed" and not d.get("override"):
            # an operator `scope:` change drops the old scope's order and task; an
            # accepted-paths override keeps the task it widens (live P6-07: the task
            # was dropped and the judge ran under a small-path token)
            state["authorised"] = None
            state["task"] = None
    elif name == "checkout_acknowledged":
        state["checkout_changed"] = []
    elif name == "artifact_changed" and d.get("reopened"):
        (state.get("approved") or {}).pop(d.get("name"), None)
    elif name == "artifact_changed" and d.get("gate") in ("diff", "ship"):
        state["commit_requested"] = False
    elif name == "cleaned":
        state.update(cleaned=True, clean_choice=None)
    elif name == "clean_failed":
        state["clean_choice"] = None
    elif name == "task_done":
        state["evaluated"] = {k: d.get(k) for k in ("tree", "files", "lines", "diff", "tests", "base_tree")}
    elif name == "tests_locked":
        lock = state.setdefault("test_lock", {}).setdefault(d["repo"], {})
        for path, blob in (d.get("paths") or {}).items():
            lock[path] = {"blob": blob, "task": d.get("task")}
    elif name == "tests_unlocked":
        # D14: for the task that asked, not for the tasks after it
        state.setdefault("unlocked", {}).setdefault(d.get("task") or "t01", []).extend(
            d.get("paths") or [])
    elif name == "judge_verdict":
        state["judge"] = {k: d.get(k) for k in ("verdict", "note", "demoted")}
        if d.get("verdict") == "reject":
            state["judge_rejects"] = state.get("judge_rejects", 0) + 1
        else:
            state["judge_rejects"] = 0
    elif name == "commit_requested":
        state["commit_requested"] = True
    elif name == "commit_failed":
        state.update(commit_requested=False, commit_inflight=False)
    elif name == "ship_committed":
        state["ship"][d["repo"]] = "committed"
        state.update(commit_requested=False, to_verify=None, park_choice=None,
                     commit_inflight=False, shipped={"commit": d["commit"], "tree": d.get("tree"),
                                                    "by": d.get("by")})
    elif name == "parked":
        state["park"] = {"reason": d["reason"], "stage": state["stage"]}
    elif name in ("resumed", "abandoned"):
        state["park"] = None
        pg = state.pop("parked_grant", None)
        if name == "resumed" and pg and d.get("stage") in ("build", "prepare"):
            # the grant a park ended goes on when the operator resumes into its work (4.12)
            state["grants"] = state.get("grants", 0) + 1
            state["grant"] = {"kind": pg.get("kind"), "slice": state.get("slice"),
                              "id": "g%d" % state["grants"]}
            state["workflow"] = None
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
        if d["stage"] == "diff_review":  # back to the diff card: its answer decides again
            state["commit_requested"] = False
    return state


RESULT_KEYS = ("card", "tasks", "repos", "new_topic", "rulings", "existing", "plan", "consumes",
               "slice_repo", "depends", "obligations",
               "remaining", "summary")


def _record_rulings(state, rulings, scope):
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
FOLD = Fold("machine/2", initial, apply)


# --- helpers --------------------------------------------------------------------

def _task_scope(state):
    t = state.get("task") or {}
    return "s%d.%s" % (int(t.get("slice") or 0), t.get("id") or "t01")


def token(state, attempt=None):
    """The current task's builder token (8.1): the S path's synthesised s0.t01, or the
    feature task in its slice."""
    return "%s.%s.b%d" % (state["feature"], _task_scope(state),
                          (state["attempt"] if attempt is None else attempt) + 1)


def is_feature(state):
    return state.get("size") in ("M", "L")


def workflow_due(state):
    """A slice or one-shot grant in build whose next order waits to be released, with
    no workflow already running for it (16.2)."""
    g = state.get("grant") or {}
    tok = state.get("authorised")
    return bool(g.get("kind") in ("slice", "ship_prep") and state["stage"] == "build"
                and state["park"] is None and tok and not live_orders(state)
                and state["orders"][tok]["status"] == "authorised"
                and state.get("workflow") != g.get("id") and _role_of(tok) in ("builder", "judge"))


def grant_args(state):
    """16.2: the grant's remaining work, rebuilt from the ledger every time the grant
    starts or resumes. Compact, because the args are echoed into the main session three
    times per run (the call, the deny text, the notification; live P5-09): each step is
    `<task>.<attempt>`, with `=` in front when its builder is complete and `-` after when
    its judge is; a finished task is not listed. slice.js expands a step to the tokens
    `<scope>.<task>.b<n>`, `.j<n>`, and the rework pair `.b<n+1>`, `.j<n+1>` when `judge`
    is set; janus denies any token that is not the authorised one."""
    g = state.get("grant") or {}
    if not g or state["stage"] != "build":
        return None
    judge = bool(preset(state).get("judge"))
    scope = "%s.s%d" % (state["feature"], state["slice"])
    steps = []
    for tid in _slice_tasks(state):
        cur = (state.get("task") or {}).get("id") == tid
        n = state["attempt"] if cur else 0
        t = "%s.%s" % (scope, tid)
        built = cur and state.get("evaluated") is not None and \
            (state["orders"].get("%s.b%d" % (t, n + 1)) or {}).get("status") == "completed"
        judged = (state["orders"].get("%s.j%d" % (t, n + 1)) or {}).get("status") == "completed"
        steps.append("%s%s.%d%s" % ("=" if built else "", tid, n + 1, "-" if judged else ""))
    conv = None
    if preset(state).get("converge") and state["slice"] not in (state.get("converged") or []):
        conv = feature_token(state, "r")[len(scope) + 1:]  # the next reviewer token in this scope
    return {"grant": g.get("id"), "scope": scope, "judge": judge, "steps": steps, "converge": conv}


def grant_tokens(args):
    """The tokens slice.js asks for, from grant_args' compact form (tests and doctor)."""
    out = []
    for st in args["steps"]:
        built, judged = st.startswith("="), st.endswith("-")
        tid, n = st.strip("=-").rsplit(".", 1)
        t, n = "%s.%s" % (args["scope"], tid), int(n)
        out.append({"b": None if built else "%s.b%d" % (t, n),
                    "j": "%s.j%d" % (t, n) if args["judge"] and not judged else None,
                    "rb": "%s.b%d" % (t, n + 1) if args["judge"] else None,
                    "rj": "%s.j%d" % (t, n + 1) if args["judge"] else None})
    return out


def _spawn_action(state, tok):
    """Spawn the authorised agent; once its spawn was allowed, wait for it (the main
    session's Stop fires before the agent's start releases the order: live P5-09)."""
    role = _role_of(tok)
    if state["orders"][tok].get("spawned"):
        return Action("agent", "wait for the %s (%s); if it never started, spawn janus:%s with "
                      "prompt %s" % (role, tok, role, tok))
    return Action("main", "spawn janus:%s with prompt %s" % (role, tok), "Agent")


def live_orders(state):
    return [t for t, o in state["orders"].items() if o["status"] == "released"]


def _issue(state, gate, *, kind=None, labels=None, detail=None):
    epoch = state["cards"].get(gate, {}).get("epoch", 0) + 1
    return event("card_issued", {"gate": gate, "epoch": epoch, "kind": kind or gate,
                                 "labels": list(labels or LABELS[gate]), "detail": detail or {}})


BUILD_PARKS = ("check_failed", "check_hung", "test_defect", "needs_decision", "needs_context",
               "turn_cap", "wrong_output", "irreversible", "worktree_missing", "head_moved",
               "outside_ownership", "test_edited", "foreign_change", "in_place_moved",
               "in_place_foreign")


def park_labels(reason, detail=None):
    labels = PARK_LABELS.get(reason, LABELS["park"])
    if reason in BUILD_PARKS and (detail or {}).get("stage", "build") != "build":
        labels = LABELS["park"]  # their options act on a builder's work; elsewhere, Resume
    if reason == "env_blocked" and (detail or {}).get("stage") == "build":
        # a builder that reports its environment blocked may only lack a fact the
        # operator can give (live P6-07)
        labels = (RETRY_NOTE,) + tuple(labels)
    if reason == "resize" and not (detail or {}).get("over_caps"):
        labels = LABELS["park"]  # needs_* twice: there is no diff to raise the cap for
    return [l.replace("{age}", str((detail or {}).get("age", "?"))) for l in labels]


def _enter(state, stage, attempt=None):
    """Events a stage's entry brings: its gate's card, or the builder's order."""
    if stage in GATE_OF_STAGE:
        gate = GATE_OF_STAGE[stage]
        labels = LABELS[gate]
        if gate == "slice" and repo_last(state) and not state.get("commit_withheld"):
            labels = ("Approve and commit",) + tuple(labels)
        if gate == "diff" and (state.get("commit_withheld") or (
                state.get("mode") == "in_place" and state.get("foreign"))):
            # 17.3: core.hooksPath missing; 17.2: an operator edit is present in place
            labels = [l for l in labels if l != "Approve and commit"]
        return [_issue(state, gate, labels=labels)]
    if stage == "build":
        if is_feature(state) and not state.get("task"):
            return _next_task(state)
        return [event("order_authorised", {"token": token(state, attempt)})]
    return []


def _slice_tasks(state):
    return [t for t in (state.get("plan") or {}).get(str(state.get("slice")), [])
            if t not in set(state.get("tasks_done") or [])]


def _next_task(state):
    """The slice's next task, or the end of the slice (P5-01; converge: P5-05)."""
    todo = _slice_tasks(state)
    if todo:
        open_ = sorted(set((state.get("consumes") or {}).get(todo[0]) or ()) & open_topics(state))
        if open_:  # 4.6, 4.12: an open question blocks only the tasks that consume it
            return park(state, "needs_decision", {"text": "%s consumes open topics: %s" % (
                todo[0], ", ".join(open_)), "task": todo[0]})
        started = event("task_started", {"id": todo[0], "slice": state["slice"]})
        after = apply(_copy(state), started)
        return [started, event("order_authorised", {"token": token(after), "kind": "build",
                                                    "repo": state.get("repo")})]
    if preset(state).get("converge") and state["slice"] not in (state.get("converged") or []):
        return _role_order(state, "converge")  # 4.10: missing, partial, contradicts, unrequested
    return _slice_end(state)


def _converged(state, data):
    """Converge's verdict: nothing remaining is the slice card; remaining work goes to the
    planner as a delta, always behind a plan card (6.2)."""
    mark = event("converged", {"slice": state["slice"], "remaining": int(data.get("remaining") or 0)})
    after = apply(_copy(state), mark)
    if not data.get("remaining"):
        return [mark] + _slice_end(after)
    g = after.get("grant") or {}
    out = [mark]
    if g:
        out.append(event("grant_ended", {"reason": "converge", "kind": g["kind"], "id": g.get("id")}))
    moved = event("converge_delta", {"slice": state["slice"], "stage": "design",
                                     "summary": str(data.get("summary") or data.get("note") or "")[:600]})
    out.append(moved)
    for e in out[1:]:
        after = apply(_copy(after), e)
    return out + _role_order(after, "design_delta",
                             note=("converge found remaining work: %s" % data.get("summary", ""))[:1500])


def _slice_end(state):
    """The slice is built. A slice grant ends here; a one-shot grant passes the slice
    gate itself (16.2) unless a main-checkout change waits to be acknowledged."""
    g = state.get("grant") or {}
    nxt_tasks = (state.get("plan") or {}).get(str(state["slice"] + 1))
    dis = (state.get("discharges") or {}).get("%s/%s" % (state.get("repo"), state["slice"]), {})
    if g.get("kind") == "ship_prep" and not state.get("checkout_changed") and dis == {} and \
            (repo_last(state) or nxt_tasks):  # a slice still to be designed gets its card
        # (an obligation with consumer hits, or one search cannot discharge, stops it: 4.12)
        auto = event("slice_auto_passed", {"slice": state["slice"], "grant": g.get("id")})
        if repo_last(state):
            ended = event("grant_ended", {"reason": "ship_prep", "kind": g["kind"], "id": g.get("id")})
            moved = event("ship_ready", {"stage": "ship_prep"})
            after = apply(apply(apply(_copy(state), auto), ended), moved)
            return [auto, ended, moved, _issue(after, "ship", kind="ship", labels=LABELS["ship"])]
        opened = event("slice_opened", {"slice": state["slice"] + 1})
        after = apply(apply(_copy(state), auto), opened)
        return [auto, opened] + _next_task(after)
    out = []
    if g.get("kind"):
        out.append(event("grant_ended", {"reason": "slice_ready", "kind": g["kind"], "id": g.get("id")}))
    moved = event("slice_built", {"slice": state["slice"], "stage": "slice_ready"})
    after = state
    for e in out + [moved]:
        after = apply(_copy(after), e)
    return out + [moved] + _enter(after, "slice_ready")


def last_slice(state):
    return not state.get("slices") or state.get("slice") >= max(state["slices"])


def _finish_task(state, before):
    """A feature task is accepted (judge approve or concern, or no judge): its tests
    join the lock, the next task starts or the slice ends."""
    after = state
    for e in before:
        after = apply(_copy(after), e)
    fin = event("task_finished", {"id": (state.get("task") or {}).get("id")})
    locked = _lock_tests(after, (after.get("evaluated") or {}).get("tests"))
    for e in locked + [fin]:
        after = apply(_copy(after), e)
    if (state.get("grant") or {}).get("kind") == "stepwise" and _slice_tasks(after):
        return before + locked + [fin, event("awaiting_go", {})]  # the operator types `go`
    return before + locked + [fin] + _next_task(after)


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
                 delegation="Ask me", check_ids=(), mode="worktree", in_place_branch=None):
    """Intake card answered `Small fix` (6.1). The caller has resolved the repo and
    checked that its branch pattern cannot name the default branch (17.1)."""
    if state["feature"] is not None:
        raise Refused("feature already exists")
    stage = "prepare" if checks_approved else "setup"
    created = event("feature_created", {"id": feature_id, "slug": slug, "size": "S",
                                        "repo": repo, "text": text, "preset": preset,
                                        "delegation": delegation,
                                        "task": synthesise_task(check_ids), "stage": stage,
                                        "mode": mode, "in_place_branch": in_place_branch})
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
    _require_stage(state, "build", *F_STAGES)
    if tok != state["authorised"]:
        raise Refused("token %s is not the authorised order" % tok)
    if pending_gate(state):
        raise Refused("the %s card is waiting for the operator" % pending_gate(state))
    if state["orders"][tok]["status"] != "authorised":
        raise Refused("order %s already released" % tok)
    if live_orders(state):
        raise Refused("another order is live")
    return [event("order_released", {"token": tok, "agent_id": agent_id})]


def order_done(state, tok, *, status, checks_green=False, reconciled=False, files=0, lines=0,
               evidence=None, note=""):
    """The stop pipeline's verdict for the S task (spec 8.4, 6.1). `evidence` (the
    evaluated tree, diff size) rides on task_done for the diff card."""
    _require_stage(state, "build")
    o = state["orders"].get(tok)
    if not o or o["status"] != "released":
        raise Refused("order %s is not live" % tok)
    if _role_of(tok) != "builder":
        raise Refused("order %s is not a builder's" % tok)
    done = event("order_completed", {"token": tok, "status": status})
    if status == "done":
        if not (checks_green and reconciled):
            raise Refused("done needs green checks and a clean reconcile")
        return _task_done(state, [done], dict(evidence or {}, task=(state.get("task") or {}).get("id", "t01"), files=files,
                                              lines=lines))
    if status in ("needs_decision", "needs_context"):
        after = apply(_copy(state), done)
        if after["needs"] >= MAX_NEEDS:
            return [done] + park(after, "resize")
        if status == "needs_decision":  # 10: a small reviewer order makes it one item
            return [done] + _decision_order(after, note)
        return [done] + park(after, status)
    if status in ("test_defect", "env_blocked", "turn_cap", "wrong_output"):
        return [done] + park(state, status)
    raise Refused("unknown status %r" % status)


_PRESETS = None


def preset(state):
    """The feature's preset row (data/presets.json); pure data, read once."""
    global _PRESETS
    if _PRESETS is None:
        import json
        import os
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                               "presets.json")) as f:
            _PRESETS = json.load(f)["presets"]
    return _PRESETS.get(state.get("preset") or "standard", _PRESETS["standard"])


def _task_done(state, before, data):
    """The task's diff is evaluated: S caps, then the judge (strict) or the diff card."""
    files, lines = data["files"], data["lines"]
    after = state
    for e in before:
        after = apply(_copy(after), e)
    if is_feature(state):  # a planned task: its judge (per preset), then the next task
        td = event("task_done", data)
        after = apply(_copy(after), td)
        if preset(state).get("judge"):
            return before + [td, event("order_authorised", {
                "token": judge_token(after), "kind": "verdict", "repo": state["repo"]})]
        return _finish_task(state, before + [td])
    if files > S_CAPS["files"] or lines > S_CAPS["lines"]:
        # the diff is kept and evaluated; the park card offers to raise the cap
        text = "%d files, %d changed lines; a small fix allows %d files, %d lines." % (
            files, lines, S_CAPS["files"], S_CAPS["lines"])
        td = event("task_done", data)
        return before + [td] + park(apply(_copy(after), td), "resize",
                                    {"over_caps": True, "files": files, "lines": lines,
                                     "text": text})
    if preset(state).get("s_judge"):  # 6.1: strict adds the judge
        td = event("task_done", data)
        after = apply(_copy(after), td)
        return before + [td, event("order_authorised", {
            "token": judge_token(after), "kind": "verdict", "repo": state["repo"]})]
    data = dict(data, stage="diff_review")
    return before + _lock_tests(state, data.get("tests")) + \
        _move(after, event("task_done", data), "diff_review")


RECOVER_ACTS = ("Roll back the task", "Roll back to the base", "Re-create at the last snapshot",
                "Unlock the named tests for this task", "Restore the approved version",
                "They are mine: leave them out", "Roll back those paths")
REEVALUATE = ("I fixed it", "Re-run", "Accept the paths into this task", "Adopt it",
              "Acknowledge", "Adopt the new HEAD", "Re-check", ACK_WIDER)


def reevaluated(state, *, ok, files=0, lines=0, evidence=None, park_reason=None, detail=None):
    """`janus recover` re-evaluated the work tree after a park option that keeps the
    work (P2-06): the diff goes on as if the builder had just finished, or parks again."""
    _require_stage(state, "build")
    if live_orders(state) or state["authorised"]:
        raise Refused("an order is live; nothing to re-evaluate")
    if state.get("park_choice") not in REEVALUATE:
        raise Refused("no park option asked for a re-evaluation")
    mark = event("recovered", {"how": state["park_choice"]})
    if not ok:
        return [mark] + park(apply(_copy(state), mark), park_reason, detail)
    return _task_done(state, [mark], dict(evidence or {}, task=(state.get("task") or {}).get("id", "t01"), files=files, lines=lines))


def recovered(state, how):
    """`janus recover` finished a park option's work and the authorised order can go
    ahead as it is (Restore the approved version; Re-create when the order was never
    released)."""
    _require_stage(state, "build")
    if state.get("park_choice") not in RECOVER_ACTS:
        raise Refused("no park option is waiting for recover")
    return [event("recovered", {"how": how})]


def retry_builder(state, *, by="janus", note="", unlock=()):
    """Builder n+1 after a park option that discards nothing but asks for another go
    (Retry, Unlock the named tests, Roll back the task / to the base)."""
    _require_stage(state, "build")
    n = state["attempt"] + 1
    out = []
    if unlock:
        out.append(event("tests_unlocked", {"repo": state["repo"],
                                             "task": (state.get("task") or {}).get("id", "t01"),
                                            "paths": list(unlock)}))
    ev = event("changes_requested", {"attempt": n, "stage": "build", "by": by, "note": note})
    after = state
    for e in out + [ev]:
        after = apply(_copy(after), e)
    return out + [ev] + _enter(after, "build", n)


def judge_token(state):
    return "%s.%s.j%d" % (state["feature"], _task_scope(state), state["attempt"] + 1)


def _lock_tests(state, tests):
    """D14: tests the task added or changed join the feature-wide lock."""
    if not tests:
        return []
    return [event("tests_locked", {"repo": state["repo"], "task": (state.get("task") or {}).get("id", "t01"),
                                   "paths": dict(tests)})]


def judge_done(state, tok, *, verdict, note="", evidence=None, demoted=False):
    """The judge's stop pipeline finished (P2-05). approve or concern: tests lock and
    the diff card; a checkable reject: builder n+1 with the evidence, and the
    second reject parks judge_reject (6.3)."""
    _require_stage(state, "build")
    o = state["orders"].get(tok)
    if not o or o["status"] != "released":
        raise Refused("order %s is not live" % tok)
    if verdict not in ("approve", "reject", "concern"):
        raise Refused("unknown verdict %r" % verdict)
    if _role_of(tok) != "judge":
        raise Refused("order %s is not a judge's" % tok)
    vd = {"token": tok, "verdict": verdict, "note": note, "demoted": demoted}
    if verdict in ("approve", "concern"):
        vd["stage"] = "diff_review"
    out = [event("order_completed", {"token": tok, "status": verdict, "evidence": evidence or [],
                                     "note": note}),
           event("judge_verdict", vd)]
    after = state
    for e in out:
        after = apply(_copy(after), e)
    if verdict in ("approve", "concern"):
        if is_feature(state):
            out[1]["data"].pop("stage", None)  # no diff card per task on the feature path
            return _finish_task(state, out)
        return out + _lock_tests(state, (state.get("evaluated") or {}).get("tests")) + \
            _enter(after, "diff_review")
    if after["judge_rejects"] >= 2:
        return out + park(after, "judge_reject", {"text": note})
    n = after["attempt"] + 1
    why = "; ".join(e.get("command") or "%s at %s:%s" % (e.get("requirement"), e.get("file"),
                                                         e.get("line")) for e in evidence or [])
    retry = event("changes_requested", {"attempt": n, "stage": "build", "by": "judge",
                                        "note": ("the judge rejected it: %s. Evidence: %s"
                                                 % (note, why))[:1000]})
    return out + [retry] + _enter(apply(_copy(after), retry), "build", n)


ROLE_STATUSES = {"approve", "reject", "concern", "done", "needs_context", "turn_cap",
                 "wrong_output"}


def role_done(state, tok, *, status, data=None):
    """A non-builder role's stop pipeline finished (8.4 steps 1-3, 7). Records the
    result; what the stage does with it is the stage's (judge: P2-05; planner,
    reviewer: Phase 3). A turn cap or wrong output parks."""
    _require_live(state)
    o = state["orders"].get(tok)
    if not o or o["status"] != "released":
        raise Refused("order %s is not live" % tok)
    if status not in ROLE_STATUSES:
        raise Refused("unknown role status %r" % status)
    done = event("order_completed", dict(data or {}, token=tok, status=status))
    if status == "wrong_output" and state["park"] is None and o.get("kind") in FEATURE_KINDS:
        # 4.12: only wrong_output retries, once, with evidence (found live: a handed-back
        # agent never sees a block, so its retry is a new attempt carrying the problems).
        # The note is kept for a Resume after the park too (live P6-07: the resumed
        # planner was handed the first attempt's problems, not the latest).
        note = event("value_set", {"field": "retry_note", "value": (
            "your previous draft was rejected: %s" % (data or {}).get("problems", ""))[:1200]})
        if not any(x.get("kind") == o.get("kind") and x.get("result") == "wrong_output"
                   for t, x in state["orders"].items() if t != tok):
            after = apply(apply(_copy(state), done), note)
            return [done, note] + _role_order(after, o["kind"])
        return [done, note] + park(apply(_copy(state), note), status)
    if status in ("turn_cap", "wrong_output") and state["park"] is None:
        return [done] + park(state, status)
    if state["stage"] == "build" and state["park"] is None and o.get("kind") == "decision" \
            and status == "done":
        after = apply(_copy(state), done)
        card = (data or {}).get("card") or {}
        if card.get("labels"):
            return [done, _issue(after, "challenge", kind="challenge", labels=card["labels"],
                                 detail=card.get("detail"))]
        rulings = (data or {}).get("rulings") or []
        if not rulings:  # the item's topic was ruled before: tell the builder that ruling
            had = [r for r in state.get("rulings") or [] if r.get("topic") in
                   ((data or {}).get("existing") or ()) and not r.get("undone")
                   and not r.get("superseded_by")]
            return [done] + _builder_after_ruling(after, had)
        rec = event("rulings_recorded", {"scope": "s0", "rulings": rulings})
        return [done, rec] + _builder_after_ruling(apply(_copy(after), rec), rulings)
    if state["stage"] == "build" and state["park"] is None and o.get("kind") == "decision" \
            and status == "needs_context":
        return [done] + park(apply(_copy(state), done), "needs_decision")
    if o.get("kind") == "converge" and state["stage"] == "build" and state["park"] is None:
        after = apply(_copy(state), done)
        if status == "needs_context":
            return [done] + park(after, "needs_context", {"kind": "converge"})
        if status == "done":
            return [done] + _converged(after, data or {})
    if state["stage"] in F_STAGES and state["park"] is None and o.get("kind") in FEATURE_KINDS:
        after = apply(_copy(state), done)
        if status == "needs_context":
            return [done] + park(after, "needs_context", {"kind": o["kind"]})
        if status == "done":
            return [done] + _feature_next(after, o["kind"], data or {})
    return [done]


STOP_PARKS = ("check_failed", "check_hung", "outside_ownership", "test_edited", "head_moved",
              "obligation_armed",
              "in_place_moved",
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
    _require_stage(state, "build", *F_STAGES)
    o = state["orders"].get(tok)
    if not o or o["status"] != "released":
        raise Refused("order %s is not live" % tok)
    orphaned = event("order_orphaned", {"token": tok})
    if o.get("kind") in FEATURE_KINDS or state["stage"] in F_STAGES:  # a planner, reviewer, ...
        return [orphaned] + _role_order(apply(_copy(state), orphaned), o.get("kind") or "spec")
    if o.get("kind") == "decision":  # the question is still open: ask the reviewer again
        return [orphaned] + _decision_order(apply(_copy(state), orphaned),
                                            state.get("decision_note", ""))
    n = state["attempt"] + 1
    retry = event("changes_requested", {"attempt": n, "stage": "build", "by": "janus",
                                        "note": "the previous attempt was lost; start again"})
    after = apply(apply(_copy(state), orphaned), retry)
    return [orphaned, retry] + _enter(after, "build", n)


def stage_note(state, text):
    """`Request changes` was clicked: the operator's next prompt is the change text
    (7.2 staging); it goes into attempt n+1's order, which is authorised now."""
    _require_stage(state, "build", *F_STAGES)
    if not state.get("awaiting_note"):
        raise Refused("no change text is being waited for")
    text = (text or "").strip()
    if not text:
        raise Refused("the change text is empty")
    ev = event("value_set", {"field": "change_note", "value": text[:2000]})
    if state["stage"] in F_STAGES:  # the planner redrafts with the operator's text
        return [ev] + _role_order(apply(_copy(state), ev), _redraft_kind(state), note=text[:2000])
    return [ev] + _enter(apply(_copy(state), ev), "build")


def commit_seen(state, *, repo, commit, tree_matches, checks_green=None, tree=None, detail=None,
                by=None):
    """A commit is on the branch (janus's after `commit_requested`, or the operator's,
    17.4). Its tree equals the evaluated tree, or the repo's checks re-ran on it:
    green is `done`, red parks check_failed. The commit is recorded either way."""
    pre, state = _ship_unpark(state)
    if (state.get("shipped") or {}).get("commit") == commit:
        raise Refused("commit %s is already recorded" % commit[:12])
    if not tree_matches and checks_green is None:
        raise Refused("the committed tree differs from the evaluated tree: checks must re-run")
    shipped = event("ship_committed", {"repo": repo, "commit": commit, "tree": tree,
                                       "by": by or ("janus" if state["commit_requested"]
                                                    else "operator")})
    if tree_matches or checks_green:
        if is_feature(state) and not last_slice(state):  # 6.2: the next repo's slice
            return pre + [shipped] + _after_repo_ship(apply(_copy(state), shipped))
        return pre + [shipped, event("done", {"stage": "done"})]
    return pre + [shipped] + park(apply(_copy(state), shipped), "check_failed", detail)


def repo_last(state):
    """This slice is its repo's last (6.2: ship prep follows it for that repo)."""
    repo, n = state.get("repo"), state.get("slice") or 0
    sr = state.get("slice_repo") or {}
    return not any(int(k) > n and v == repo for k, v in sr.items()) if sr else last_slice(state)


def _after_repo_ship(state):
    """A repo shipped and slices remain: the next slice's plan card (P6-01); when a
    later slice waits for this repo's release, awaiting_external and the release card
    first (P6-05)."""
    mine = {k for k, v in (state.get("slice_repo") or {}).items() if v == state.get("repo")}
    waits = any(set(str(x) for x in deps) & mine for k, deps in (state.get("depends") or {}).items()
                if int(k) > state["slice"])
    if waits:
        moved = event("awaiting", {"repo": state["repo"], "commit": (state.get("shipped") or {}).get("commit"),
                                   "stage": "awaiting_external"})
        return [moved] + _enter(apply(_copy(state), moved), "awaiting_external")
    return _open_next_slice(state)


def _open_next_slice(state):
    nxt = state["slice"] + 1
    opened = event("slice_opened", {"slice": nxt, "stage": "design"})
    after = apply(_copy(state), opened)
    if not (after.get("plan") or {}).get(str(nxt)):  # listed, not yet designed: design it now
        return [opened] + _role_order(after, "design_delta", note=(
            "slice %d (repo %s) has no tasks yet: add its tasks to tasks.jsonl, keeping every "
            "existing task as it is" % (nxt, (after.get("slice_repo") or {}).get(str(nxt), "?"))))
    return [opened] + _approval_card(after)


def release_seen(state, *, how):
    """6.2: a fetch shows the release landed (ancestry, patch-id or tree): the pending
    release card is answered for the operator as Released."""
    _require_stage(state, "awaiting_external")
    out = []
    if (state["cards"].get("release") or {}).get("status") in ("issued", "shown"):
        out.append(event("card_voided", {"gate": "release", "why": "release seen: %s" % how}))
    out.append(event("release_confirmed", {"repo": state["repo"], "how": how, "by": "fetch"}))
    after = state
    for e in out:
        after = apply(_copy(after), e)
    return out + _open_next_slice(after)


def _on_release(state, option):
    if option == "Park":
        return park(state, "operator_stop")
    passed = event("gate_passed", {"gate": "release", "option": option})
    conf = event("release_confirmed", {"repo": state["repo"], "how": "operator",
                                       "pin": option == "Released"})
    after = apply(apply(_copy(state), passed), conf)
    return [passed, conf] + _open_next_slice(after)


def _ship_unpark(state):
    """A commit seen while a ship park (commit_failed, changed_since_evaluation) is
    pending resolves the park: its card is voided and the stage resumes. Returns
    (events, state after them)."""
    _require_live(state)
    p = state["park"]
    if p is None:
        _require_stage(state, "ship_prep")
        return [], state
    if p["reason"] not in SHIP_PARKS or p["stage"] != "ship_prep":
        raise Refused("feature is parked (%s)" % p["reason"])
    evs = []
    if (state["cards"].get("park") or {}).get("status") in ("issued", "shown"):
        evs.append(event("card_voided", {"gate": "park", "why": "a commit appeared"}))
    evs.append(event("resumed", {"reason": p["reason"], "stage": "ship_prep",
                                 "option": None, "by": "commit"}))
    after = _copy(state)
    for e in evs:
        apply(after, e)
    return evs, after


def commit_failed(state, *, repo, excerpt_hash, detail=None):
    _require_stage(state, "ship_prep")
    if not state["commit_requested"]:
        raise Refused("no commit was requested")
    return [event("commit_failed", {"repo": repo, "excerpt_hash": excerpt_hash})] + \
        park(state, "commit_failed", detail)


def commit_check(state, repo):
    """`janus commit` step 1 (17.4), inside transact(): the diff gate passed at its
    current epoch, no order is live, the repo has commit_requested and no commit.
    Appends nothing; the caller checks 17.1 against the work tree."""
    _require_stage(state, "ship_prep")
    if repo != state["repo"]:
        raise Refused("repo %s is not this feature's" % repo)
    if not state["commit_requested"]:
        raise Refused("no commit was requested")
    if state["ship"].get(repo, "none") != "none":
        raise Refused("%s is already committed" % repo)
    if state["commit_withheld"]:
        raise Refused("commit for me is withheld: %s" % state["commit_withheld"])
    if live_orders(state):
        raise Refused("an order is live")
    gate = "diff" if not is_feature(state) else (
        "ship" if "ship" in state["cards"] else "slice")  # the card that asked for the commit
    if (state["cards"].get(gate) or {}).get("status") != "passed":
        raise Refused("the %s card has not passed at its current epoch" % gate)
    return []


COMMIT_BLOCKS = ("changed_since_evaluation", "check_failed", "resize")


def commit_blocked(state, *, repo, reason, detail=None):
    """`janus commit` found the tree to commit is not the evaluated tree (step 2),
    or `Re-run checks on it` went red: park, nothing committed."""
    _require_stage(state, "ship_prep")
    if reason not in COMMIT_BLOCKS:
        raise Refused("a commit cannot park %r" % reason)
    return park(state, reason, dict(detail or {}, repo=repo))


def commit_detected(state, *, repo, commit, tree, by="operator"):
    """A commit on the branch whose tree is not the evaluated tree: the checks must
    re-run on it (`janus commit`, long Bash entry)."""
    pre, state = _ship_unpark(state)
    if (state.get("to_verify") or {}).get("commit") == commit or \
            (state.get("shipped") or {}).get("commit") == commit:
        raise Refused("commit %s is already known" % commit[:12])
    return pre + [event("commit_detected", {"repo": repo, "commit": commit, "tree": tree,
                                            "by": by})]


def message_changed(state):
    """`janus commit` found the message file is not the one the diff card showed:
    the approval does not cover it, so the diff card is issued again (9.3)."""
    _require_stage(state, "ship_prep")
    if not state["commit_requested"]:
        raise Refused("no commit was requested")
    if is_feature(state):  # the ship card asks again, with the message as it now is
        ev = event("artifact_changed", {"gate": "ship", "what": "message"})
        return [ev, _issue(apply(_copy(state), ev), "ship", kind="ship", labels=LABELS["ship"])]
    ev = event("artifact_changed", {"gate": "diff", "what": "message", "stage": "diff_review"})
    return _move(state, ev, "diff_review")


def ship_prepped(state, *, repo, tree, message_hash, first_line):
    """Ship prep recorded (17.4): the drafted message for the evaluated tree."""
    _require_live(state)
    if state["stage"] not in ("diff_review", "ship_prep", "slice_ready"):
        raise Refused("stage is %s" % state["stage"])
    if state.get("prepped_tree") == tree and state.get("message_hash") == message_hash:
        return []
    return [event("ship_prepped", {"repo": repo, "tree": tree, "message_hash": message_hash,
                                   "first_line": first_line})]


def stage_message(state, *, repo, message_hash, first_line):
    """`set message:` (7.5): the commit message is the diff card's artifact, so the
    card is re-issued at a new epoch with the value shown."""
    _require_stage(state, "diff_review")
    ev = event("value_set", {"field": "message", "repo": repo, "hash": message_hash,
                             "first_line": first_line})
    return [ev] + bump_card(apply(_copy(state), ev), "diff")


def cleaned(state, *, repo, removed, branch_kept=None):
    """`janus clean` did its work (17.5): after Abandon, or after the clean card."""
    if state["stage"] not in TERMINAL:
        raise Refused("feature is %s, not done or abandoned" % state["stage"])
    if state["cleaned"]:
        raise Refused("already cleaned")
    if state["stage"] == "done" and state["clean_choice"] != CLEAN_LABELS[0]:
        raise Refused("the clean card has not been answered `%s`" % CLEAN_LABELS[0])
    if live_orders(state):
        raise Refused("an order is live")
    return [event("cleaned", {"repo": repo, "removed": removed, "branch_kept": branch_kept})]


def park(state, reason, detail=None):
    _require_live(state)
    if reason not in PARK_REASONS:
        raise Refused("unknown park reason %r" % reason)
    if state["park"] is not None:
        raise Refused("already parked (%s)" % state["park"]["reason"])
    detail = dict(detail or {}, reason=reason, stage=state["stage"])
    ended = [event("grant_ended", {"reason": reason, "kind": state["grant"]["kind"],
                                   "id": state["grant"].get("id")})] if state.get("grant") else []
    return ended + [event("parked", {"reason": reason})] + \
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
    if state["park"]:
        return "park"
    if state["stage"] == "ship_prep" and \
            state["cards"].get("ship", {}).get("status") in ("issued", "shown", "unanswered", "voided"):
        return "ship"
    if state["stage"] in FEATURE_GATES:
        for g in FEATURE_GATES[state["stage"]]:
            if state["cards"].get(g, {}).get("status") in ("issued", "shown", "unanswered",
                                                            "voided"):
                return g
        return None
    if state["stage"] == "build" and \
            state["cards"].get("challenge", {}).get("status") in ("issued", "shown", "unanswered",
                                                                  "voided"):
        return "challenge"  # a builder's needs_decision, as a question (10)
    if state["stage"] == "build" and \
            state["cards"].get("hand_edit", {}).get("status") in ("issued", "shown", "unanswered"):
        return "hand_edit"
    return GATE_OF_STAGE.get(state["stage"])


def pending_gate(state):
    """The gate whose card the main session must show now, if any: the machine's
    current gate first, else the most recently issued generic card."""
    live = {g: c for g, c in state["cards"].items() if c.get("status") in ("issued", "shown")}
    if "verb" in live:  # a typed verb's confirm card (7.5) comes before the card it may change
        return "verb"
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
    if gate == "challenge":
        return "card:challenge"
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
    out = []
    if state.get("checkout_changed"):  # D9: acknowledged on this card, or not approved
        if (state["cards"]["diff"].get("answers") or {}).get(ACK_HEADER) != ACK_LABELS[0]:
            c = state["cards"]["diff"]
            note = "Approving needs the main-checkout change acknowledged (%s)." % ACK_HEADER
            return [_issue(state, "diff", labels=c["labels"],
                           detail=dict(c.get("detail") or {}, note=note))]
        out.append(event("checkout_acknowledged", {"paths": state["checkout_changed"]}))
    out.append(event("gate_passed", {"gate": "diff", "option": option, "stage": "ship_prep"}))
    if option == "Approve and commit":
        out.append(event("commit_requested", {"repo": state["repo"]}))
    return out


def _on_park(state, option):
    stage = state["park"]["stage"]
    if option in ("Edit the recipe", "Raise the time box"):
        # env_blocked: back to setup with a fresh setup card; check_hung: the check is
        # re-staged with a longer time box and re-approved there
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
    if option == "Re-open the gate with my edit":  # artifact_edited: the gate decides again
        pd = state["cards"]["park"].get("detail") or {}
        gate = pd.get("gate")
        resumed = event("resumed", {"reason": state["park"]["reason"], "stage": stage,
                                    "option": option})
        out = [event("gate_passed", {"gate": "park", "option": option}), resumed]
        if pd.get("name"):  # no longer approved: the re-opened gate approves it again
            out.append(event("artifact_changed", {"name": pd["name"], "reopened": True}))
        if gate and gate in state["cards"]:
            c = state["cards"][gate]
            out.append(_issue(state, gate, kind=c.get("kind"), labels=c.get("labels"),
                              detail=dict(c.get("detail") or {}, note="Re-opened with your edit.")))
        return out
    if state["park"]["reason"] == "budget_80" and option == "Continue":
        # acknowledged for this month (the release re-checks)
        return [event("gate_passed", {"gate": "park", "option": option}),
                event("value_set", {"field": "budget_ack",
                                    "value": (state["cards"]["park"].get("detail") or {}).get("month")}),
                event("resumed", {"reason": "budget_80", "stage": stage, "option": option})]
    if option == ACK_WIDER:  # obligation_armed: the named files join what was acknowledged;
        # `janus recover` then re-evaluates the work as it is (REEVALUATE)
        pd = state["cards"]["park"].get("detail") or {}
        return [event("gate_passed", {"gate": "park", "option": option}),
                event("obligations_acknowledged", {
                    "task": (state.get("task") or {}).get("id"), "repo": state.get("repo"),
                    "files": list(pd.get("paths") or []), "note": state.get("migration_note")}),
                event("resumed", {"reason": state["park"]["reason"], "stage": stage,
                                  "option": option})]
    if option == ACCEPT_AS_IS:  # judge_reject: the operator overrides the judge
        resumed = event("resumed", {"reason": state["park"]["reason"], "stage": "diff_review",
                                    "option": option, "override": True})
        return [event("gate_passed", {"gate": "park", "option": option}), resumed] + \
            _lock_tests(state, (state.get("evaluated") or {}).get("tests")) + \
            _enter(apply(_copy(state), resumed), "diff_review")
    if option == RETRY_NOTE:  # the operator's next prompt is the note for builder n+1
        resumed = event("resumed", {"reason": state["park"]["reason"], "stage": "build",
                                    "option": option})
        return [event("gate_passed", {"gate": "park", "option": option}), resumed,
                event("changes_requested", {"attempt": state["attempt"] + 1, "stage": "build",
                                            "awaiting_note": True})]
    if state["park"]["reason"] == "commit_failed" and option == "Try again":
        return [event("gate_passed", {"gate": "park", "option": option}),
                event("resumed", {"reason": "commit_failed", "stage": stage, "option": option}),
                event("commit_requested", {"repo": state["repo"]})]
    resumed = event("resumed", {"reason": state["park"]["reason"], "stage": stage,
                                "option": option})
    out = [event("gate_passed", {"gate": "park", "option": option}), resumed]
    after = state
    for e in out:
        after = apply(_copy(after), e)
    # re-enter the stage: a fresh card for a gate stage; a fresh order in build
    if stage in GATE_OF_STAGE:
        out += _enter(after, stage)  # a fresh card for the stage's gate
    elif stage == "ship_prep" and "ship" in state["cards"] and not state.get("commit_requested") \
            and not state.get("shipped"):
        out.append(_issue(after, "ship", kind="ship", labels=LABELS["ship"]))
    elif stage in F_STAGES:
        out += _feature_resume(after)
    elif stage == "build" and (option in REEVALUATE or option in RECOVER_ACTS) \
            and state["park"]["reason"] not in ("fresh_unverified", "repo_missing",
                                                "default_branch", "answer_timeout"):
        pass  # `janus recover` does the work the option names (P2-06)
    elif stage == "build" and not after["authorised"] and not after.get("awaiting_note") \
            and pending_gate(after) is None:  # a card still waiting (a challenge) goes first
        n = after["attempt"] + 1
        ev = event("changes_requested", {"attempt": n, "stage": "build"})
        out += [ev] + _enter(apply(_copy(after), ev), "build", n)
    return out


def _on_hand_edit(state, option):
    """Adopt: the edited tree becomes the snapshot. Exclude: the answer hook rolls
    the work tree back to the last snapshot (rollback point first); the snapshot stays."""
    c = state["cards"]["hand_edit"]
    d = c.get("detail") or {}
    shown = (c.get("artifacts") or {}).get("tree")  # the tree the operator saw
    tree = (shown or d.get("tree")) if option == ADOPT_EDIT else d.get("last")
    return [event("gate_passed", {"gate": "hand_edit", "option": option}),
            event("reconciled", {"phase": "hand_edit", "tree": tree, "option": option})]


def hand_edit(state, *, tree):
    """11: the work tree differs from the last snapshot when an order is about to be
    released: the release is refused and the adopt-or-exclude card raised (once)."""
    _require_stage(state, "build")
    if not state["authorised"] or state["orders"][state["authorised"]]["status"] != "authorised":
        raise Refused("no order is waiting for release")
    if not state.get("last_tree") or tree == state["last_tree"]:
        raise Refused("the work tree equals the last snapshot")
    if pending_gate(state) == "hand_edit":
        return []
    return [_issue(state, "hand_edit", kind="confirm", labels=LABELS["hand_edit"],
                   detail={"tree": tree, "last": state["last_tree"],
                           "text": "The work tree changed since janus last looked at it "
                                   "(an edit between orders). Keep the edit, or roll it back?"})]


ON_ANSWER = {"setup": _on_setup, "diff": _on_diff, "park": _on_park, "hand_edit": _on_hand_edit,
             "challenge": None, "spec": None, "plan": None}  # filled in below

# --- feature path (6.2) through the plan card -------------------------------------

FEATURE_KINDS = SPEC_KINDS + DESIGN_KINDS + ("challenge", "knowledge", "converge")


def feature_token(state, letter):
    """`<feature>.s0.t00.<p|r><n>` at the spec, `s<slice>` at a design (8.1). The
    attempt is one more than the orders already issued with that prefix."""
    scope = "s0" if state["stage"] == "spec" else "s%d" % state["slice"]
    prefix = "%s.%s.t00.%s" % (state["feature"], scope, letter)
    n = 1 + sum(1 for t in state["orders"] if t.startswith(prefix) and t[len(prefix):].isdigit())
    return prefix + str(n)


def _role_order(state, kind, note=None):
    letter = {"challenge": "r", "converge": "r", "knowledge": "c"}.get(kind, "p")
    data = {"token": feature_token(state, letter), "kind": kind,
            "repo": state.get("repo")}
    if note:
        data["note"] = note
    return [event("order_authorised", data)]


def _redraft_kind(state):
    return "spec_delta" if state["stage"] == "spec" else "design_delta"


def intake_feature(state, *, feature_id, slug, repo=None, text="", preset="standard",
                   delegation="Ask me", knowledge_missing=False):
    """Intake card answered `Feature` (6.2): stage spec, the planner's order."""
    if state["feature"] is not None:
        raise Refused("feature already exists")
    created = event("feature_created", {"id": feature_id, "slug": slug, "size": "feature",
                                        "repo": repo, "text": text, "preset": preset,
                                        "delegation": delegation, "task": None, "stage": "spec",
                                        "knowledge_missing": bool(knowledge_missing)})
    return [created] + _role_order(apply(_copy(state), created), "spec")


def _challenge_on(state):
    return bool(preset(state).get("challenge", True))


def _approval_card(state, detail=None):
    gate = "spec" if state["stage"] == "spec" else "plan"
    labels = list(LABELS[gate])
    if gate == "plan" and state.get("size") == "L":  # U6: no one-shot grant for L
        labels.remove("Approve and run to ship prep")
    return [_issue(state, gate, labels=labels, detail=detail)]


def _feature_next(state, kind, data):
    """What follows a planner or reviewer draft that was ingested (`done`)."""
    if kind == "spec":
        return _role_order(state, "challenge") if _challenge_on(state) else _approval_card(state)
    if kind == "knowledge":  # cards ingested: the planner designs with them
        done = event("value_set", {"field": "knowledge_missing", "value": False})
        return [done] + _role_order(apply(_copy(state), done), "design")
    if kind == "challenge":
        card = data.get("card") or {}
        if card.get("labels"):  # admitted items to ask (P3-03, P3-04)
            return [_issue(state, "challenge", kind="challenge", labels=card["labels"],
                           detail=card.get("detail"))]
        if data.get("rulings"):  # nothing to ask, but P2s auto-ruled or items delegated
            scope = "s0" if state["stage"] == "spec" else "s%d" % state["slice"]
            rec = event("rulings_recorded", {"scope": scope, "rulings": data["rulings"]})
            return [rec] + _role_order(apply(_copy(state), rec), _redraft_kind(state))
        return _approval_card(state)  # nothing to ask: straight to approval
    if kind in DESIGN_KINDS and data.get("plan"):  # the tasks per slice, from tasks.jsonl
        rec = event("plan_recorded", {"plan": data["plan"], "consumes": data.get("consumes") or {},
                                      "obligations": data.get("obligations") or [],
                                      "slice_repo": data.get("slice_repo") or {},
                                      "depends": data.get("depends") or {},
                                      "reopens": data.get("reopens") or {}})
        state = apply(_copy(state), rec)
        co = state.get("converge_open") or {}
        undone = [t for t in (state.get("plan") or {}).get(str(state["slice"])) or []]
        if kind == "design_delta" and co.get("slice") == state["slice"] and not undone:
            # live P6-07: the redesign added no task for converge's findings, and every
            # re-run of converge found them again (a paid loop). The slice card shows
            # them; the operator approves or asks for changes.
            mark = event("converged", {"slice": state["slice"], "remaining": 0,
                                       "unresolved": co.get("summary") or "see the converge note"})
            return [rec, mark] + _slice_end(apply(_copy(state), mark))
        return [rec] + _feature_next(state, kind, dict(data, plan=None))
    if kind == "design":
        out, after = [], state
        if state.get("size") not in ("M", "L"):  # the first design decides M or L
            if not isinstance(data.get("tasks"), int):
                raise Refused("the first design's task count is needed to size the feature")
            large = int(data.get("tasks") or 0) > LARGE["tasks"] or \
                int(data.get("repos") or 1) > LARGE["repos"]
            out.append(event("size_set", {"size": "L" if large else "M",
                                          "tasks": data.get("tasks"), "repos": data.get("repos")}))
            after = apply(_copy(state), out[0])
        if _challenge_on(state) and (state["slice"] == 1 or data.get("new_topic")):
            return out + _role_order(after, "challenge")
        return out + _approval_card(after)
    return _approval_card(state)  # a delta: the redraft goes to approval


def _feature_resume(state):
    """A park in spec or design was resumed: whatever the stage was last doing, again.
    The newest of the stage's unpassed card and its last role order wins: a card is
    shown again; a role order that stopped short is authorised again (with the
    operator's change text for a redraft); one that finished goes on as it would have."""
    if state["authorised"] or live_orders(state) or state.get("awaiting_note"):
        return []
    card = None
    for g in FEATURE_GATES[state["stage"]]:
        c = state["cards"].get(g) or {}
        if c.get("status") in ("issued", "shown"):
            return []
        if c.get("status") in ("answered", "unanswered", "voided") and \
                (card is None or c.get("seq", 0) > card[1].get("seq", 0)):
            card = (g, c)
    scope = "s0" if state["stage"] == "spec" else "s%d" % state["slice"]
    mine = [o for t, o in state["orders"].items() if o.get("kind") in FEATURE_KINDS
            and t.split(".")[1] == scope]
    last = mine[-1] if mine else None
    if card and (last is None or card[1].get("seq", 0) > last.get("seq", 0)):
        g, c = card
        return [_issue(state, g, kind=c.get("kind"), labels=c["labels"], detail=c.get("detail"))]
    if last and last.get("result") == "done":
        return _feature_next(state, last["kind"], last.get("data") or {})
    kind = last["kind"] if last else ("spec" if state["stage"] == "spec" else "design")
    note = state.get("change_note") if kind in ("spec_delta", "design_delta") else None
    return _role_order(state, kind, note=note)


def _change_request(state, gate):
    """`Request changes` on a spec or plan card: typed text goes to the planner at once;
    a click waits for the next prompt (7.2 staging), then stage_note."""
    c = state["cards"][gate]
    typed = (c.get("answers") or {}).get(CARD_HEADER[gate])
    passed = event("gate_passed", {"gate": gate, "option": "Request changes"})
    if typed and typed not in c["labels"]:
        note = event("value_set", {"field": "change_note", "value": typed[:2000]})
        after = apply(apply(_copy(state), passed), note)
        return [passed, note] + _role_order(after, _redraft_kind(state), note=typed[:2000])
    return [passed, event("changes_requested", {"attempt": state["attempt"],
                                                "awaiting_note": True})]


def _on_challenge(state, option):
    from janus import pushback
    """Rulings recorded (decision records: P3-05); the planner writes them into the
    artifact as a delta, which then goes to approval. Every ruling reaches the
    artifact this way (6.2's "if rulings changed text" is decided by the planner
    seeing them, not guessed here). Open P0/P1 items behind `Go through them` are
    P3-04's follow-up cards; the spec card is issued only after them."""
    c = state["cards"]["challenge"]
    rulings, queue = pushback.rulings_from(c.get("detail") or {}, c.get("answers") or {}, option)
    scope = "s0" if state["stage"] in ("spec", "build") else "s%d" % state["slice"]
    passed = event("gate_passed", {"gate": "challenge", "option": option, "scope": scope,
                                   "rulings": rulings})
    after = apply(_copy(state), passed)
    if queue:  # more questions this round: the next card, carrying the rest
        nxt = queue[0]
        detail = dict(nxt["detail"], next_cards=queue[1:])
        return [passed, _issue(after, "challenge", kind="challenge", labels=nxt["labels"],
                               detail=detail)]
    if state["stage"] == "build":
        return [passed] + _builder_after_ruling(after, rulings)
    return [passed] + _role_order(after, _redraft_kind(state))


def _decision_order(state, note):
    """10: the builder's needs_decision note becomes one reviewer item."""
    prefix = "%s.%s.r" % (state["feature"], _task_scope(state))
    n = 1 + sum(1 for t in state["orders"] if t.startswith(prefix))
    return [event("order_authorised", {"token": prefix + str(n), "kind": "decision",
                                       "repo": state.get("repo"), "note": (note or "")[:1200]})]


def _builder_after_ruling(state, rulings):
    """The ruling goes to builder attempt n+1 as its note."""
    text = "; ".join("%s: %s" % (r.get("topic"), r.get("answer")) for r in rulings) or \
        "no ruling was needed"
    n = state["attempt"] + 1
    ev = event("changes_requested", {"attempt": n, "stage": "build", "by": "janus",
                                     "note": ("the operator decided: %s" % text)[:1000]})
    return [ev] + _enter(apply(_copy(state), ev), "build", n)


def undo_decision(state, did, consumers=()):
    """`undo <id>` after its confirm card (7.5): the decision is withdrawn, its topic
    reopens, and exactly the tasks that consume the topic are marked stale (4.6)."""
    _require_live(state)
    r = next((r for r in state.get("rulings") or [] if r.get("id") == did), None)
    if r is None:
        raise Refused("no decision %s" % did)
    if r.get("undone"):
        raise Refused("decision %s is already undone" % did)
    if r.get("superseded_by"):
        raise Refused("decision %s was superseded by %s; undo that one" % (did, r["superseded_by"]))
    return [event("decision_undone", {"id": did, "topic": r.get("topic"),
                                      "stale": sorted(set(consumers))})]


def defer_decision(state, did):
    """`defer <id>` after its confirm card: the topic stays open and blocks its
    consumers until it is ruled again; nothing goes stale."""
    _require_live(state)
    r = next((r for r in state.get("rulings") or [] if r.get("id") == did), None)
    if r is None or r.get("undone") or r.get("superseded_by"):
        raise Refused("no active decision %s" % did)
    return [event("decision_undone", {"id": did, "topic": r.get("topic"), "stale": [],
                                      "deferred": True})]


def stop_grant(state):
    """`stop` (7.5): end the grant and park operator_stop. Always acts; fails safe."""
    _require_live(state)
    if state["park"] is not None:
        raise Refused("already parked (%s)" % state["park"]["reason"])
    if not state.get("grant"):
        return park(state, "operator_stop")
    g = state["grant"]
    ended = event("grant_ended", {"reason": "stop", "kind": g["kind"], "id": g.get("id")})
    return [ended] + park(apply(_copy(state), ended), "operator_stop")  # Resume will not re-grant


def go(state):
    """`go` (7.5): stepwise, authorise the next task; never crosses a gate."""
    _require_stage(state, "build")
    if (state.get("grant") or {}).get("kind") != "stepwise":
        raise Refused("no stepwise grant is running")
    if not state.get("awaiting_go") or state.get("authorised") or live_orders(state):
        raise Refused("the current task is not finished")
    return [event("go", {})] + _next_task(dict(state, awaiting_go=False))


def scope_change(state, text):
    """`scope: <text>` after its confirm card (7.5): the grant ends, the approved spec
    is re-opened, the stage goes back to spec and the planner gets a delta order."""
    _require_live(state)
    if state.get("size") == "S":
        raise Refused("a small fix has no spec; abandon it and start a feature")
    if live_orders(state):
        raise Refused("an order is running; wait for it or type stop first")
    text = (text or "").strip()
    if not text:
        raise Refused("the scope text is empty")
    out = []
    if state["park"] is not None:
        out.append(event("resumed", {"reason": state["park"]["reason"], "stage": state["stage"],
                                     "option": "scope"}))
    out.append(event("scope_changed", {"text": text[:2000], "stage": "spec"}))
    out.append(event("artifact_changed", {"name": "spec.md", "reopened": True}))
    out.append(event("value_set", {"field": "change_note", "value": text[:2000]}))
    after = state
    for e in out:
        after = apply(_copy(after), e)
    return out + _role_order(after, "spec_delta", note=text[:2000])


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


def blocked_by(state, task):
    """4.6: an open question blocks only the tasks that consume its topic."""
    return sorted(set(task.get("consumes_topics") or ()) & open_topics(state))


def _on_spec(state, option):
    if option == "Park":
        return park(state, "operator_stop")
    if option == "Request changes":
        return _change_request(state, "spec")
    approved = state["cards"]["spec"].get("artifacts") or {}
    passed = event("gate_passed", {"gate": "spec", "option": option, "approved": approved,
                                   "stage": "design"})
    opened = event("slice_opened", {"slice": 1})
    after = apply(apply(_copy(state), passed), opened)
    if state.get("knowledge_missing"):  # 13.4: the cartographer first, once per repo
        return [passed, opened] + _role_order(after, "knowledge")
    return [passed, opened] + _role_order(after, "design")


def _on_plan(state, option):
    if option == "Request changes":
        return _change_request(state, "plan")
    if option not in GRANTS or (option == "Approve and run to ship prep" and state.get("size") == "L"):
        raise Refused("%r is not a grant here" % option)
    approved = state["cards"]["plan"].get("artifacts") or {}
    # a repo's first slice prepares it first (17.3): base, work tree, recipe, first check
    stage = "build" if state.get("repo") in (state.get("bases") or {}) else "prepare"
    c = state["cards"]["plan"]
    here = []
    # P5-10: `Where 1` is the feature's repo when it enters build for the first time (the
    # card asks only then, and only where 17.2 allows in place); `Here, on <branch>`
    ans = (c.get("answers") or {}).get("Where 1") or ""
    if ans.startswith("Here, on ") and stage == "prepare":
        here.append(event("mode_set", {"repo": state.get("repo"), "mode": "in_place",
                                       "in_place_branch": ans[len("Here, on "):].strip()}))
    acks = [event("obligations_acknowledged", {"note": state.get("migration_note"),
                                               "count": len(state.get("obligations") or [])})] \
        if any(not o.get("acknowledged") for o in state.get("obligations") or []) else []
    out = here + acks + [event("gate_passed", {"gate": "plan", "option": option, "approved": approved,
                                               "stage": stage}),
           event("grant_given", {"kind": GRANTS[option], "slice": state["slice"],
                                 "id": "g%d" % (state.get("grants", 0) + 1)})]
    after = state
    for e in out:
        after = apply(_copy(after), e)
    return out + _enter(after, stage)


def _on_slice(state, option):
    """6.2 slice_ready: the next slice's plan card, or ship prep after the last."""
    if option == "Park":
        return park(state, "operator_stop")
    if option == "Request changes":
        moved = event("gate_passed", {"gate": "slice", "option": option, "stage": "design"})
        c = state["cards"]["slice"]
        typed = (c.get("answers") or {}).get(CARD_HEADER["slice"])
        after = apply(_copy(state), moved)
        if typed and typed not in c["labels"]:
            note = event("value_set", {"field": "change_note", "value": typed[:2000]})
            return [moved, note] + _role_order(apply(_copy(after), note), "design_delta",
                                               note=typed[:2000])
        return [moved, event("changes_requested", {"attempt": state["attempt"],
                                                   "awaiting_note": True})]
    if repo_last(state):  # the repo's last slice: its ship prep (one repo at a time)
        out = [event("gate_passed", {"gate": "slice", "option": option, "stage": "ship_prep"})]
        if option == "Approve and commit":
            out.append(event("commit_requested", {"repo": state["repo"]}))
        return out
    nxt = state["slice"] + 1
    passed = event("gate_passed", {"gate": "slice", "option": option, "stage": "design"})
    opened = event("slice_opened", {"slice": nxt})
    after = apply(apply(_copy(state), passed), opened)
    if not (after.get("plan") or {}).get(str(nxt)):  # listed, not yet designed
        return [passed, opened] + _role_order(after, "design_delta", note=(
            "slice %d has no tasks yet: add its tasks to tasks.jsonl, keeping every existing "
            "task as it is" % nxt))
    return [passed, opened] + _approval_card(after)


def _on_ship(state, option):
    """6.2: after a one-shot grant. One-shot grants never commit by themselves."""
    if option == "Park":
        return park(state, "operator_stop")
    out = [event("gate_passed", {"gate": "ship", "option": option})]
    if option == "Commit for me":
        out.append(event("commit_requested", {"repo": state["repo"]}))
    return out


ON_ANSWER.update(challenge=_on_challenge, spec=_on_spec, plan=_on_plan, slice=_on_slice,
                 ship=_on_ship, release=_on_release)


# --- next action ----------------------------------------------------------------

@dataclass(frozen=True)
class Action:
    who: str      # main | agent | operator | none
    text: str
    verb: str = field(default="")


def _role_of(tok):
    letter = tok.rsplit(".", 1)[-1][:1]
    return {"p": "planner", "r": "reviewer", "b": "builder", "j": "judge",
            "c": "cartographer"}.get(letter, "builder")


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
    gate = pending_gate(state)
    if stage in TERMINAL:
        if gate:  # the clean card
            if state["cards"][gate]["status"] == "issued":
                return Action("main", "call AskUserQuestion (janus shows the %s card)" % gate,
                              "AskUserQuestion")
            return Action("operator", "answer the %s card" % gate)
        if not state["cleaned"] and (stage == "abandoned" or (
                state["clean_choice"] and state.get("bases"))):
            return Action("main", "run `janus clean %s`" % f, "janus clean")
        return Action("none", "feature %s is %s" % (f, stage))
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
    if stage in F_STAGES:
        tok = state["authorised"]
        if tok and state["orders"][tok]["status"] == "authorised":
            return _spawn_action(state, tok)
        if live_orders(state):
            if state.get("recover_choice") or orphaned:
                return Action("main", "run `janus recover %s`" % f, "janus recover")
            live = live_orders(state)[0]
            return Action("agent", "wait for the %s (%s)" % (_role_of(live), live))
        if state.get("awaiting_note"):
            return Action("operator", "type what should change; your next prompt goes to "
                          "the planner")
        return Action("operator", "send any prompt to continue")
    if stage == "build" and workflow_due(state):
        return Action("main", "call the Workflow tool (not Skill) with name janus:slice and args %s"
                      % json.dumps(grant_args(state), separators=(",", ":")), "Workflow")
    if stage == "build" and state.get("workflow") and \
            state.get("workflow") == (state.get("grant") or {}).get("id"):
        return Action("agent", "wait for the workflow janus:slice (grant %s)" % state["workflow"])
    if stage == "build":
        tok = state["authorised"]
        if tok and state["orders"][tok]["status"] == "authorised":
            return _spawn_action(state, tok)
        if live_orders(state):
            if state.get("recover_choice") or orphaned:
                return Action("main", "run `janus recover %s`" % f, "janus recover")
            live = live_orders(state)[0]
            return Action("agent", "wait for the %s (%s)" % (_role_of(live), live))
        if state.get("awaiting_note"):
            return Action("operator", "type what should change; your next prompt goes to "
                          "the builder")
        if state.get("awaiting_go"):
            return Action("operator", "type `go` for the next task (stepwise)")
        return Action("main", "run `janus recover %s`" % f, "janus recover")
    if stage == "ship_prep":
        if state["commit_requested"] or state["to_verify"]:
            return Action("main", "run `janus commit %s %s`" % (f, state["repo"]), "janus commit")
        if state["shipped"]:
            return Action("operator", "checks failed on commit %s: commit a fix on the feature "
                          "branch" % state["shipped"]["commit"][:12])
        return Action("operator", "commit the change on the feature branch (`janus ship %s` "
                      "prints the message and the commands)" % f)
    raise AssertionError("stage %r has no next action" % stage)
