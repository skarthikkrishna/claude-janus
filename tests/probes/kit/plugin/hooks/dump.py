"""Probe-kit hook: record the payload, then answer as control.json says.

Inert (exit 0, no output) unless PROBE_OUT, or the file ~/.janus-probe-out (for
GUI surfaces that cannot be given an environment variable), names a directory.
`dump.py --env` prints the environment view from wherever it is run. For every event:
  <PROBE_OUT>/<Event>-<n>.json        the raw payload, byte for byte
  <PROBE_OUT>/<Event>-<n>.meta.json   what the hook could see at that moment:
      transcript existence and tail (shape only), cwd, env names present,
      wall time, and which control rule fired.
<PROBE_OUT>/control.json (optional) is a list of rules; the first rule whose
"event" and "match" fit, and whose "times" is not used up, decides the reply:
  {"event": "SubagentStop", "match": {"agent_type": "probe:lean"},
   "contains": "text that must appear in the raw payload", "times": 1,
   "sleep": 0, "exit": 2, "stderr": "...", "stdout": {...} or "text"}
Test tooling, not janus code: it may use whatever it likes.
"""
import json
import os
import sys
import time

ENV_NAMES = ["PATH", "HOME", "SHELL", "SSH_AUTH_SOCK", "GPG_TTY", "GPG_AGENT_INFO",
             "GIT_ASKPASS", "SSH_ASKPASS", "GIT_TERMINAL_PROMPT", "GIT_SSH_COMMAND",
             "CLAUDE_PLUGIN_ROOT", "CLAUDE_PLUGIN_DATA", "CLAUDE_PROJECT_DIR",
             "CLAUDE_ENV_FILE", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "TERM",
             "VSCODE_PID", "TERM_PROGRAM", "NVM_DIR", "VIRTUAL_ENV", "JANUS_HOME"]


TOOLS = ["git", "node", "npm", "python3", "ssh", "gpg", "gh", "make"]
POINTER = os.path.join(os.path.expanduser("~"), ".janus-probe-out")


def out_dir():
    """PROBE_OUT, else the directory named in ~/.janus-probe-out (for GUI surfaces)."""
    out = os.environ.get("PROBE_OUT")
    if not out and os.path.isfile(POINTER):
        with open(POINTER) as f:
            out = f.read().strip()
    return out if out and os.path.isdir(out) else None


def environment():
    """What a hook process can see: env names present (never values), toolchain on PATH."""
    import shutil
    return {"env_present": {k: (k in os.environ) for k in ENV_NAMES},
            "path_entries": len(os.environ.get("PATH", "").split(os.pathsep)),
            "tools": {t: bool(shutil.which(t)) for t in TOOLS}}


def claim(path_fmt):
    n = 0
    while True:
        path = path_fmt % n
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            return n, path, fd
        except FileExistsError:
            n += 1


def shape(row):
    """Keep structure, drop content: the tail is evidence of timing and fields."""
    msg = row.get("message") if isinstance(row.get("message"), dict) else {}
    content = msg.get("content")
    if isinstance(content, list):
        content = [c.get("type") for c in content if isinstance(c, dict)]
    elif isinstance(content, str):
        content = {"str_len": len(content), "head": content[:60]}
    keep = {k: row.get(k) for k in ("type", "uuid", "parentUuid", "promptId", "isSidechain",
                                    "agentId", "origin", "promptSource", "userType",
                                    "entrypoint", "isMeta", "subtype") if k in row}
    keep["keys"] = sorted(row.keys())
    if msg:
        keep["message"] = {"role": msg.get("role"), "model": msg.get("model"),
                           "usage": msg.get("usage"), "content": content}
    return keep


def transcript_tail(path, n=4):
    info = {"path_given": bool(path), "exists": False}
    if not path or not os.path.exists(path):
        return info
    info["exists"] = True
    with open(path, "rb") as f:
        data = f.read()
    info["bytes"] = len(data)
    rows = []
    for line in data.splitlines()[-n:]:
        try:
            rows.append(shape(json.loads(line)))
        except ValueError:
            rows.append({"unparsed_len": len(line)})
    info["tail"] = rows
    return info


def pick_rule(out, event, payload, raw):
    try:
        with open(os.path.join(out, "control.json")) as f:
            rules = json.load(f)
    except (OSError, ValueError):
        return None, None
    for i, rule in enumerate(rules):
        if rule.get("event") not in (None, event):
            continue
        if any(lookup(payload, k) != v for k, v in rule.get("match", {}).items()):
            continue
        if rule.get("contains") and rule["contains"] not in raw:
            continue
        times = rule.get("times")
        if times is not None:
            k, _, fd = claim(os.path.join(out, ".rule-%d-%%d" % i))
            os.close(fd)
            if k >= times:
                continue
        return i, rule
    return None, None


def lookup(obj, dotted):
    for part in dotted.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(part)
    return obj


def main():
    event = sys.argv[1] if len(sys.argv) > 1 else "Unknown"
    if event == "--env":  # the same view from the Bash tool, for probe 0.11
        print(json.dumps(environment(), indent=1, sort_keys=True))
        return 0
    out = out_dir()
    if not out:
        return 0
    started = time.time()
    raw = sys.stdin.read()
    n, path, fd = claim(os.path.join(out, event + "-%d.json"))
    with os.fdopen(fd, "w") as f:
        f.write(raw)
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = {}
    idx, rule = pick_rule(out, event, payload, raw)
    meta = {"event": event, "n": n, "t_start": started, "pid": os.getpid(),
            "cwd": os.getcwd(), **environment(),
            "transcript": transcript_tail(payload.get("transcript_path")),
            "agent_transcript": transcript_tail(payload.get("agent_transcript_path"), 2)
            if payload.get("agent_transcript_path") else None,
            "rule": idx}
    rule = rule or {}
    if rule.get("sleep"):
        time.sleep(float(rule["sleep"]))
    meta["t_end"] = time.time()
    with open(os.path.join(out, "%s-%d.meta.json" % (event, n)), "w") as f:
        json.dump(meta, f, indent=1)
    reply = rule.get("stdout")
    if reply is not None:
        sys.stdout.write(reply if isinstance(reply, str) else json.dumps(reply))
    if rule.get("stderr"):
        sys.stderr.write(rule["stderr"])
    return int(rule.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
