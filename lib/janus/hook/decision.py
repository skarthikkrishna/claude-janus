"""Hook decisions and how each event's decision is written (spec 7.1-7.3, 7.7, 19).

Denials and blocks use exit 2 with the reason on stderr: probe 0.1 showed that
holds in every permission mode, and 0.7 that it continues an agent in context.
`AskUserQuestion` replacement returns updatedInput WITHOUT a permission decision
(probe 0.2: with "allow" the dialog is skipped and no answer comes back).
"""
import json
from dataclasses import dataclass, field

PASS, ALLOW, DENY, BLOCK, REWRITE = "pass", "allow", "deny", "block", "rewrite"

TOOL_EVENTS = {"PreToolUse"}
STOP_EVENTS = {"Stop", "SubagentStop"}
CONTEXT_EVENTS = {"SessionStart", "UserPromptSubmit"}


@dataclass
class Decision:
    kind: str = PASS
    reason: str = ""
    context: str = ""            # additionalContext (SessionStart, UserPromptSubmit)
    status: str = ""             # systemMessage: shown to the terminal operator only (0.4)
    updated_input: dict = None   # PreToolUse REWRITE
    suppress: bool = False       # UserPromptSubmit: show `reason` instead of a model turn
    log: list = field(default_factory=list)

    @classmethod
    def allow(cls, reason=""):
        return cls(ALLOW, reason)

    @classmethod
    def deny(cls, reason):
        return cls(DENY, reason)

    @classmethod
    def block(cls, reason):
        return cls(BLOCK, reason)

    @classmethod
    def rewrite(cls, updated_input):
        return cls(REWRITE, updated_input=updated_input)


class BadDecision(ValueError):
    pass


def render(event, d):
    """(exit code, stdout, stderr) for the platform."""
    if d.kind not in (PASS, ALLOW, DENY, BLOCK, REWRITE):
        raise BadDecision("unknown decision kind %r" % d.kind)
    if d.kind in (DENY, BLOCK):
        if event in TOOL_EVENTS and d.kind == BLOCK or event in STOP_EVENTS and d.kind == DENY:
            raise BadDecision("%s cannot %s" % (event, d.kind))
        if not d.reason:
            raise BadDecision("a %s needs a reason" % d.kind)
        if event == "UserPromptSubmit":
            out = {"decision": "block", "reason": d.reason}
            if d.suppress:
                out["suppressOriginalPrompt"] = True
            return 0, _dump(out), ""
        if event not in TOOL_EVENTS | STOP_EVENTS:
            raise BadDecision("%s cannot %s" % (event, d.kind))
        return 2, "", d.reason.rstrip("\n") + "\n"

    out, specific = {}, {}
    if d.kind == ALLOW:
        if event not in TOOL_EVENTS:
            raise BadDecision("%s cannot allow" % event)
        specific["permissionDecision"] = "allow"
        if d.reason:
            specific["permissionDecisionReason"] = d.reason
    elif d.kind == REWRITE:
        if event not in TOOL_EVENTS or not isinstance(d.updated_input, dict):
            raise BadDecision("rewrite needs PreToolUse and an updated_input object")
        specific["updatedInput"] = d.updated_input
    if d.context:
        if event not in CONTEXT_EVENTS:
            raise BadDecision("%s takes no additionalContext" % event)
        specific["additionalContext"] = d.context
    if specific:
        out["hookSpecificOutput"] = dict(hookEventName=event, **specific)
    if d.status:
        out["systemMessage"] = d.status
    return 0, (_dump(out) if out else ""), ""


def failure(event, message):
    """What a handler that raised (or could not run) yields: fail closed (7.3)."""
    text = "janus: %s. Run `janus doctor`." % message
    if event in TOOL_EVENTS:
        return Decision.deny(text)
    if event in STOP_EVENTS or event == "UserPromptSubmit":
        return Decision.block(text)
    return Decision()


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
