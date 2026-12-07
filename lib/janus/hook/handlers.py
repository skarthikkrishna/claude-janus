"""Default hook handlers (spec 7.2). Phase 1 so far: binding, rehydration stub,
the state-home rule, detached-lease denial, agent bookkeeping."""
from janus import paths, session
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
    b = session.bind(ctx.environ, sid, text)
    return Decision(context="janus: " + b.message, status="janus: " + b.message)


def session_start(payload, ctx):
    lease = _lease(payload, ctx)
    if not lease:
        return Decision()
    return Decision(context=session.summary(ctx.environ, lease))


def pre_tool_use(payload, ctx):
    if session.touches_state_home(ctx.environ, payload):
        return Decision.deny("janus: the janus state directory is written only by janus "
                             "hooks; use a `janus` verb instead.")
    lease = _lease(payload, ctx)
    if lease and lease.get("state") == "detached":
        return Decision.deny("janus: this session's lease is detached; type /janus to re-bind. "
                             "Stop now.")
    return Decision()


def subagent_start(payload, ctx):
    if _lease(payload, ctx) and payload.get("agent_id"):
        session.agent_started(ctx.plugin_data, payload["session_id"], payload["agent_id"],
                              payload.get("agent_type"))
    return Decision()


def subagent_stop(payload, ctx):
    if _lease(payload, ctx) and payload.get("agent_id"):
        session.agent_stopped(ctx.plugin_data, payload["session_id"], payload["agent_id"])
    return Decision()


DEFAULT = {
    "UserPromptSubmit": user_prompt_submit,
    "SessionStart": session_start,
    "PreToolUse": pre_tool_use,
    "SubagentStart": subagent_start,
    "SubagentStop": subagent_stop,
}
