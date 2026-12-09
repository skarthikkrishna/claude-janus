"""Parks as data (spec 6.3): every reason a feature can park for, the options its card
offers, and what each option does. The state machine reads these tables; adding a
park reason is one row here plus whatever raises it.
"""
# labels more than one card offers, and the code compares answers with
APPROVE, APPROVE_COMMIT = "Approve", "Approve and commit"
REQUEST_CHANGES, PARK, ABANDON = "Request changes", "Park", "Abandon"
ADOPT_EDIT, EXCLUDE_EDIT = "Adopt my edit", "Exclude it"
RETRY_NOTE, ACCEPT_AS_IS = "Retry with a note", "Accept as is"
ACK_WIDER, REWORK = "Acknowledge with a migration note", "Rework"
RERUN, RESTORE = "Re-run checks on it", "Restore the evaluated tree"
RAISE_CAP, RESIZE = "Raise the cap for this change", "Re-size to a feature"
ADD_POINTERS, SPLIT_TASK, REPLAN = "Add pointers", "Split the task", "Replan"
MINE = "They are mine: leave them out"
MOVE = "Move the work to a worktree"  # default_branch in place (17.1): leave the checkout
ECONOMY = "Switch strong roles to economy"  # budget_80 (15): planner and reviewer on haiku
CLEAN_LABELS = ("Remove the work trees", "Not now")  # the clean card, after done


def _park(*labels, build=False, stop=False, commit=False, ship=False, planner=None,
          in_place=None):
    return {"labels": labels, "build": build, "stop": stop, "commit": commit, "ship": ship,
            "extra": {"feature": planner, "in_place": in_place}}


# Every park reason (6.3), one row each: its options, then who is concerned.
# - labels: the card's options. `Abandon` is always added last; a reason with no
#   options of its own gets `Resume`. "{age}" is filled from the park's detail.
# - build: the options act on a builder's work, so the same reason parked in another
#   stage gets the plain `Resume`.
# - stop: the stop pipeline may end an order on it. commit: `janus commit` may park it.
# - ship: a commit seen on the branch resolves it.
# - planner: one more option on the feature path, where a planner exists: the task
#   goes back to design with the reason, and returns behind a plan card.
# - in_place: one more option when the work is in the operator's own checkout.
PARKS = {
    "operator_stop": _park(),
    "denials": _park(),
    "fetch_stale": _park("Try again", "Use the base fetched {age} ago"),
    "env_blocked": _park("Re-run setup", "Edit the recipe"),
    "resize": _park(RAISE_CAP, RESIZE, commit=True),
    "commit_failed": _park("Try again", "I'll commit", ship=True),
    "changed_since_evaluation": _park(RERUN, RESTORE, commit=True, ship=True, in_place=MINE),
    "judge_reject": _park(RETRY_NOTE, ACCEPT_AS_IS, planner=REPLAN),
    # 14: the built change breaks more exported surface than the plan card showed
    "obligation_armed": _park(ACK_WIDER, REWORK, stop=True),
    "check_failed": _park(RETRY_NOTE, "I fixed it", build=True, stop=True, commit=True),
    "check_hung": _park("Re-run", "Raise the time box", build=True, stop=True),
    "test_defect": _park("Unlock the named tests for this task", RETRY_NOTE, build=True),
    "needs_decision": _park(RETRY_NOTE, build=True, planner=REPLAN),
    "needs_context": _park(RETRY_NOTE, build=True, planner=ADD_POINTERS),
    "turn_cap": _park("Retry", build=True, planner=SPLIT_TASK),
    "wrong_output": _park("Retry", build=True),
    "irreversible": _park("Acknowledge", "Roll back the task", build=True, stop=True),
    "fresh_unverified": _park("Re-check"),
    "repo_missing": _park("Re-check"),
    "worktree_missing": _park("Re-create at the last snapshot", build=True, stop=True),
    "default_branch": _park("Re-check", stop=True, in_place=MOVE),
    "head_moved": _park("Adopt the new HEAD", "Roll back to the base", build=True, stop=True),
    "outside_ownership": _park(RETRY_NOTE, "Accept the paths into this task", build=True, stop=True,
                               planner=REPLAN),
    "test_edited": _park(RETRY_NOTE, "Accept the paths into this task", build=True, stop=True),
    "foreign_change": _park("Re-check", "Adopt it", build=True, stop=True),
    "artifact_edited": _park("Re-open the gate with my edit", "Restore the approved version"),
    "in_place_moved": _park("Adopt the new HEAD", "Re-check", build=True, stop=True),
    "in_place_foreign": _park(MINE, "Roll back those paths", build=True),
    "budget_80": _park("Continue", ECONOMY),
    "budget_100": _park("Re-check"),
    "conductor_drift": _park("Re-check"),
    "permission_mode": _park("Re-check"),  # 7.7: a mode the probes did not cover
    "answer_timeout": _park("Re-check"),
}
# What a park option does when it is not a plain resume of the wrapped stage:
# redirect: leaves for another stage. recover: `janus recover` changes the work tree
# or its inputs, then the order goes ahead or a new attempt starts. reevaluate:
# `janus recover` re-runs the stop pipeline's checks on the work as it is.
PARK_OPTIONS = {
    ABANDON: "redirect", "Edit the recipe": "redirect", RAISE_CAP: "redirect",
    ACCEPT_AS_IS: "redirect", "Raise the time box": "redirect",
    ADD_POINTERS: "redirect", SPLIT_TASK: "redirect", REPLAN: "redirect", RESIZE: "redirect",
    "Roll back the task": "recover", "Roll back to the base": "recover",
    "Re-create at the last snapshot": "recover",
    "Unlock the named tests for this task": "recover",
    "Restore the approved version": "recover", MINE: "recover",
    "Roll back those paths": "recover", MOVE: "recover",
    "I fixed it": "reevaluate", "Re-run": "reevaluate",
    "Accept the paths into this task": "reevaluate", "Adopt it": "reevaluate",
    "Acknowledge": "reevaluate", "Adopt the new HEAD": "reevaluate", "Re-check": "reevaluate",
    ACK_WIDER: "reevaluate",
}
RECOVER_ACTS, REEVALUATE = (tuple(o for o, k in PARK_OPTIONS.items() if k == kind)
                             for kind in ("recover", "reevaluate"))
NO_OPTIONS = _park()
SHIP_PARKS = tuple(r for r, p in PARKS.items() if p["ship"])
