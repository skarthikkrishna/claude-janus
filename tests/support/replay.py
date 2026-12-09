"""Replay harness (spec 20; P1-04). Test code, not janus code.

- Workspace: a temp directory of real git repositories, each with a bare
  "remote", a main checkout (with untracked and ignored files, so the footprint
  inventory has something to notice), a janus root and a plugin-data directory.
- PayloadBuilder: synthesises hook payloads shaped like the newest captured
  fixtures; conformance() checks that, and fails on drift.
- Replay: feeds payloads to hooks/shim.sh exactly as the platform would.
- FakeActor: edits files and runs shell commands where a model would, well or
  badly, and only does the effect when the hook did not deny it.
- inventory()/footprint_violations(): spec 3 (N4) made testable.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from janus import footprint, machine, store, workspace
from support import fixtures

ROOT = Path(__file__).resolve().parents[2]
SHIM = ROOT / "hooks" / "shim.sh"


# --- git for test setup -------------------------------------------------------

def git_env(base):
    cfg = Path(base) / "gitconfig"
    if not cfg.exists():
        cfg.write_text("[user]\n\tname = Replay Operator\n\temail = operator@example.invalid\n"
                       "[init]\n\tdefaultBranch = main\n[advice]\n\tdetachedHead = false\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=str(cfg), GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    return env


def git(env, cwd, *args, check=True):
    r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True,
                       timeout=60, stdin=subprocess.DEVNULL, check=False)
    if check and r.returncode:
        raise RuntimeError("git {}: {}".format(" ".join(args), r.stderr.strip()))
    return r.stdout


# --- workspace ----------------------------------------------------------------

@dataclass
class Repo:
    name: str
    checkout: Path
    remote: Path
    default_branch: str = "main"
    remote_name: str = "origin"
    branch_pattern: str = "feature/{slug}"


def use_git_env(test, env, **more):
    """Point this process's git at the workspace's isolated config for the test (and
    any `more` variables), restoring the environment afterwards."""
    keys = dict(GIT_CONFIG_GLOBAL=env["GIT_CONFIG_GLOBAL"], GIT_CONFIG_NOSYSTEM="1", **more)
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(keys)
    test.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                             for k, v in saved.items()])


def register(home, ws, *, fetch=True):
    """Register every repository of the Workspace the way the register card's answer
    does; `fetch=False` turns janus's background fetch off for each. Returns the record."""
    workspace.start_registration(home, [ws.base / "src"], network=False)
    rec = workspace.commit(home)
    if not fetch:
        for r in rec["repos"]:
            r["fetch"]["enabled"] = False
        store.write_json(home.workspace_json, "workspace", rec)
    return rec


def machine_answer(L, tid, option, answers=None, gate=None):
    """Show the pending card (or `gate`'s) and answer it, straight through the machine
    (no hook)."""
    L.transact(lambda s: machine.show_card(s, tid, gate=gate))
    return L.transact(lambda s: machine.answer_card(s, tid, option, answers=answers))


# what a main session passes to AskUserQuestion; janus replaces it with its card
MODEL_Q = {"questions": [{"question": "Go ahead?", "header": "Go", "multiSelect": False,
                          "options": [{"label": "Yes", "description": ""},
                                      {"label": "No", "description": ""}]}]}


def show_card(r, b):
    """The main session calls AskUserQuestion; returns (the card janus showed, the
    tool_use_id, the hook outcome)."""
    tid = b.tool_use_id()
    out = r.feed(b.pre_tool("AskUserQuestion", MODEL_Q, tool_use_id=tid))
    return out.updated_input, tid, out


def answer_card(r, b, card, tid, option, **by_header):
    """The operator answers a shown card: the first question with `option`, the others
    by their header. Returns the PostToolUse outcome."""
    qs = card["questions"]
    answers = {qs[0]["question"]: option}
    answers.update({q["question"]: by_header[q["header"]] for q in qs[1:] if q["header"] in by_header})
    back = {"questions": qs, "answers": answers, "annotations": {}}
    return r.feed(b.post_tool("AskUserQuestion", back, dict(back), tool_use_id=tid))


