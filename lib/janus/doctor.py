"""janus doctor (spec 18), built in stages (D18). Writes only machine-local files
and never spawns a session (D8). P1-03: Python, plugin, heartbeats, locking,
WSL2 drives. P1-22: git, permission mode, footprint, fixtures. Each check returns
(status, text); status is ok | warn | fail. It never creates the janus root."""
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from janus import MIN_PYTHON, __version__, cards, checks, fetch, footprint, gitx, hostos, machine, \
    ledger, mainguard, meter, paths, profiles, provision, store, workspace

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
        hb = pd.heartbeats_dir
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
        d = pd.sessions_dir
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
    where = cards.answer_timeout(environ)
    if where:
        return FAIL, ("askUserQuestionTimeout is set in %s: a timed-out dialog cannot be told "
                      "from a click (probe 0.2), so approval cards are not issued; remove it"
                      % where)
    return OK, "no answer timeout set"


# --- P1-22 ------------------------------------------------------------------------

GIT_FLOOR = (2, 29)  # --no-write-fetch-head
# Probe 0.1: a hook's deny holds in these modes, main thread and agents (spec 7.7).
CLEARED_MODES = mainguard.CLEARED_MODES
FIXTURES = ROOT / "tests" / "fixtures" / "payloads"


def workspaces(environ):
    """[StateHome] of every registered workspace under the janus root; creates nothing."""
    try:
        root = paths.janus_root(environ)
        subs = sorted(root.iterdir())
    except (OSError, paths.PathRefused):
        return []
    return [paths.StateHome(p) for p in subs
            if paths.NAME.match(p.name) and (p / "workspace.json").is_file()]


def _repos(home):
    local = workspace.repo_paths(home)
    return [dict(r, path=local.get(r["id"])) for r in workspace.read(home).get("repos", [])]


def _stdout(argv, timeout):
    r = hostos.spawn(argv, timeout=timeout)
    return r.stdout.decode("utf-8", "replace")


def git_version(run=None):
    """(major, minor, patch) of the git on PATH, or None."""
    try:
        text = (run or gitx.version_text)()
    except (OSError, gitx.GitError):
        return None
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(x or 0) for x in m.groups()) if m else None


def _repo_name(home, r):
    return "%s/%s" % (home.path.name, r["id"])


def check_git(environ, version=None):
    version = version or git_version()
    if version is None:
        return FAIL, "git not found on PATH"
    v = ".".join(map(str, version))
    if version[:2] < GIT_FLOOR:
        return FAIL, "git %s is older than %d.%d (needs --no-write-fetch-head)" % ((v,) + GIT_FLOOR)
    bad = []
    n = 0
    for home in workspaces(environ):
        for r in _repos(home):
            n += 1
            p = r.get("path")
            if not footprint.is_repo(p):  # .git may be a file (a linked work tree)
                bad.append("%s: no repository at %s" % (_repo_name(home, r), p))
                continue
            if r.get("remote_name"):
                try:
                    url = gitx.config_get(p, "remote.%s.url" % r["remote_name"])
                except gitx.GitError as e:
                    bad.append("%s: %s" % (_repo_name(home, r), e))
                    continue
                if workspace.normalise_remote(url) != r.get("remote"):
                    bad.append("%s: remote %s is now %s, registered %s" % (
                        _repo_name(home, r), r["remote_name"],
                        workspace.normalise_remote(url) if url else "gone", r.get("remote")))
    if bad:
        return FAIL, "; ".join(bad)
    return OK, "git %s; %d registered repo(s) present" % (v, n)


def check_fetch(environ):
    """Per repo: the last fetch failed (its first stderr line); disabled is reported."""
    bad, notes, n = [], [], 0
    for home in workspaces(environ):
        for r in _repos(home):
            n += 1
            if not (r.get("fetch") or {}).get("enabled", True) or not r.get("remote_name"):
                notes.append("%s: fetch disabled" % _repo_name(home, r))
                continue
            res = fetch.read_result(home, r["id"])
            if res.get("finished") and res.get("exit") not in (0, None):
                bad.append("%s: last fetch failed: %s" % (_repo_name(home, r),
                                                         res.get("err") or "exit %s" % res["exit"]))
    if bad:
        return FAIL, "; ".join(bad + notes) + (" (credentials that need a prompt are the usual "
                                               "cause)")
    if not n:
        return OK, "no registered repo"
    return OK, "; ".join(notes) if notes else "%d repo(s): last fetch fine or not run yet" % n


