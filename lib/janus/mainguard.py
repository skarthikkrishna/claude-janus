"""The main thread in a bound session (spec 7.6).

Allowed: Bash that is exactly one janus verb; Agent with a janus role and a prompt
equal to the authorised token; AskUserQuestion (cards.show decides); Read under
the feature's state directory; the janus skill; the host app's own UI tools,
which change nothing in a repository (probe P0-06: desktop calls
mcp__ccd_turn__update_plan and mcp__ccd_turn__wrap_up on every turn); Workflow
named janus:slice with exactly the current grant's args. An inline script and
every platform resume are denied: a grant restarts with fresh args.
Past the hard context threshold no agent or workflow starts in this session.
Everything else is denied with one line naming the single legal next action.
Plan mode is refused: a hook's allow has no effect there. Three denials of the
same rule in one operator turn park the feature (`denials`).
"""
import json

from janus import hostos, intake, ledger, machine, meter, paths, requests, session, store, tokens
from janus.hook.decision import Decision

HOST_UI_TOOLS = frozenset({"mcp__ccd_turn__update_plan", "mcp__ccd_turn__wrap_up",
                           "ToolSearch", "StructuredOutput"})
JANUS_SKILLS = frozenset({"janus", "janus:janus"})
# read-only CLI verbs (7.3) and their argument counts: allowed outright so the loop
# the skill carries (`janus next`) never stops on a permission prompt, whose "don't
# ask again" would write a settings file into the repository (7.7). `doctor` takes
# no flag here: `--rebaseline` is the operator's, from their own terminal.
READ_ONLY = {"status": 0, "next": 1, "card": 1, "doctor": 0}
DENIALS_TO_PARK = 3


def _deny(rule, text):
    d = Decision.deny(text)
    d.log.append(rule)  # the rule id, counted for the three-denial park
    return d


# 7.7: the modes probe 0.1 showed hook denials hold in; plan mode is refused outright
CLEARED_MODES = ("default", "acceptEdits", "auto", "dontAsk", "bypassPermissions")


def _uncleared_mode(home, lease, payload):
    """7.7: a bound feature in a permission mode the probes did not cover parks
    `permission_mode` (once; `Re-check` after the operator switches). Returns the
    folded state after it."""
    mode = payload.get("permission_mode")
    L = machine.feature_ledger(home, lease["feature"], session=payload.get("session_id"))
    if not mode or mode == "plan" or mode in CLEARED_MODES:
        return L.view().state

    def guard(s):
        if s["feature"] is None or s["stage"] in machine.TERMINAL or s["park"]:
            return None
        return machine.park(s, "permission_mode", {"mode": mode, "text": (
            "permission mode %s was not covered by janus's probes; switch to one of %s"
            % (mode, ", ".join(CLEARED_MODES)))})
    L.transact(guard)
    return L.view().state