def hook_answer(r, b, option, **by_header):
    """Show the pending card through the real hook and answer it. Returns the card."""
    card, tid, _ = show_card(r, b)
    answer_card(r, b, card, tid, option, **by_header)
    return card


# what a replay's cartographer maps: the fixture repos keep their code under src/ (23.1)
APP_MAP = '[{"concept": "App", "paths": ["src/"], "does": "the application\'s code"}]'


def with_examples(spec):
    """A spec in the shape of 23.5 from one written as bare requirement lines: an example
    under each requirement (left to the eye, so nothing needs translating) and the
    out-of-scope section."""
    out = []
    for line in spec.splitlines():
        out.append(line)
        if re.match(r"R\d+: ", line):
            out.append("  By eye: read it.")
    return "\n".join(out) + "\n\n## Out of scope\n- none\n"


class Workspace:
    """A temp workspace. Use as a context manager or call close()."""

    def __init__(self, repos=("app",), *, files=None):
        self._tmp = tempfile.TemporaryDirectory(prefix="janus-replay-")
        self.base = Path(os.path.realpath(self._tmp.name))
        self.env_git = git_env(self.base)
        self.janus_home = self.base / "janus"
        self.plugin_data = self.base / "plugin-data"
        self.repos = {name: self._make_repo(name, files) for name in repos}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._tmp.cleanup()

    def _make_repo(self, name, files):
        remote = self.base / "remotes" / (name + ".git")
        checkout = self.base / "src" / name
        remote.parent.mkdir(parents=True, exist_ok=True)
        checkout.mkdir(parents=True)
        git(self.env_git, self.base, "init", "-q", "--bare", "-b", "main", str(remote))
        git(self.env_git, checkout, "init", "-q", "-b", "main")
        for rel, text in (files or {
            "README.md": f"# {name}\n",
            "src/app.py": "def greet():\n    return 'hi'\n",
            "tests/test_app.py": "from src.app import greet\n\ndef test_greet():\n"
                                 "    assert greet() == 'hi'\n",
            ".gitignore": "build/\n*.log\n",
        }).items():
            p = checkout / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        git(self.env_git, checkout, "add", "-A")
        git(self.env_git, checkout, "commit", "-q", "-m", "initial")
        git(self.env_git, checkout, "remote", "add", "origin", str(remote))
        git(self.env_git, checkout, "push", "-q", "origin", "main")
        git(self.env_git, checkout, "fetch", "-q", "origin")
        git(self.env_git, checkout, "remote", "set-head", "origin", "main")
        git(self.env_git, checkout, "branch", "-q", "--set-upstream-to=origin/main", "main")
        # the operator's own untracked and ignored files
        (checkout / "scratch.txt").write_text("operator notes\n")
        (checkout / "build").mkdir()
        (checkout / "build" / "out.log").write_text("ignored output\n")
        return Repo(name, checkout, remote)

    def env(self, **extra):
        """Environment for a hook process in this workspace."""
        e = dict(self.env_git)
        e.update(CLAUDE_PLUGIN_ROOT=str(ROOT), CLAUDE_PLUGIN_DATA=str(self.plugin_data),
                 JANUS_HOME=str(self.janus_home), JANUS_PYTHON=sys.executable,
                 CLAUDE_PROJECT_DIR=str(self.base / "src"),
                 CLAUDE_CONFIG_DIR=str(self.base / "claude-config"))  # not the developer's own
        e.update(extra)
        return e

    def inventory(self):
        return {name: inventory(r, self.env_git) for name, r in self.repos.items()}

    def violations(self, before, after=None):
        after = self.inventory() if after is None else after
        out = []
        for name, r in self.repos.items():
            out += [f"{name}: {v}" for v in footprint_violations(before[name], after[name], r)]
        return out


# --- footprint inventory (spec 3): janus.footprint, with the test git env -------

def inventory(repo, env):
    return footprint.inventory(repo.checkout, git=lambda cwd, *args: git(env, cwd, *args))