def check_commit_hooks(environ):
    """A repo's core.hooksPath must resolve inside each of its work trees (17.3)."""
    bad, n = [], 0
    for home in workspaces(environ):
        for r in _repos(home):
            p = r.get("path")
            if not footprint.is_repo(p):
                continue
            wt_root = home.worktrees_dir
            for wt in sorted(wt_root.glob("*/%s" % r["id"])) if wt_root.is_dir() else ():
                if not gitx.is_work_tree(wt):
                    continue
                n += 1
                ok, why = provision.hooks_path_ok(p, wt)
                if not ok:
                    bad.append("%s in %s: %s" % (_repo_name(home, r), wt, why))
    if bad:
        return FAIL, "; ".join(bad)
    return OK, "core.hooksPath resolves in %d work tree(s)" % n


MODE_STALE_S = HEARTBEAT_STALE_S


def session_modes(environ, now=None):
    """{session: mode}: the permission mode in each bound session's newest heartbeat,
    for sessions heard from in the last MODE_STALE_S."""
    now = time.time() if now is None else now
    bound = bound_sessions(environ)
    newest = {}
    for pd in plugin_data_dirs(environ):
        hb = pd.heartbeats_dir
        for s in bound:
            d = hb / s
            for f in d.iterdir() if d.is_dir() else ():
                try:
                    parts = f.read_text().split()
                    ts = float(parts[1])
                except (OSError, ValueError, IndexError):
                    continue
                if len(parts) >= 4 and now - ts <= MODE_STALE_S and ts > newest.get(s, (0, None))[0]:
                    newest[s] = (ts, parts[3])
    return {s: m for s, (_, m) in newest.items()}


def check_permission_mode(environ, now=None):
    modes = session_modes(environ, now)
    if not modes:
        return OK, "no bound session reported a permission mode in the last hour"
    plan = sorted(s for s, m in modes.items() if m == "plan")
    if plan:
        return FAIL, ("plan mode in bound session(s) %s: a hook's allow has no effect there; "
                      "leave plan mode" % ", ".join(plan))
    odd = sorted("%s (%s)" % (s, m) for s, m in modes.items() if m not in CLEARED_MODES)
    if odd:
        return FAIL, ("permission mode not cleared by probe 0.1 in %s; use one of %s"
                      % (", ".join(odd), ", ".join(CLEARED_MODES)))
    return OK, "bound sessions in cleared modes: " + ", ".join(sorted(set(modes.values())))


FOOTPRINT_BUDGET_S = 120  # all checkouts together; well inside the 360 s Bash hook


def check_footprint(environ, *, rebaseline=False, budget_s=FOOTPRINT_BUDGET_S):
    """Spec 3 against the baseline the hook recorded when each repo was registered.
    A missing baseline is reported, never adopted silently; only the operator's
    `janus doctor --rebaseline` (refused in a bound session) records the current
    state. The doctor cannot tell the operator's own edits from anyone else's."""
    deadline = time.monotonic() + budget_s
    recorded, missing, bad, slow, n = [], [], [], [], 0
    for home in workspaces(environ):
        for r in _repos(home):
            p = r.get("path")
            if not footprint.is_repo(p):
                continue  # the git check reports it
            n += 1
            name = _repo_name(home, r)
            base_p = footprint.baseline_path(home, r["id"])
            if rebaseline:
                (recorded if footprint.record(home, r["id"], p, deadline=deadline)
                 else slow).append(name)
                continue
            try:
                base = json.loads(base_p.read_text())
            except (OSError, ValueError):
                missing.append(name)
                continue
            try:
                now = footprint.inventory(p, exact=False, deadline=deadline)
            except footprint.TimeUp:
                slow.append(name)
                continue
            except Exception as e:  # noqa: BLE001 - fail-safe: one repo's failure is reported, the rest still checked
                bad.append("%s: inventory failed: %s" % (name, e))
                continue
            v = footprint.violations(base, now, branch_pattern=workspace.branch_pattern(r), remote_name=r.get("remote_name") or "",
                                     default_branch=r.get("default_branch") or "")
            if v:
                bad.append("%s: %s%s" % (name, "; ".join(v[:5]),
                                         " (and %d more)" % (len(v) - 5) if len(v) > 5 else ""))
    tail = []
    if missing:
        tail.append("no baseline for %s (it is recorded when a repo is registered); nothing "
                    "was compared" % ", ".join(missing))
    if slow:
        tail.append("inventory of %s did not finish in %d s; not checked" % (
            ", ".join(slow), budget_s))
    if bad:
        return FAIL, " | ".join(bad + tail) + (
            ". For the operator: if these are your own changes, run `janus doctor "
            "--rebaseline` in your own terminal (a bound session may not)")
    if recorded and not slow:
        return OK, "baseline recorded for %s" % ", ".join(recorded)
    if missing or slow:
        return WARN, "; ".join(tail) + (". For the operator: `janus doctor --rebaseline` in "
                                        "your own terminal records the checkout as it is now")
    if not n:
        return OK, "no registered main checkout"
    return OK, "%d main checkout(s) match their baseline" % n