def check(payload, ctx, lease):
    """None to continue to the next rule (cards, request verbs), or a Decision."""
    tool, ti = payload.get("tool_name"), payload.get("tool_input") or {}
    home = session.home_of(lease, ctx.environ)
    st = None
    if lease.get("feature"):
        st = _uncleared_mode(home, lease, payload)
    if st:
        nxt = machine.next_action(st).text
    else:
        nxt = intake.next_for(ctx.environ, lease).text
    if payload.get("permission_mode") == "plan":
        return _deny("plan_mode", "janus: plan mode is not used in a janus session (a hook "
                     "cannot allow anything there). Leave plan mode; next: %s." % nxt)
    if tool in HOST_UI_TOOLS:
        return Decision()
    if tool == "Skill" and (ti.get("skill") or ti.get("name") or ti.get("command")) in JANUS_SKILLS:
        return Decision()
    if tool == "AskUserQuestion":
        return None  # cards.show: replaced if a card is pending, denied if not
    if tool == "Bash":
        w = requests.words(ti.get("command"))
        if w and READ_ONLY.get(w[0]) == len(w) - 1:
            return Decision.allow("janus: read-only verb")
        if w and w[0] in requests.VERBS:
            return None  # request verbs are done (or refused) by the hook
        if w is not None:
            return _deny("bash", "janus: in this session the shell runs `janus status`, "
                         "`janus next <feature>`, `janus card <feature>`, `janus doctor` "
                         "or a request verb, exactly. Next: %s." % nxt)
        return _deny("bash", "janus: in this session the shell runs only `janus` verbs. "
                     "Next: %s." % nxt)
    if tool in ("Agent", "Workflow") and st and st.get("rotation_required") in (
            True, payload.get("session_id")):
        return _deny("agent", "janus: this session's context is past the hard threshold; no new "
                     "spawns here. Open a new session and type /janus (it rehydrates from the "
                     "ledger).")
    if tool == "Agent":
        tok = st.get("authorised") if st else None
        want = tokens.agent_type(tokens.role_of(tok)) if tok else None
        model = machine.routed_model(st, tokens.role_of(tok), meter.month_of()) if tok else None
        if tok and ti.get("model") != model:  # 15: the role file's model, or the routed one
            return _deny("agent", "janus: spawn janus:%s with prompt %s%s." % (
                tokens.role_of(tok), tok, (" and model %s (economy routing this month)" % model)
                if model else " and no model (its role file sets it)"))
        if tok and ti.get("subagent_type") == want and (ti.get("prompt") or "").strip() == tok \
                and st["orders"][tok]["status"] == "authorised":
            L = machine.feature_ledger(home, lease["feature"],
                              session=payload.get("session_id"), actor="main")
            if not st["orders"][tok].get("spawned"):
                L.transact(lambda s: [ledger.event("spawn_seen", {"token": tok})])
            return Decision.allow("janus: authorised spawn of %s" % tok)
        return _deny("agent", "janus: only the authorised janus agent may be spawned, with "
                     "its token as the whole prompt. Next: %s." % nxt)
    if tool == "Workflow":
        if any(k in ti for k in ("script", "scriptPath", "resumeFromRunId")):
            return _deny("workflow", "janus: workflow resumes and scripts are not used; run "
                         "`janus next` for fresh args.")
        want = machine.grant_args(st) if st else None
        if want is None or not machine.workflow_due(st):
            return _deny("workflow", "janus: no grant is waiting for its workflow. Next: %s." % nxt)
        got = ti.get("args")
        if isinstance(got, str):
            try:
                got = json.loads(got)
            except ValueError:
                got = None
        extra = set(ti) - {"name", "args", "description"}
        if ti.get("name") not in ("janus:slice", "slice") or got != want or extra:
            return _deny("workflow", "janus: call the Workflow tool with name janus:slice and exactly the args "
                         "`janus next %s` prints." % lease["feature"])
        L = machine.feature_ledger(home, lease["feature"],
                          session=payload.get("session_id"), actor="main")
        L.transact(lambda s: [ledger.event("workflow_started", {"grant": want["grant"],
                                                                "tool_use_id": payload.get("tool_use_id")})])
        return Decision.allow("janus: grant %s runs as janus:slice" % want["grant"])
    if tool == "Read" and st:
        p = ti.get("file_path") or ""
        if p and paths.is_within(p, home.feature(lease["feature"]).dir):
            return Decision.allow()
    return _deny("tool:" + str(tool), "janus: this session does not use %s (janus sessions "
                 "do not read or change code here; open another session for that). Next: %s."
                 % (tool, nxt))


def count_denial(environ, lease, payload, rule):
    """Three denials of the same rule since the operator's last prompt park the
    feature. Counted in local/denials/<session>.json under a lock."""
    if not lease.get("feature"):
        return False
    home = session.home_of(lease, environ)
    sid = paths.check_session(payload["session_id"])
    path = home.local("denials") / (sid + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with hostos.lock(path.with_suffix(".lock"), timeout=5):
        try:
            doc = json.loads(path.read_text())
        except (OSError, ValueError):
            doc = {}
        turn = payload.get("prompt_id") or ""
        if doc.get("turn") != turn:
            doc = {"turn": turn, "counts": {}}
        doc["counts"][rule] = doc["counts"].get(rule, 0) + 1
        n = doc["counts"][rule]
        store.write_text(path, json.dumps(doc), durable=False)
    if n < DENIALS_TO_PARK:
        return False
    L = machine.feature_ledger(home, lease["feature"], session=sid)
    L.transact(lambda s: machine.park(s, "denials", {"text": "three denials of %s in one turn" % rule})
               if s["feature"] and s["park"] is None and s["stage"] not in machine.TERMINAL else None)
    return True
