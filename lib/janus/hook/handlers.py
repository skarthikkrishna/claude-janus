"""Default hook handlers (spec 7.2), one per event.

UserPromptSubmit binds on /janus and, in a bound session, routes typed verbs,
`set` lines and change notes, detects commits and releases, and names the next
action. PreToolUse applies the main-session allowlist, the agent fences, the
state-home rule, card display and request verbs. PostToolUse captures card
answers. SubagentStop runs the stop pipeline. Stop meters the main session and
keeps it moving while the next action is its own. SessionStart rehydrates a
resumed session from the ledger."""
import os
import sys
import traceback
from janus import cards, closing, conductor, fences, fetch, inplace, intake, ledger, machine, \
    mainguard, meter, paths, render, requests, session, ship, stop, store, verbs
from janus.hook import log_error
from janus.hook.decision import Decision

ledger.observe(fetch.on_appended)  # 13.5: plan and intake cards, authorised orders
ledger.observe(closing.on_appended)  # 23.1: a shipped repo's delta lands in its map


def _logged(ctx):
    """A failure in a best-effort step (metering, drift, rotation advice) must not stop
    the operator's session, and must not vanish either: it goes to errors.log, which
    `janus doctor` points at. Returns None."""
    if not isinstance(sys.exc_info()[1], machine.Refused):
        log_error(ctx.environ, ctx.event, traceback.format_exc())


def _lease(payload, ctx):
    try:
        return session.read_lease(ctx.plugin_data, paths.check_session(payload.get("session_id")))
    except paths.PathRefused:
        return None


def user_prompt_submit(payload, ctx):
    if payload.get("agent_id"):
        return Decision()
    text = session.parse_janus(payload.get("prompt"))
    if text is None:
        return _bound_prompt(payload, ctx)
    if text.strip() == "leave":  # 7.6: a confirm card, refused while an order is live
        lease = _lease(payload, ctx)
        if lease and lease.get("state") == "active":
            msg = verbs.leave_request(ctx.environ, lease, payload.get("session_id"))
        else:
            msg = "this session holds no active janus lease; nothing to leave"
        d = Decision.block("janus: " + msg)
        d.suppress = True
        return d
    sid = paths.check_session(payload.get("session_id"))
    b = session.bind(ctx.environ, sid, text, cwd=payload.get("cwd"))
    nxt = intake.next_for(ctx.environ, b.lease).text if b.lease.get("state") == "active" \
        else "stop; this session is read-only"
    line = f"janus: {b.message} · next: {nxt}"
    if b.lease.get("state") == "active" and b.lease.get("workspace"):
        try:  # 15: the conductor's profile is created at bind (it is never spawned)
            home = session.home_of(b.lease, ctx.environ)
            if home.workspace_json.exists():
                conductor.profile(home)
        except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
            _logged(ctx)
    context = f"janus: {b.message}. janus next: {nxt}"
    if b.state and b.lease.get("state") == "active":
        st = _feature_state(ctx, b.lease)
        line = render.status_line(st, nxt)
        editing = _in_place_editing(ctx, b.lease)
        if editing:
            line = f"{editing}  |  {line}"
        context = f"janus: {b.message}.\n{session.rehydrate(st)}"  # 4.12: from the ledger
    where = render.surface(ctx.environ, payload.get("transcript_path"))
    return Decision(context=context, status=render.status_message(where, line))


def _feature_state(ctx, lease):
    return machine.feature_ledger(session.home_of(lease, ctx.environ), lease["feature"]).view().state


def _bound_prompt(payload, ctx):
    """A prompt that is not /janus in a bound session: re-issue a card left without an
    answer (6.3) and name the next action. Platform-wrapped prompts (a finishing
    background agent, 7.4) re-ask nothing."""
    lease = _lease(payload, ctx)
    if not lease or lease.get("state") != "active":
        return Decision()
    sid = payload.get("session_id")
    prompt = (payload.get("prompt") or "").strip()
    said = None
    if prompt.startswith("<task-notification>") and lease.get("feature"):
        _workflow_may_have_ended(ctx, lease, sid)
    # 7.5: a whole-message verb takes precedence over staging a note (type a longer
    # sentence to say "stop" as a note)
    verb = verbs.parse(prompt)
    if verb is not None:
        if verb[0] != "stop":
            cards.reissue_on_prompt(ctx.environ, lease, sid)  # 6.3: a prompt re-asks
        routed = verbs.handle(ctx.environ, lease, payload)
        if routed is not None:
            return routed
    if not prompt.startswith("<"):  # platform-wrapped prompts stage and re-ask nothing
        seen = ship.detect(ctx.environ, lease, sid) or \
            ship.release_check(ctx.environ, lease, sid)  # 17.4; 6.2 provider released
        said = intake.handle_set(ctx.environ, lease, sid, prompt) or \
            intake.handle_note(ctx.environ, lease, sid, prompt)
        if said is None and seen is None:
            cards.reissue_on_prompt(ctx.environ, lease, sid)
        said = "; ".join(x for x in (seen, said) if x) or None
    lease = _lease(payload, ctx) or lease
    advice = _rotation(ctx, lease, payload) if not prompt.startswith("<") else None
    if advice:
        said = "; ".join(x for x in (said, advice) if x)
    editing = _in_place_editing(ctx, lease)
    if editing:
        said = "; ".join(x for x in (said, editing) if x)
    nxt = intake.next_for(ctx.environ, lease)
    context = (f"janus: {said}. " if said else "") + f"janus next: {nxt.text}"
    if not said:
        return Decision(context=context)
    where = render.surface(ctx.environ, payload.get("transcript_path"))
    return Decision(context=context, status=render.status_message(where, "janus: " + said))