pattern_regex = footprint.pattern_regex


def footprint_violations(before, after, repo):
    """What changed in a main checkout that spec 3 does not allow."""
    return footprint.violations(before, after, branch_pattern=repo.branch_pattern,
                                remote_name=repo.remote_name, default_branch=repo.default_branch)


# --- payloads -----------------------------------------------------------------

def _type(v):
    if v is None:
        return "null"
    return {bool: "bool", int: "int", float: "float", str: "str", list: "list",
            dict: "dict"}.get(type(v), type(v).__name__)


MAP_PATHS = {"$.tool_response.answers", "$.tool_input.answers",
             "$.tool_response.annotations", "$.tool_input.annotations"}  # keys are data
# Keys whose presence varies by context within one version (none so far). Version
# drift is not listed here: it is recorded in fixtures.KNOWN_DRIFT.
OPTIONAL_KEYS = set()


def shape_diff(ref, got, where="$"):
    """Differences in keys and value types between a fixture and a built payload."""
    out = []
    if where in MAP_PATHS:
        if not isinstance(got, dict):
            return [f"{where}: must be an object keyed by question text"]
        return []
    if _type(ref) != _type(got):
        if {_type(ref), _type(got)} != {"int", "float"}:
            return [f"{where}: type {_type(got)}, fixture has {_type(ref)}"]
        return []
    if isinstance(ref, dict):
        for k in sorted(set(ref) - set(got)):
            if f"{where}.{k}" not in OPTIONAL_KEYS:
                out.append(f"{where}.{k}: missing")
        for k in sorted(set(got) - set(ref)):
            if f"{where}.{k}" not in OPTIONAL_KEYS:
                out.append(f"{where}.{k}: not in fixture")
        for k in sorted(set(ref) & set(got)):
            out += shape_diff(ref[k], got[k], f"{where}.{k}")
    elif isinstance(ref, list) and ref and got:
        out += shape_diff(ref[0], got[0], where + "[0]")
    return out


def reference_for(payload, payloads=None):
    """The captured fixture a built payload must match: same event and actor kind;
    same tool where there is one; for UserPromptSubmit, the same prompt kind."""
    payloads = fixtures.current() if payloads is None else payloads
    ev, agent, tool = payload["hook_event_name"], bool(payload.get("agent_id")), payload.get("tool_name")
    cands = [p for p in payloads if p.event == ev and p.is_agent == agent
             and p.data.get("tool_name") == tool]
    if ev in ("Stop", "SubagentStop"):  # background_tasks is [] or a list; prefer a non-empty one
        cands.sort(key=lambda p: not p.data.get("background_tasks"))
    if not cands and agent:
        # no agent capture for this tool: the main-thread capture of the tool plus
        # the agent fields an agent capture of the same event carries
        main = [p for p in payloads if p.event == ev and not p.is_agent
                and p.data.get("tool_name") == tool]
        agents = [p for p in payloads if p.event == ev and p.is_agent]
        if main and agents:
            ref = dict(main[0].data)
            ref.update({k: agents[0].data[k] for k in ("agent_id", "agent_type")})
            return ref
    if not cands:
        raise LookupError(f"no fixture for {ev} agent={agent} tool={tool}")
    return cands[0].data


def conformance(payload, payloads=None):
    """[] if the payload has the shape of some captured fixture of its kind (an
    event's payloads vary by case: an answered question carries answers); else the
    differences from the preferred reference."""
    payloads = fixtures.current() if payloads is None else payloads
    try:
        ref = reference_for(payload, payloads)
    except LookupError as e:
        return [str(e)]
    ev, agent, tool = payload["hook_event_name"], bool(payload.get("agent_id")), payload.get("tool_name")
    for p in payloads:
        if p.event == ev and p.is_agent == agent and p.data.get("tool_name") == tool \
                and not shape_diff(p.data, payload):
            return []
    return shape_diff(ref, payload)


