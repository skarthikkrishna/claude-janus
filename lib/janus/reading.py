"""Questions about a folded feature state (spec 6, 16.2, 23.6), with no side to them:
what kind of feature it is, which orders are live, what is left of the slice, whether
the slice waits to be closed, and what a grant's workflow would run. The state
machine's guards and its next action ask them; so do the hooks. Pure apart from reading
the preset table once.
"""
import json
import os

from janus import tokens

def is_feature(state):
    return state.get("size") not in (None, "S")  # S, or "feature" (23.3: one feature size)


def live_orders(state):
    return [t for t, o in state["orders"].items() if o["status"] == "released"]


def slice_tasks(state):
    return [t for t in (state.get("plan") or {}).get(str(state.get("slice")), [])
            if t not in set(state.get("tasks_done") or [])]


def last_slice(state):
    return not state.get("slices") or state.get("slice") >= max(state["slices"])


def repo_last(state):
    """This slice is its repo's last (6.2: ship prep follows it for that repo)."""
    repo, n = state.get("repo"), state.get("slice") or 0
    sr = state.get("slice_repo") or {}
    return not any(int(k) > n and v == repo for k, v in sr.items()) if sr else last_slice(state)


def task_count(state):
    """Every task of the design, built or not."""
    return len(state.get("tasks_done") or []) + sum(len(v) for v in (state.get("plan") or {}).values())


_PRESETS = None


def presets():
    """data/presets.json, read once: {name: row}, the default first."""
    global _PRESETS
    if _PRESETS is None:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                               "presets.json")) as f:
            _PRESETS = json.load(f)["presets"]
    return _PRESETS


def preset(state):
    """The feature's preset row."""
    rows = presets()
    return rows.get(state.get("preset") or "", next(iter(rows.values())))


def closing_due(state):
    """A feature slice whose tasks are all accepted and which `janus close` has not
    closed yet (23.6). Nothing is authorised: closing is the main session's request verb."""
    return bool(is_feature(state) and state["stage"] == "build" and state["park"] is None
                and not state.get("task") and not slice_tasks(state)
                and state["slice"] not in (state.get("closed_slices") or [])
                and not state["authorised"] and not live_orders(state))


def workflow_due(state):
    """A slice or one-shot grant in build whose next order waits to be released, with
    no workflow already running for it (16.2)."""
    g = state.get("grant") or {}
    tok = state.get("authorised")
    return bool(g.get("kind") in ("slice", "ship_prep") and state["stage"] == "build"
                and state["park"] is None and tok and not live_orders(state)
                and state["orders"][tok]["status"] == "authorised"
                and state.get("workflow") != g.get("id") and tokens.role_of(tok) in ("builder", "judge"))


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
    for tid in slice_tasks(state):
        cur = (state.get("task") or {}).get("id") == tid
        n = state["attempt"] if cur else 0
        t = f"{scope}.{tid}"
        built = cur and state.get("evaluated") is not None and \
            (state["orders"].get(f"{t}.b{n + 1}") or {}).get("status") == "completed"
        judged = (state["orders"].get(f"{t}.j{n + 1}") or {}).get("status") == "completed"
        steps.append("%s%s.%d%s" % ("=" if built else "", tid, n + 1, "-" if judged else ""))
    return {"grant": g.get("id"), "scope": scope, "judge": judge, "steps": steps}


STRONG_ROLES, ECONOMY_MODEL = ("planner", "reviewer"), "haiku"  # 15: the two tiers


def routed_model(state, role, month):
    """15: the model a spawn of `role` must name, or None for its role file's own.
    `Switch strong roles to economy` routes the strong roles to the economy model for
    the month it was chosen in (`month` is this month, from the caller's clock)."""
    if role in STRONG_ROLES and state.get("economy") and state["economy"] == month:
        return ECONOMY_MODEL
    return None