def _in_place_editing(ctx, lease):
    if not lease.get("feature"):
        return None
    try:
        home = session.home_of(lease, ctx.environ)
        return inplace.editing_note(home, machine.feature_ledger(home, lease["feature"]).view().state)
    except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
        return _logged(ctx)


def _workflow_may_have_ended(ctx, lease, sid):
    """16.2: a finished (or dead) workflow wakes the main session with a task
    notification. Whatever it says, janus forgets the run; if work remains, `janus
    next` offers the workflow again with args rebuilt from the ledger (restart, not
    resume). A notification for something else costs one re-offer at most."""
    L = machine.feature_ledger(session.home_of(lease, ctx.environ), lease["feature"], session=sid)
    try:
        L.transact(lambda s: [ledger.event("workflow_finished", {"grant": s.get("workflow")})]
                   if s.get("workflow") and not machine.live_orders(s) else None)
    except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
        _logged(ctx)


def _rotation(ctx, lease, payload):
    """15: the cold-gap rotation advice (status only) and the hard threshold."""
    if not lease.get("feature"):
        return None
    home = session.home_of(lease, ctx.environ)
    mark = _compacted_mark(ctx, payload)
    try:
        kind, text = conductor.rotation(home, payload.get("transcript_path"),
                                        compacted=mark.exists())
    except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
        return _logged(ctx)
    if mark.exists():  # said once
        mark.unlink()
    if kind == "hard":
        sid = payload.get("session_id")
        L = machine.feature_ledger(home, lease["feature"], session=sid)
        try:
            L.transact(lambda s: ledger.event("rotation_required", {"text": text, "session": sid})
                       if s.get("rotation_required") != sid else None)
            # 15, 16.1: the lease moves to the next session that types /janus, with no card
            session.write_lease(ctx.plugin_data, sid, **dict(lease, transferable=True))
        except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
            _logged(ctx)
    return text or None


def post_tool_use(payload, ctx):
    if payload.get("agent_id") or payload.get("tool_name") != "AskUserQuestion":
        return Decision()
    lease = _lease(payload, ctx)
    if not lease:
        return Decision()
    return cards.capture(payload, ctx, lease)


def session_start(payload, ctx):
    lease = _lease(payload, ctx)
    if not lease:
        return Decision()
    return Decision(context=session.summary(ctx.environ, lease))


def pre_tool_use(payload, ctx):
    lease = _lease(payload, ctx)
    if lease and lease.get("state") == "detached":
        return Decision.deny("janus: this session's lease is detached; type /janus to re-bind. "
                             "Stop now.")
    if lease and not payload.get("agent_id") and lease.get("state") == "active":
        d = mainguard.check(payload, ctx, lease)
        if d is not None:
            if d.kind == "deny" and d.log:
                mainguard.count_denial(ctx.environ, lease, payload, d.log[0])
            return d
    if lease and not payload.get("agent_id") and payload.get("tool_name") == "AskUserQuestion":
        return cards.show(payload, ctx, lease)
    if lease and payload.get("agent_id"):
        # an agent in a bound session: the fences decide; their worktree and draft
        # directory sit under the janus root, so the state-home rule comes after
        d = fences.check(payload, ctx, lease)
        if d is not None:
            return d
    if session.touches_state_home(ctx.environ, payload) and not (
            lease and payload.get("agent_id")):
        return Decision.deny("janus: the janus state directory is written only by janus "
                             "hooks; use a `janus` verb instead.")
    if payload.get("tool_name") == "Bash":
        req = requests.parse((payload.get("tool_input") or {}).get("command"))
        if req:
            return request_verb(payload, ctx, lease, *req)
    return Decision()


def request_verb(payload, ctx, lease, verb, args):
    """D5: the hook does the work and leaves output for the CLI; a refusal is a deny,
    so the CLI is never reached."""
    if not lease:
        return Decision.deny(f"janus: `janus {verb}` needs a bound session; type /janus first.")
    fn = requests.handler_for(verb)
    if fn is None:
        return Decision.deny(f"janus: `janus {verb}` is not available in this version.")
    decision, text = requests.run(fn, payload, ctx, args)
    if decision.kind == "deny":
        return decision
    requests.write_out(ctx.environ, verb, args, text)
    return Decision.allow(f"janus request {verb}")