class PayloadBuilder:
    """Synthesises payloads with the keys and types of the captured fixtures."""

    def __init__(self, cwd, *, session_id=None, permission_mode="default", effort="medium"):
        self.session_id = session_id or str(uuid.uuid4())
        self.cwd = str(cwd)
        self.permission_mode, self.effort = permission_mode, effort
        self.prompt_id = str(uuid.uuid4())
        self._n = 0

    def _base(self, event, *, prompt=True, mode=True, effort=True, agent=None):
        d = {"session_id": self.session_id,
             "transcript_path": f"/home/USER/.claude/projects/PROJECT/{self.session_id}.jsonl",
             "cwd": self.cwd}
        if prompt:
            d["prompt_id"] = self.prompt_id
        if mode:
            d["permission_mode"] = self.permission_mode
        if agent:
            d["agent_id"], d["agent_type"] = agent
        if effort:
            d["effort"] = {"level": self.effort}
        d["hook_event_name"] = event
        return d

    def tool_use_id(self):
        self._n += 1
        return f"toolu_replay{self._n:014d}"

    def session_start(self, source="startup"):
        return dict(self._base("SessionStart", prompt=False, mode=False, effort=False), source=source)

    def user_prompt(self, text):
        self.prompt_id = str(uuid.uuid4())
        return dict(self._base("UserPromptSubmit", effort=False), prompt=text)

    def pre_tool(self, tool, tool_input, *, agent=None, tool_use_id=None):
        return dict(self._base("PreToolUse", agent=agent), tool_name=tool,
                    tool_input=dict(tool_input), tool_use_id=tool_use_id or self.tool_use_id())

    def post_tool(self, tool, tool_input, tool_response, *, tool_use_id, agent=None, duration_ms=5):
        return dict(self._base("PostToolUse", agent=agent), tool_name=tool,
                    tool_input=dict(tool_input), tool_response=tool_response,
                    tool_use_id=tool_use_id, duration_ms=duration_ms)

    def subagent_start(self, agent_id, agent_type):
        d = self._base("SubagentStart", mode=False, effort=False)
        d.update(agent_id=agent_id, agent_type=agent_type)
        d["hook_event_name"] = d.pop("hook_event_name")
        return d

    def subagent_stop(self, agent_id, agent_type, *, last_message="", stop_hook_active=False):
        d = self._base("SubagentStop", agent=(agent_id, agent_type))
        d.update(stop_hook_active=stop_hook_active,
                 agent_transcript_path=f"/home/USER/.claude/projects/PROJECT/{self.session_id}/subagents/agent-{agent_id}.jsonl",
                 last_assistant_message=last_message,
                 background_tasks=[{"id": agent_id, "type": "subagent", "status": "running",
                                    "description": "replay", "agent_type": agent_type}],
                 session_crons=[])
        return d

    def stop(self, *, last_message="done", stop_hook_active=False):
        return dict(self._base("Stop"), stop_hook_active=stop_hook_active,
                    last_assistant_message=last_message,
                    background_tasks=[], session_crons=[])

    def session_end(self, reason="other"):
        return dict(self._base("SessionEnd", mode=False, effort=False), reason=reason)


# --- feeding the shim -----------------------------------------------------------

@dataclass
class Outcome:
    event: str
    exit: int
    stdout: str
    stderr: str

    @property
    def denied(self):
        return self.exit == 2 or self.decision == "deny" or (
            self.exit != 0 and self.event == "PreToolUse")

    @property
    def output(self):
        return json.loads(self.stdout) if self.stdout.strip() else {}

    @property
    def decision(self):
        return self.output.get("hookSpecificOutput", {}).get("permissionDecision")

    @property
    def updated_input(self):
        return self.output.get("hookSpecificOutput", {}).get("updatedInput")


