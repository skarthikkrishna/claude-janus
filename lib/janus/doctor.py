"""janus doctor (spec 18), built in stages (D18). Writes only machine-local files
and never spawns a session (D8). P1-03: Python, plugin, heartbeats, locking,
WSL2 drives. Each check returns (status, text); status is ok | warn | fail."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from janus import MIN_PYTHON, hostos, paths, store

ROOT = Path(__file__).resolve().parents[2]
OK, WARN, FAIL = "ok", "warn", "fail"
HEARTBEAT_STALE_S = 3600
ENTRY_GRACE_S = 400  # longest hook timeout (PreToolUse, 360 s) plus margin


def check_python(version=None, executable=None):
    version = version or sys.version_info
    executable = executable or sys.executable
    v = "%d.%d" % tuple(version[:2])
    if tuple(version[:2]) < MIN_PYTHON:
        return FAIL, "Python %s at %s is below %d.%d" % ((v, executable) + MIN_PYTHON)
    return OK, "Python %s at %s" % (v, executable)


def check_plugin(root=ROOT, environ=None):
    from janus.hook import EVENTS
    environ = os.environ if environ is None else environ
    try:
        hooks = json.loads((root / "hooks" / "hooks.json").read_text())["hooks"]
    except (OSError, ValueError, KeyError) as e:
        return FAIL, "hooks/hooks.json unreadable: %s" % e
    missing = [ev for ev in EVENTS
               if not any("shim.sh\" " + ev in h.get("command", "")
                          for entry in hooks.get(ev, []) for h in entry.get("hooks", []))]
    if missing:
        return FAIL, "hooks not registered for: " + ", ".join(missing)
    if not os.access(root / "hooks" / "shim.sh", os.R_OK):
        return FAIL, "hooks/shim.sh missing"
    dupes = enabled_janus_plugins(environ)
    if len(dupes) > 1:
        return FAIL, ("more than one enabled plugin named janus (%s): one set of hooks is "
                      "dropped; disable all but one" % ", ".join(dupes))
    return OK, "hooks registered for %d events" % len(EVENTS)


def config_dir(environ):
    return paths.real(environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def enabled_janus_plugins(environ):
    try:
        settings = json.loads((config_dir(environ) / "settings.json").read_text())
    except (OSError, ValueError):
        return []
    enabled = settings.get("enabledPlugins") or {}
    return sorted(k for k, v in enabled.items() if v and k.split("@", 1)[0] == "janus")


def plugin_data_dirs(environ):
    """$CLAUDE_PLUGIN_DATA under a hook; from a terminal, every janus data dir."""
    if environ.get(paths.ENV_PLUGIN_DATA):
        return [paths.plugin_data(environ)]
    base = config_dir(environ) / "plugins" / "data"
    try:
        return [paths.PluginData(p) for p in sorted(base.iterdir())
                if p.is_dir() and p.name.split("-", 1)[0] == "janus"]
    except OSError:
        return []


def heartbeats(environ, now=None):
    """[(session, event, phase, age_s)] across every janus data dir."""
    now = time.time() if now is None else now
    out = []
    for pd in plugin_data_dirs(environ):
        hb = pd.path / "heartbeat"
        if not hb.is_dir():
            continue
        for sdir in hb.iterdir():
            for f in sdir.iterdir() if sdir.is_dir() else ():
                try:
                    phase, ts = f.read_text().split()[:2]
                    out.append((sdir.name, f.name, phase, now - float(ts)))
                except (OSError, ValueError):
                    continue
    return out


def bound_sessions(environ):
    out = set()
    for pd in plugin_data_dirs(environ):
        d = pd.path / "sessions"
        if d.is_dir():
            out |= {p.stem for p in d.glob("*.json")}
    return out


def check_heartbeats(environ, now=None):
    bound = bound_sessions(environ)
    beats = [b for b in heartbeats(environ, now) if b[0] in bound]
    if not bound:
        return OK, "no bound session"
    stuck = sorted("%s/%s" % (s, e) for s, e, ph, age in beats
                   if ph == "enter" and age > ENTRY_GRACE_S)
    if stuck:
        return FAIL, "handler entered and never exited: " + ", ".join(stuck)
    if not beats or min(age for *_, age in beats) > HEARTBEAT_STALE_S:
        return FAIL, "no hook handler has run in a bound session in the last hour"
    return OK, "%d bound session(s), last handler %.0f s ago" % (
        len(bound), min(age for *_, age in beats))


def check_locking(home_path):
    """Exclusive lock really excludes, and atomic replace leaves exactly one file."""
    home_path = Path(home_path)
    while not home_path.exists() and home_path.parent != home_path:
        home_path = home_path.parent  # test where it would be created; create nothing
    try:
        with tempfile.TemporaryDirectory(dir=home_path, prefix=".doctor-") as d:
            lockp = Path(d) / "probe.lock"
            with hostos.lock(lockp):
                if not hostos.is_locked(lockp):
                    return FAIL, "a held lock on %s did not exclude a second holder" % home_path
            target = Path(d) / "probe.json"
            for i in range(3):
                store.write_json(target, "snapshot", {"i": i})
            if store.read_json(target, "snapshot").get("i") != 2 or \
                    sorted(p.name for p in Path(d).iterdir()) != ["probe.json", "probe.lock"]:
                return FAIL, "atomic replace misbehaved on %s" % home_path
    except OSError as e:
        return FAIL, "cannot test locking on %s: %s" % (home_path, e)
    return OK, "locking and atomic replace sound on %s" % home_path


def check_wsl_drive(home_path, *, wsl=None):
    try:
        paths.refuse_windows_drive(home_path, wsl=wsl)
    except paths.PathRefused as e:
        return FAIL, str(e)
    return OK, "state home not on a Windows drive"


def check_answer_timeout(environ):
    from janus import cards
    where = cards.answer_timeout(environ)
    if where:
        return FAIL, ("askUserQuestionTimeout is set in %s: a timed-out dialog cannot be told "
                      "from a click (probe 0.2), so approval cards are not issued; remove it"
                      % where)
    return OK, "no answer timeout set"


def run(environ=None, *, out=sys.stdout):
    environ = os.environ if environ is None else environ
    try:
        root = paths.janus_root(environ)
    except paths.PathRefused as e:
        checks = [("State home", (FAIL, str(e)))]
    else:
        checks = [("WSL2 drives", check_wsl_drive(root))]
        if checks[0][1][0] == OK:
            checks.append(("Locking", check_locking(root)))
    checks = [("Python", check_python()), ("Plugin", check_plugin(environ=environ)),
              ("Heartbeats", check_heartbeats(environ)),
              ("Answer timeout", check_answer_timeout(environ))] + checks
    worst = OK
    for name, (status, text) in checks:
        out.write("%-4s  %-14s %s\n" % (status, name, text))
        if status == FAIL or (status == WARN and worst == OK):
            worst = status
    return 1 if worst == FAIL else 0
