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
    text = session.parse_janus(payload.get("prompt"))
    if text is None or payload.get("agent_id"):
        return Decision()
    sid = paths.check_session(payload.get("session_id"))
    b = session.bind(ctx.environ, sid, text, cwd=payload.get("cwd"))
    from janus import machine, render
    line = "janus: " + b.message
    if b.state:
        line = render.status_line(b.state, machine.next_action(b.state).text)
    where = render.surface(ctx.environ, payload.get("transcript_path"))
    return Decision(context="janus: " + b.message, status=render.status_message(where, line))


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
    from janus import orders
    d = orders.stop(payload, ctx, lease)
    if d.kind != "block":
        session.agent_stopped(ctx.plugin_data, payload["session_id"], payload["agent_id"])
    return d


DEFAULT = {
    "UserPromptSubmit": user_prompt_submit,
    "SessionStart": session_start,
    "PreToolUse": pre_tool_use,
    "SubagentStart": subagent_start,
    "SubagentStop": subagent_stop,
}