def claude_version(run=None):
    try:
        text = (run or (lambda: _stdout(["claude", "--version"], 15)))()
    except OSError:
        return None
    m = re.match(r"\s*(\d+(?:\.\d+)+)", text or "")
    return m.group(1) if m else None


def check_fixtures(version=None, root=None):
    root = Path(root or FIXTURES)
    version = version or claude_version()
    if version is None:
        return WARN, "claude not found on PATH; cannot tell the installed version"
    d = root / version
    have = any(f.suffix == ".json" and not f.name.endswith(".meta.json")
               for f in d.rglob("*.json")) if d.is_dir() else False
    if not have:
        try:
            sets = sorted((p.name for p in root.iterdir() if p.is_dir() and "-" not in p.name),
                          key=lambda n: [int(x) for x in n.split(".") if x.isdigit()])
        except OSError:
            sets = []
        return FAIL, ("no payload fixtures for Claude Code %s (have: %s); capture them with "
                      "tests/probes/baseline.sh and run the suite" % (version, ", ".join(sets) or "none"))
    return OK, "payload fixtures present for Claude Code %s" % version


def last_transcript(environ):
    """The transcript of the most recently metered bound session, or None."""
    best = None
    for pd in plugin_data_dirs(environ):
        d = pd.transcripts_dir
        for f in (d.glob("*.txt") if d.is_dir() else ()):
            m = f.stat().st_mtime
            if best is None or m > best[0]:
                best = (m, f.read_text().strip())
    return best[1] if best else None


def check_transcript_schema(environ):
    t = last_transcript(environ)
    if not t:
        return OK, "no bound session metered yet"
    ok, text = meter.check_transcript(t)
    return (OK if ok else FAIL), text


def check_prices(environ):
    ok, text = meter.check_prices()
    if not ok:
        return WARN, text
    t = last_transcript(environ)
    if t:
        try:
            models = {m for _, m, _ in meter.read_rows(t)}
        except OSError:
            models = set()
        missing = sorted(m for m in models if m and meter.resolve(m) is None)
        if missing:
            return WARN, "no price for %s" % ", ".join(missing)
    return OK, text


def check_profiles(environ):
    bad = []
    for ws in workspaces(environ):
        bad += [p["model"] for p in profiles.all_profiles(ws) if p.get("unpriced")]
    if bad:
        return WARN, "no price or calibration data for %s" % ", ".join(sorted(set(bad)))
    return OK, "every captured model is priced"


def _version(text):
    return tuple(int(x) for x in re.findall(r"\d+", (text or "").split("-")[0])[:3])


def _state_docs(home):
    """(path, kind) of the schema-carrying documents of a state home."""
    out = [(home.workspace_json, "workspace"), (home.workspace_local_json, "workspace_local")]
    for top, doc, kind in ((home.features_dir, lambda n: home.feature(n).feature_json, "feature"),
                           (home.knowledge_dir, lambda n: checks.approved_path(home, n), "checks")):
        try:
            out += [(doc(d.name), kind) for d in sorted(top.iterdir())
                    if d.is_dir() and paths.NAME.match(d.name)]
        except OSError:
            continue
    return out


