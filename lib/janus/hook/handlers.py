"""Default hook handlers (spec 7.2). Phase 1 so far: binding, rehydration stub,
the state-home rule, detached-lease denial, agent bookkeeping."""
from janus import fences, paths, requests, session
from janus.hook.decision import Decision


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
    sid = paths.check_session(payload.get("session_id"))
    b = session.bind(ctx.environ, sid, text, cwd=payload.get("cwd"))
    from janus import intake, render
    nxt = intake.next_for(ctx.environ, b.lease).text if b.lease.get("state") == "active" \
        else "stop; this session is read-only"
    line = "janus: %s · next: %s" % (b.message, nxt)
    if b.state and b.lease.get("state") == "active":
        st = _feature_state(ctx, b.lease)
        line = render.status_line(st, nxt)
    where = render.surface(ctx.environ, payload.get("transcript_path"))
    return Decision(context="janus: %s. janus next: %s" % (b.message, nxt),
                    status=render.status_message(where, line))


def _feature_state(ctx, lease):
    from janus import ledger, machine
    return ledger.Ledger(session.home_of(lease, ctx.environ).feature(lease["feature"]),
                         fold=machine.FOLD).view().state


def _bound_prompt(payload, ctx):
    """A prompt that is not /janus in a bound session: re-issue a card left without an
    answer (6.3) and name the next action. Platform-wrapped prompts (a finishing
    background agent, 7.4) re-ask nothing."""
    lease = _lease(payload, ctx)
    if not lease or lease.get("state") != "active":
        return Decision()
    from janus import cards, intake, render
    sid = payload.get("session_id")
    prompt = (payload.get("prompt") or "").strip()
    said = None
    if not prompt.startswith("<"):  # platform-wrapped prompts stage and re-ask nothing
        from janus import ship
        seen = ship.detect(ctx.environ, lease, sid)  # 17.4: a commit on the feature branch
        said = intake.handle_set(ctx.environ, lease, sid, prompt) or \
            intake.handle_note(ctx.environ, lease, sid, prompt)
        if said is None and seen is None:
            cards.reissue_on_prompt(ctx.environ, lease, sid)
        said = "; ".join(x for x in (seen, said) if x) or None
    lease = _lease(payload, ctx) or lease
    nxt = intake.next_for(ctx.environ, lease)
    context = ("janus: %s. " % said if said else "") + "janus next: %s" % nxt.text
    if not said:
        return Decision(context=context)
    where = render.surface(ctx.environ, payload.get("transcript_path"))
    return Decision(context=context, status=render.status_message(where, "janus: " + said))


def post_tool_use(payload, ctx):
    if payload.get("agent_id") or payload.get("tool_name") != "AskUserQuestion":
        return Decision()
    lease = _lease(payload, ctx)
    if not lease:
        return Decision()
    from janus import cards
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
        from janus import mainguard
        d = mainguard.check(payload, ctx, lease)
        if d is not None:
            if d.kind == "deny" and d.log:
                mainguard.count_denial(ctx.environ, lease, payload, d.log[0])
            return d
    if lease and not payload.get("agent_id") and payload.get("tool_name") == "AskUserQuestion":
        from janus import cards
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
        return Decision.deny("janus: `janus %s` needs a bound session; type /janus first." % verb)
    fn = requests.handler_for(verb)
    if fn is None:
        return Decision.deny("janus: `janus %s` is not available in this version." % verb)
    decision, text = fn(payload, ctx, args)
    if decision.kind == "deny":
        return decision
    requests.write_out(ctx.environ, verb, args, text)
    return Decision.allow("janus request %s" % verb)


def subagent_start(payload, ctx):
    if _lease(payload, ctx) and payload.get("agent_id"):
        session.agent_started(ctx.plugin_data, payload["session_id"], payload["agent_id"],
                              payload.get("agent_type"))
    return Decision()


def subagent_stop(payload, ctx):
    lease = _lease(payload, ctx)
    if not (lease and payload.get("agent_id")):
        return Decision()
    from janus import stop
    d = stop.subagent_stop(payload, ctx, lease)
    if d.kind != "block":
        session.agent_stopped(ctx.plugin_data, payload["session_id"], payload["agent_id"])
    return d


def stop(payload, ctx):
    """Main-thread Stop in a bound session: meter the main transcript (spec 15)."""
    lease = _lease(payload, ctx)
    if not lease or payload.get("agent_id") or not lease.get("feature"):
        return Decision()
    from janus import meter
    home = session.home_of(lease, ctx.environ)
    import os
    if not payload.get("transcript_path") or not os.path.exists(payload["transcript_path"]):
        return Decision()  # nothing to read yet (a first prompt); nothing is charged
    try:  # for the doctor's transcript-schema check (machine-local)
        from janus import store as _store
        _store.write_text(ctx.plugin_data.path / "transcripts" / (payload["session_id"] + ".txt"),
                          payload["transcript_path"], durable=False)
    except Exception:
        pass
    try:
        meter.ingest(home, payload.get("transcript_path"), role="main", feature=lease["feature"],
                     session=payload.get("session_id"))
    except Exception:
        pass  # metering never blocks the operator's session; doctor reports a broken meter
    return Decision()


DEFAULT = {
    "Stop": stop,
    "UserPromptSubmit": user_prompt_submit,
    "SessionStart": session_start,
    "PreToolUse": pre_tool_use,
    "PostToolUse": post_tool_use,
    "SubagentStart": subagent_start,
    "SubagentStop": subagent_stop,
}
