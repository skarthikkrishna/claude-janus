"""Loader for captured hook payloads (spec 20: contract and conformance layers).

Layout: tests/fixtures/payloads/<claude version>[-label]/<scenario>/<Event>-<n>.json
with an optional <Event>-<n>.meta.json beside each. A directory whose name has a
label suffix (for example "2.1.332-recon") is a secondary set; contract tests key
on the newest unlabelled version.

Interactive kinds (an answered AskUserQuestion) cannot be captured headless, so a
new version's set may lack them. current() is the newest set plus, for each kind
(event, actor, tool) it lacks, that kind's payloads from the newest older
unlabelled set that has it: "the newest captured fixture of that event" (spec 20).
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


def kind(p):
    return (p.event, p.is_agent, p.data.get("tool_name"))


def current():
    """The newest set, with kinds it lacks filled from older unlabelled sets. A filled
    payload keeps only its tool_* fields from the older set; the envelope (every
    other top-level key) is the newest set's for the same event and actor, so a
    change to the envelope is drift even for kinds captured only interactively."""
    out = load()
    newest = list(out)
    have = {kind(p) for p in out}
    for name in sets()[1:]:
        if VERSION.match(name).group(2) is not None:
            continue
        older = [p for p in load(name) if kind(p) not in have]
        out += [_reframe(p, newest) for p in older]
        have |= {kind(p) for p in older}
    return out


def _reframe(p, newest):
    env = next((q for q in newest if q.event == p.event and q.is_agent == p.is_agent
                and "tool_name" in q.data), None) or \
        next((q for q in newest if q.event == p.event and q.is_agent == p.is_agent), None)
    if env is None:
        return p
    data = {k: v for k, v in env.data.items() if not k.startswith("tool_")}
    data.update({k: v for k, v in p.data.items() if k.startswith("tool_")})
    return Payload(p.set, p.scenario, p.event, p.n, data, p.meta)


# Shape changes between consecutive unlabelled sets, found and accepted (spec 20:
# conformance fails on drift; a new set's drift is recorded here once reviewed, with
# whether janus needed a change). (older, newer) -> sorted distinct differences.
KNOWN_DRIFT = {
    ("2.1.332", "2.1.339"): [
        # absent from every 2.1.339 payload (headless); janus never reads it
        "$.scratchpad_dir: missing",
        # Write/Edit results gained a structured diff; janus never reads it
        "$.tool_response.gitDiff: not in fixture",
    ],
}


def _tool(event, tool, agent):
    return lambda p: p.event == event and p.data.get("tool_name") == tool and p.is_agent == agent


# The event kinds Phase 1 handlers are written against (P0-04). Each entry is
# (name, predicate over a Payload, minimum count).
HEADLESS = [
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
    ("PreToolUse parallel Bash", lambda p: p.event == "PreToolUse" and p.scenario == "parallel"
        and p.data.get("tool_name") == "Bash", 3),
]

# Kinds only an operator at a real dialog produces (P0-06); not capturable headless.
INTERACTIVE = [
    ("PostToolUse AskUserQuestion click", lambda p: p.event == "PostToolUse"
        and p.data.get("tool_name") == "AskUserQuestion"
        and "Alpha" in p.data.get("tool_response", {}).get("answers", {}).values(), 1),
    ("PostToolUse AskUserQuestion free text", lambda p: p.event == "PostToolUse"
        and p.data.get("tool_name") == "AskUserQuestion"
        and "free text answer" in p.data.get("tool_response", {}).get("answers", {}).values(), 1),
]

REQUIRED = HEADLESS + INTERACTIVE


def missing(payloads, required=None):
    return [name for name, pred, need in (REQUIRED if required is None else required)
            if sum(1 for p in payloads if pred(p)) < need]
