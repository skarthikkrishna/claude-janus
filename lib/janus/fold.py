"""The fold of the state machine (spec 6, 5.3): ledger events -> feature state.

Any event whose data carries "stage" moves the stage there; the rest update cards,
orders, parks, the ship record and the feature path's plan. Pure: no I/O, no clock.
The guards that decide which events to append live in machine.py.
"""
from janus import decisions, tokens
from janus.ledger import Fold
from janus.parks import CLEAN_LABELS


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
            # feature path: the slice whose design is open, the grant
            "slice": 0, "grant": None}


def _card(state, gate):
    return state["cards"].setdefault(gate, {"epoch": 0, "status": None})


# `value_set` fields that are stored as they come
PLAIN_FIELDS = ("budget_ack", "conductor_drift", "knowledge_missing", "retry_note", "migration_note",
                "knowledge_refresh", "economy", "reguard")


def apply(state, ev):
    name, d = ev["ev"], ev.get("data", {})
    state["seq"] = ev.get("seq", state["seq"])
    if name == "feature_created":
        state.update(feature=d["id"], slug=d["slug"], size=d["size"], repo=d["repo"],
                     text=d.get("text", ""), preset=d.get("preset", "standard"),
                     task=d.get("task"), mode=d.get("mode") or "worktree",
                     delegation=d.get("delegation") or "Ask me",
                     knowledge_missing=bool(d.get("knowledge_missing")),
                     in_place_branch=d.get("in_place_branch"), where_default=d.get("where"))
        state["ship"] = {d["repo"]: "none"} if d.get("repo") else {}
    elif name == "card_issued":
        c = _card(state, d["gate"])
        c.update(epoch=d["epoch"], status="issued", kind=d["kind"], labels=list(d["labels"]),
                 detail=d.get("detail") or {}, tool_use_id=None, option=None, hash=None,
                 artifacts={}, seq=ev.get("seq", state["seq"]))
    elif name == "card_shown":
        c = _card(state, d["gate"])
        c.update(status="shown", tool_use_id=d["tool_use_id"], shown_epoch=c["epoch"],
                 hash=d.get("hash"), artifacts=d.get("artifacts") or {}, asked=d.get("asked") or [])
    elif name == "card_answered":
        _card(state, d["gate"]).update(status="answered", option=d["option"],
                                       answers=d.get("answers") or {})
    elif name in ("card_unanswered", "card_voided"):
        _card(state, d["gate"])["status"] = name[len("card_"):]
    elif name == "gate_passed":
        _card(state, d["gate"])["status"] = "passed"
        if d.get("approved"):  # 9.3: approved artifacts are re-hashed at every release
            state.setdefault("approved", {}).update(d["approved"])
        if d["gate"] == "challenge":
            decisions.record_rulings(state, d.get("rulings"), d.get("scope"))
        if d["gate"] == "recover":
            state["recover_choice"] = d.get("option")
        elif d["gate"] == "clean":
            state["clean_choice"] = d.get("option") if d.get("option") == CLEAN_LABELS[0] else None
    elif name == "rulings_recorded":
        decisions.record_rulings(state, d.get("rulings"), d.get("scope"))
    elif name == "decision_undone":
        for r in state.get("rulings") or []:
            if r.get("id") == d["id"]:
                r["undone"] = True
                if d.get("deferred"):
                    r["deferred"] = True
    elif name == "order_authorised":
        if d.get("kind") == "decision":
            state["decision_note"] = d.get("note", "")
        state["orders"][d["token"]] = {"status": "authorised", "agent": None,
                                       "kind": d.get("kind"), "repo": d.get("repo"),
                                       "note": d.get("note"), "seq": ev.get("seq", state["seq"])}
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
        if d["status"] in ("needs_decision", "needs_context") and tokens.role_of(d["token"]) == "builder":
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
    elif name == "value_set" and d.get("field") in PLAIN_FIELDS:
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
        if d.get("how") == "operator":  # 6.2, 13.5: the consumer's fetch must finish after this
            nxt = (state.get("slice_repo") or {}).get(str((state.get("slice") or 0) + 1))
            state["release_wait"] = {"repo": nxt or d["repo"], "provider": d["repo"],
                                     "at": ev.get("ts")}
    elif name == "release_fetched":
        state["release_wait"] = None
        state["park_choice"] = None
    elif name == "obligations_acknowledged":
        for o in state.get("obligations") or []:
            o["acknowledged"] = True
        if d.get("files"):  # a wider change accepted on the obligation_armed card
            state.setdefault("obligations", []).append(
                {"task": d.get("task"), "repo": d.get("repo"), "files": list(d["files"]),
                 "acknowledged": True, "wider": True})
        state["migration_note"] = d.get("note")
    elif name == "obligations_discharged":
        state.setdefault("discharges", {})["{}/{}".format(d["repo"], d["slice"])] = d.get("hits")
        state.setdefault("discharged_by", {})["{}/{}".format(d["repo"], d["slice"])] = d.get("by")
    elif name == "mode_set":
        if d.get("repo") in (None, state.get("repo")):  # another repo's waits for its slice
            state.update(mode=d["mode"], in_place_branch=d.get("in_place_branch"))
        state.setdefault("repo_modes", {})[d.get("repo")] = (d["mode"], d.get("in_place_branch"))
    elif name == "slice_opened":
        state["slice"] = d["slice"]
        state["hygiene_notes"] = {}  # the slice card shows its own slice's
        r = (state.get("slice_repo") or {}).get(str(d["slice"]))
        if r and r != state.get("repo"):  # P6-01: the slice's repo; its own ship record
            state["repo"] = r
            state["ship"].setdefault(r, "none")
            mode, branch = state.get("repo_modes", {}).get(r, ("worktree", None))
            state.update(shipped=None, to_verify=None, prepped_tree=None, message_hash=None,
                         message_first_line=None, commit_requested=False, evaluated=None, last_tree=None,
                         mode=mode, in_place_branch=branch)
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
        state["close_open"] = None
        if d["id"] in (state.get("stale_tasks") or []):  # built again: no longer stale
            state["stale_tasks"] = [t for t in state["stale_tasks"] if t != d["id"]]
        state.update(task={"id": d["id"], "slice": d["slice"]}, attempt=0, judge_rejects=0, needs=0,
                     evaluated=None, change_note="", change_by="janus", awaiting_note=False,
                     awaiting_go=False)
    elif name == "go":
        state["awaiting_go"] = False
    elif name == "task_dropped":  # back to design: the plan card decides what replaces it
        state.update(task=None, authorised=None)
    elif name == "task_finished":
        state.setdefault("tasks_done", []).append(d["id"])
        state["task"] = None
        # the next task's judge reads only that task's change, not the slice so far
        # per repo: a slice in another repo starts from its own base (live P6-07)
        tree = (state.get("evaluated") or {}).get("tree")
        if tree:
            state["task_base_tree"] = {"repo": state.get("repo"), "tree": tree}
    elif name == "slice_closed":
        state.setdefault("closed_slices", []).append(d["slice"])
        state["close_open"] = None
        state["unresolved"] = d.get("unresolved")
    elif name == "close_delta":
        state["closed_slices"] = [x for x in state.get("closed_slices") or [] if x != d["slice"]]
        state["task"] = None
        state["close_open"] = {"slice": d["slice"], "summary": d.get("summary") or ""}
        r = state.setdefault("close_rounds", {}).setdefault(str(d["slice"]), {"n": 0})
        r.update(n=r["n"] + 1, summary=d.get("summary") or "")
    elif name == "awaiting_go":
        state["awaiting_go"] = True
    elif name == "workflow_started":
        state["workflow"] = d.get("grant")
    elif name == "workflow_finished":
        state["workflow"] = None
    elif name == "size_set":
        state["size"] = d["size"]
        if d.get("resized"):  # a small fix became a feature: its built work is the start
            state.update(resized=d["resized"], task_base_tree={"repo": state.get("repo"),
                                                               "tree": d["resized"].get("tree")})
    elif name == "grant_given":
        # grant_kind outlives the grant: later slices run under the same kind (23.3)
        state.update(grant={k: d.get(k) for k in ("kind", "slice", "id")}, grant_kind=d.get("kind"),
                     grants=state.get("grants", 0) + 1, awaiting_go=False, workflow=None)
    elif name in ("grant_ended", "scope_changed"):
        if name == "grant_ended" and d.get("reason") not in ("slice_ready", "ship_prep", "stop",
                                                              "unrequested"):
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
        state["evaluated"] = {k: d.get(k) for k in ("tree", "files", "lines", "diff", "tests", "base_tree", "weak_tests", "hygiene")}
        if any((d.get("hygiene") or {}).get(k) for k in ("duplicates", "unused", "unread")):
            # kept per task for the slice card, which has no diff card before it
            state.setdefault("hygiene_notes", {})[d.get("task") or "t01"] = d["hygiene"]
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
            {k: d.get(k) for k in ("repo", "id", "tree", "exit", "timed_out", "phase", "ok", "unjudged")})
    if d.get("stale"):  # tasks built on a decision undone, or a requirement changed, since
        state["stale_tasks"] = sorted({*(state.get("stale_tasks") or []), *d["stale"]})
    if "stage" in d and name != "parked":
        state["stage"] = d["stage"]
        if d["stage"] == "diff_review":  # back to the diff card: its answer decides again
            state["commit_requested"] = False
    return state


RESULT_KEYS = ("card", "tasks", "repos", "new_topic", "rulings", "existing", "plan", "consumes",
               "slice_repo", "depends", "obligations",
               "remaining", "summary")


FOLD = Fold("machine/5", initial, apply)  # bump whenever apply changes (cached snapshots)