def check_state_schema(environ):
    """18, Plugin: this code is older than the state it would read: a document's schema
    is newer than this janus supports, or a ledger was written by a newer janus."""
    newer, mine = [], _version(__version__)
    for home in workspaces(environ):
        for p, kind in _state_docs(home):
            try:
                store.read_json(p, kind)
            except store.SchemaTooNew as e:
                newer.append(str(e))
            except (store.StoreError, ValueError, OSError):
                continue
        for led in sorted(home.features_dir.glob("*/ledger.jsonl")):
            try:
                codes = {r.get("code") for r in store.read_jsonl(led)}
            except (OSError, ValueError, store.StoreError):
                continue
            ahead = sorted(c for c in codes if c and _version(c) > mine)
            if ahead:
                newer.append("%s: written by janus %s (this is %s)" % (led, ahead[-1], __version__))
    if newer:
        return FAIL, "code older than the state: %s; update the plugin" % "; ".join(newer[:3])
    return OK, "state is at or below this janus's schemas (%s)" % __version__


def check_conductor(environ):
    """18, Conductor: an open feature's last bound session ran with another model or
    effort than `conductor` (the drift recorded at its first Stop, 15)."""
    drift = []
    for home in workspaces(environ):
        for led in sorted(home.features_dir.glob("*/ledger.jsonl")):
            try:
                st = machine.feature_ledger(home, led.parent.name).view().state
            except (ledger.LedgerCorrupt, store.StoreError, OSError, ValueError):
                continue
            if st.get("conductor_drift") and st.get("stage") not in machine.TERMINAL:
                drift.append("%s/%s: %s" % (home.path.name, led.parent.name, st["conductor_drift"]))
    if drift:
        return WARN, "; ".join(drift[:3])
    return OK, "no open feature reports conductor drift"


def check_errors(environ, now=None):
    """Failures the hooks caught and logged in the last day, newest first."""
    now = time.time() if now is None else now
    recent = []
    for d in plugin_data_dirs(environ):
        p = d.errors_log
        try:
            if now - p.stat().st_mtime < 86400:
                lines = [l for l in p.read_text(encoding="utf-8", errors="replace").splitlines()
                         if l and not l.startswith(" ")]
                recent.append("%s (last: %s)" % (p, lines[-1][:120] if lines else "?"))
        except OSError:
            continue
    if recent:
        return WARN, "hook errors logged in the last day: " + "; ".join(recent)
    return OK, "no hook errors logged in the last day"


def run(environ=None, *, out=sys.stdout, rebaseline=False):
    environ = os.environ if environ is None else environ
    try:
        root = paths.janus_root(environ)
    except paths.PathRefused as e:
        results = [("State home", (FAIL, str(e)))]
    else:
        results = [("WSL2 drives", check_wsl_drive(root))]
        if results[0][1][0] == OK:
            results.append(("Locking", check_locking(root)))
    rows = (("Heartbeats", check_heartbeats), ("Answer timeout", check_answer_timeout),
            ("Git", check_git), ("Fetch", check_fetch), ("Conductor", check_conductor),
            ("State schema", check_state_schema), ("Commit hooks", check_commit_hooks),
            ("Permission mode", check_permission_mode), ("Transcript", check_transcript_schema),
            ("Prices", check_prices), ("Profiles", check_profiles), ("Hook errors", check_errors))
    results = [("Python", check_python()), ("Plugin", check_plugin(environ=environ))] + \
        [(name, fn(environ)) for name, fn in rows[:8]] + \
        [("Footprint", check_footprint(environ, rebaseline=rebaseline)), ("Fixtures", check_fixtures())] + \
        [(name, fn(environ)) for name, fn in rows[8:]] + results
    worst = OK
    for name, (status, text) in results:
        out.write("%-4s  %-15s %s\n" % (status, name, text))
        if status == FAIL or (status == WARN and worst == OK):
            worst = status
    return 1 if worst == FAIL else 0