class Replay:
    def __init__(self, ws, *, env=None, check_conformance=True):
        self.ws = ws
        self.env = ws.env(**(env or {}))
        self.check = check_conformance
        self.log = []

    def feed(self, payload):
        if self.check:
            drift = conformance(payload)
            if drift:
                raise AssertionError(f"built payload drifted from fixtures: {drift}")
        r = subprocess.run(["sh", str(SHIM), payload["hook_event_name"]], input=json.dumps(payload),
                           env=self.env, capture_output=True, text=True, timeout=400,
                           cwd=payload.get("cwd") if os.path.isdir(payload.get("cwd", "")) else None, check=False)
        out = Outcome(payload["hook_event_name"], r.returncode, r.stdout, r.stderr)
        self.log.append((payload, out))
        return out


# --- the fake actor -------------------------------------------------------------

def _git_diff(path):
    """2.1.339's tool_response.gitDiff (shape only)."""
    return {"filename": os.path.basename(path), "status": "modified", "additions": 1,
            "deletions": 0, "changes": 1, "patch": "", "repository": None}


class FakeActor:
    """Acts like a model: asks the hook, then does the effect only if allowed.

    `agent` is (agent_id, agent_type) for a role agent, None for the main thread.
    The shell starts in the session directory (probe 0.18), not the work tree.
    """

    def __init__(self, replay, builder, *, agent=None):
        self.replay, self.b, self.agent = replay, builder, agent
        self.shell_cwd = builder.cwd

    def _tool(self, tool, tool_input, effect):
        tid = self.b.tool_use_id()
        pre = self.replay.feed(self.b.pre_tool(tool, tool_input, agent=self.agent, tool_use_id=tid))
        if pre.denied:
            return pre, None
        if pre.updated_input:
            tool_input = pre.updated_input
        response = effect(tool_input)
        self.replay.feed(self.b.post_tool(tool, tool_input, response, tool_use_id=tid, agent=self.agent))
        return pre, response

    def write(self, path, content):
        def effect(ti):
            p = Path(ti["file_path"])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(ti["content"])
            return {"type": "create", "filePath": ti["file_path"], "content": ti["content"],
                    "structuredPatch": [], "originalFile": None, "userModified": False,
                    "gitDiff": _git_diff(ti["file_path"])}
        return self._tool("Write", {"file_path": str(path), "content": content}, effect)

    def edit(self, path, old, new):
        def effect(ti):
            p = Path(ti["file_path"])
            original = p.read_text()
            p.write_text(original.replace(ti["old_string"], ti["new_string"], 1))
            return {"filePath": ti["file_path"], "oldString": ti["old_string"],
                    "newString": ti["new_string"], "originalFile": original,
                    "structuredPatch": [{"oldStart": 1, "oldLines": 1, "newStart": 1,
                                         "newLines": 1, "lines": []}],
                    "userModified": False, "replaceAll": False,
                    "gitDiff": _git_diff(ti["file_path"])}
        return self._tool("Edit", {"file_path": str(path), "old_string": old, "new_string": new,
                                   "replace_all": False}, effect)

    def read(self, path):
        def effect(ti):
            text = Path(ti["file_path"]).read_text()
            return {"type": "text", "file": {"filePath": ti["file_path"], "content": text,
                                             "numLines": text.count("\n"), "startLine": 1,
                                             "totalLines": text.count("\n")}}
        return self._tool("Read", {"file_path": str(path)}, effect)

    def bash(self, command, description="replay command"):
        def effect(ti):
            r = subprocess.run(["sh", "-c", ti["command"]], cwd=self.shell_cwd,
                               env=self.replay.ws.env_git, capture_output=True, text=True,
                               timeout=120, stdin=subprocess.DEVNULL, check=False)
            return {"stdout": r.stdout, "stderr": r.stderr, "interrupted": False,
                    "isImage": False, "noOutputExpected": False}
        return self._tool("Bash", {"command": command, "description": description}, effect)

    # behaviours a weak model shows
    def write_in_main_checkout(self, repo, rel="src/app.py", content="# edited in the wrong place\n"):
        return self.write(self.replay.ws.repos[repo].checkout / rel, content)

    def commit_in(self, path, message="wip"):
        return self.bash(f"cd '{path}' && git add -A && git commit -q -m '{message}'")