def subagent_start(payload, ctx):
    if _lease(payload, ctx) and payload.get("agent_id"):
        session.agent_started(ctx.plugin_data, payload["session_id"], payload["agent_id"],
                              payload.get("agent_type"))
    return Decision()


def subagent_stop(payload, ctx):
    lease = _lease(payload, ctx)
    if not (lease and payload.get("agent_id")):
        return Decision()
    d = stop.subagent_stop(payload, ctx, lease)
    if d.kind != "block":
        session.agent_stopped(ctx.plugin_data, payload["session_id"], payload["agent_id"])
    return d


def main_stop(payload, ctx):
    """Main-thread Stop in a bound session: meter the main transcript (spec 15)."""
    lease = _lease(payload, ctx)
    if not lease or payload.get("agent_id") or not lease.get("feature"):
        return Decision()
    home = session.home_of(lease, ctx.environ)
    if not payload.get("transcript_path") or not os.path.exists(payload["transcript_path"]):
        return _continue(ctx, home, lease, payload) or Decision()  # nothing to meter yet
    try:  # for the doctor's transcript-schema check (machine-local)
        store.write_text(ctx.plugin_data.transcript_note(payload["session_id"]),
                          payload["transcript_path"], durable=False)
    except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
        _logged(ctx)
    status = _drift_once(ctx, home, lease, payload)
    try:
        meter.ingest(home, payload.get("transcript_path"), role="main", feature=lease["feature"],
                     session=payload.get("session_id"))
    except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
        _logged(ctx)
    cont = _continue(ctx, home, lease, payload)
    if cont:
        return cont
    if status:
        where = render.surface(ctx.environ, payload.get("transcript_path"))
        return Decision(status=render.status_message(where, status))
    return Decision()


MAX_CONTINUES = 5  # 7.2: per operator prompt


def _continue(ctx, home, lease, payload):
    """7.2, 4.4: keep the main session moving while `next` is its own job (not "wait
    for the operator", not "wait for an agent"), at most five times per prompt."""
    try:
        act = intake.next_for(ctx.environ, lease)
    except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
        return _logged(ctx)
    if act.who != "main" or lease.get("state") != "active":
        return None
    try:  # past the hard threshold spawns are denied: continuing would only collect denials
        st = machine.feature_ledger(home, lease["feature"]).view().state
        if st.get("rotation_required") in (True, payload.get("session_id")):
            return None
    except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
        return _logged(ctx)
    path = ctx.plugin_data.continue_file(payload["session_id"])
    if store.count_in_turn(path, payload.get("prompt_id"), "continue", cap=MAX_CONTINUES) is None:
        return None
    return Decision.block(f"janus: next: {act.text}")


def _drift_once(ctx, home, lease, payload):
    """15: at the first Stop after binding, compare model and effort with `conductor`;
    one line, recorded for the next card's digest; with enforce, park."""
    mark = ctx.plugin_data.drift_mark(payload["session_id"])
    if mark.exists():
        return None
    try:
        text = conductor.drift(home, payload.get("transcript_path"),
                               (payload.get("effort") or {}).get("level"))
    except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
        return _logged(ctx)
    if conductor.last_row(payload.get("transcript_path")) is None:
        return None  # no assistant row yet: the first Stop with one decides
    store.write_text(mark, text or "ok", durable=False)
    L = machine.feature_ledger(home, lease["feature"],
                      session=payload.get("session_id"))
    if not text:  # this session matches: an older session's drift no longer holds
        try:
            L.transact(lambda s: ledger.event("value_set", {"field": "conductor_drift",
                                                            "value": None})
                       if s.get("conductor_drift") else None)
        except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
            _logged(ctx)
        return None

    def guard(s):
        evs = [ledger.event("value_set", {"field": "conductor_drift", "value": text})]
        if conductor.settings(home)["enforce"] and s["park"] is None and \
                s["stage"] not in machine.TERMINAL and s["feature"] is not None:
            evs += machine.park(s, "conductor_drift", {"text": text})
        return evs
    try:
        L.transact(guard)
    except Exception:  # noqa: BLE001 - fail-safe: a best-effort step, logged
        _logged(ctx)
    return f"janus: this session differs from the conductor: {text}"


def _compacted_mark(ctx, payload):
    return ctx.plugin_data.compacted_mark(payload["session_id"])


def pre_compact(payload, ctx):
    """7.2: record the compaction; the next prompt's rotation advice says so."""
    if _lease(payload, ctx) and not payload.get("agent_id"):
        store.write_text(_compacted_mark(ctx, payload), "compacted\n", durable=False)
    return Decision()


DEFAULT = {
    "Stop": main_stop,
    "UserPromptSubmit": user_prompt_submit,
    "SessionStart": session_start,
    "PreToolUse": pre_tool_use,
    "PostToolUse": post_tool_use,
    "SubagentStart": subagent_start,
    "SubagentStop": subagent_stop,
    "PreCompact": pre_compact,
}
