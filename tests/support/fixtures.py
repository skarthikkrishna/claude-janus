"""Loader for captured hook payloads (spec 20: contract and conformance layers).

Layout: tests/fixtures/payloads/<claude version>[-label]/<scenario>/<Event>-<n>.json
with an optional <Event>-<n>.meta.json beside each. A directory whose name has a
label suffix (for example "2.1.332-recon") is a secondary set; contract tests key
on the newest unlabelled version.
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "payloads"
NAME = re.compile(r"^([A-Za-z]+)-(\d+)\.json$")
VERSION = re.compile(r"^(\d+(?:\.\d+)*)(?:-([a-z0-9-]+))?$")


@dataclass(frozen=True)
class Payload:
    set: str
    scenario: str
    event: str
    n: int
    data: dict
    meta: dict = field(default=None, compare=False)

    @property
    def is_agent(self):
        return bool(self.data.get("agent_id"))


def version_key(name):
    m = VERSION.match(name)
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def sets():
    """All fixture sets, newest version first; unlabelled before labelled."""
    names = [p.name for p in ROOT.iterdir() if p.is_dir() and VERSION.match(p.name)]
    return sorted(names, key=lambda n: (version_key(n), VERSION.match(n).group(2) is None),
                  reverse=True)


def newest():
    for name in sets():
        if VERSION.match(name).group(2) is None:
            return name
    raise LookupError("no unlabelled fixture set under %s" % ROOT)


def load(set_name=None):
    set_name = set_name or newest()
    out = []
    for scen in sorted(p for p in (ROOT / set_name).iterdir() if p.is_dir()):
        for f in sorted(scen.iterdir()):
            m = NAME.match(f.name)
            if not m:
                continue
            meta_path = f.with_name(f.stem + ".meta.json")
            meta = json.loads(meta_path.read_text()) if meta_path.exists() else None
            out.append(Payload(set_name, scen.name, m.group(1), int(m.group(2)),
                               json.loads(f.read_text()), meta))
    return out


def _tool(event, tool, agent):
    return lambda p: p.event == event and p.data.get("tool_name") == tool and p.is_agent == agent


# The event kinds Phase 1 handlers are written against (P0-04). Each entry is
# (name, predicate over a Payload, minimum count).
REQUIRED = [
    ("SessionStart", lambda p: p.event == "SessionStart", 1),
    ("SessionEnd", lambda p: p.event == "SessionEnd", 1),
    ("Stop main", lambda p: p.event == "Stop", 1),
    ("UserPromptSubmit typed", lambda p: p.event == "UserPromptSubmit"
        and not p.data.get("prompt", "").startswith("<"), 1),
    ("UserPromptSubmit task-notification", lambda p: p.event == "UserPromptSubmit"
        and p.data.get("prompt", "").startswith("<task-notification>"), 1),
    ("UserPromptSubmit /probe", lambda p: p.event == "UserPromptSubmit"
        and p.data.get("prompt", "").startswith("/probe"), 1),
] + [
    ("%s %s main" % (e, t), _tool(e, t, False), 1)
    for e in ("PreToolUse", "PostToolUse") for t in ("Bash", "Read", "Write", "Edit", "Agent", "Workflow")
] + [
    ("%s Bash agent" % e, _tool(e, "Bash", True), 1) for e in ("PreToolUse", "PostToolUse")
] + [
    ("SubagentStart plugin agent", lambda p: p.event == "SubagentStart" and p.scenario == "plugin-agent"
        and p.data.get("agent_type") == "probe:lean", 1),
    ("SubagentStop plugin agent", lambda p: p.event == "SubagentStop" and p.scenario == "plugin-agent"
        and p.data.get("agent_type") == "probe:lean", 1),
    ("SubagentStart workflow agent", lambda p: p.event == "SubagentStart" and p.scenario == "workflow", 2),
    ("SubagentStop workflow agent", lambda p: p.event == "SubagentStop" and p.scenario == "workflow", 2),
    ("PreToolUse workflow agent", lambda p: p.event == "PreToolUse" and p.scenario == "workflow"
        and p.is_agent, 2),
    ("PostToolUse AskUserQuestion click", lambda p: p.event == "PostToolUse"
        and p.data.get("tool_name") == "AskUserQuestion"
        and "Alpha" in p.data.get("tool_response", {}).get("answers", {}).values(), 1),
    ("PostToolUse AskUserQuestion free text", lambda p: p.event == "PostToolUse"
        and p.data.get("tool_name") == "AskUserQuestion"
        and "free text answer" in p.data.get("tool_response", {}).get("answers", {}).values(), 1),
    ("PreToolUse parallel Bash", lambda p: p.event == "PreToolUse" and p.scenario == "parallel"
        and p.data.get("tool_name") == "Bash", 3),
]


def missing(payloads):
    return [name for name, pred, need in REQUIRED if sum(1 for p in payloads if pred(p)) < need]
