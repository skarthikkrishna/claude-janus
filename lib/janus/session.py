"""Binding, leases, detach, liveness, actors (spec 3, 4.3, 5.5, 16.1).

A lease file under $CLAUDE_PLUGIN_DATA/sessions/ makes a session bound. It is
`active` or `detached`; a detached lease is still bound and denies everything
until /janus is typed. SessionEnd never releases a lease, so a resumed session
id is still bound. Lease writes happen under one lock per plugin-data dir.
"""
import json
import os
import re
import time

from janus import __version__, hostos, ledger, machine, paths, store

STALE_S = 15 * 60  # spec 3 "live agent" and 16.1 lease transfer
# "/janus" as typed; "/janus:janus" if the plugin-namespaced form arrives
JANUS_LINE = re.compile(r"^\s*/janus(?::janus)?(?:\s+(.*))?\s*$", re.S)
ENV_WORKSPACE = "JANUS_WORKSPACE"
DEFAULT_WORKSPACE = "default"


# --- workspace --------------------------------------------------------------------

def workspace_name(environ):
    """$JANUS_WORKSPACE, else the only workspace under the janus root, else 'default'."""
    name = environ.get(ENV_WORKSPACE)
    if name:
        return paths.check_name("workspace", name)
    root = paths.janus_root(environ)
    try:
        found = sorted(p.name for p in root.iterdir()
                       if (p / "workspace.json").is_file() and paths.NAME.match(p.name))
    except OSError:
        found = []
    return found[0] if len(found) == 1 else DEFAULT_WORKSPACE


def open_features(home):
    """[(slug, state)] of features whose stage is not terminal, newest ledger first."""
    fdir = home.path / "features"
    out = []
    try:
        dirs = [p for p in fdir.iterdir() if p.is_dir() and paths.NAME.match(p.name)]
    except OSError:
        return []
    for d in sorted(dirs, key=lambda p: _mtime(p / "ledger.jsonl"), reverse=True):
        st = machine.feature_ledger(home, d.name).view().state
        if st["feature"] is not None and st["stage"] not in machine.TERMINAL:
            out.append((d.name, st))
    return out


def cleanable(home, slug):
    """A done feature whose work tree `janus clean` has not removed yet. It is not
    open, so only `/janus <slug>` binds to it (found by the P1-24 live run: once the
    session had moved on, nothing could bind it and its work tree stayed)."""
    if not paths.NAME.match(slug) or not home.feature(slug).ledger.exists():
        return False
    st = machine.feature_ledger(home, slug).view().state
    return st["feature"] is not None and st["stage"] == "done" and not st["cleaned"] \
        and bool(st.get("bases"))


def _mtime(p):
    try:
        return os.stat(p).st_mtime
    except OSError:
        return 0.0


# --- leases ---------------------------------------------------------------------

def read_lease(pd, sid):
    try:
        return store.read_json(pd.lease(sid), "lease")
    except (store.StoreError, ValueError):
        return None


def write_lease(pd, sid, **fields):
    doc = {"workspace": None, "feature": None, "operator": "local", "state": "active",
           "transferable": False, "plugin_version": __version__, "bound_at": time.time()}
    doc.update(fields)
    return store.write_json(pd.lease(sid), "lease", doc)


def update_lease(environ, sid, lease, **fields):
    """Change fields of a session's lease under the lease lock; `lease` is what the
    caller last read, used if the file is gone."""
    pd = paths.plugin_data(environ)
    with lease_lock(pd):
        write_lease(pd, sid, **dict(read_lease(pd, sid) or lease, **fields))


def leases(pd):
    d = pd.path / "sessions"
    out = {}
    for p in sorted(d.glob("*.json")) if d.is_dir() else ():
        lease = read_lease(pd, p.stem)
        if lease:
            out[p.stem] = lease
    return out


def lease_lock(pd):
    p = pd.path / "sessions" / ".lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    return hostos.lock(p, timeout=5)


# --- liveness -------------------------------------------------------------------

def last_heartbeat(pd, sid):
    d = pd.path / "heartbeat" / sid
    try:
        return max((f.stat().st_mtime for f in d.iterdir()), default=0.0)
    except OSError:
        return 0.0


def open_agents(pd, sid):
    try:
        with open(pd.agents(sid), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def agent_started(pd, sid, agent_id, agent_type):
    with hostos.lock(_agents_lock(pd, sid), timeout=5):
        agents = open_agents(pd, sid)
        agents[agent_id] = {"type": agent_type, "at": time.time()}
        store.write_text(pd.agents(sid), json.dumps(agents), durable=False)


def agent_stopped(pd, sid, agent_id):
    with hostos.lock(_agents_lock(pd, sid), timeout=5):
        agents = open_agents(pd, sid)
        if agents.pop(agent_id, None) is not None:
            store.write_text(pd.agents(sid), json.dumps(agents), durable=False)


def _agents_lock(pd, sid):
    p = pd.agents(sid).with_suffix(".lock")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def is_live(pd, sid, now=None):
    """A session is live while any of its hook heartbeats is younger than 15
    minutes. bind() also keeps a lease whose session has an open agent (16.1)."""
    now = time.time() if now is None else now
    age = now - last_heartbeat(pd, sid)
    return age < STALE_S


# --- binding --------------------------------------------------------------------

class Bound:
    """What bind() decided, for the handler to render."""

    def __init__(self, lease, message, *, feature=None, state=None):
        self.lease, self.message, self.feature, self.state = lease, message, feature, state


def parse_janus(prompt):
    """'/janus [text]' -> text ('' for bare /janus); None if not a /janus line."""
    m = JANUS_LINE.match(prompt or "")
    if not m:
        return None
    return (m.group(1) or "").strip()


def bind(environ, sid, text, *, cwd=None, now=None):
    """Bind `sid` on a /janus line (spec 16.1). Returns Bound."""
    pd = paths.plugin_data(environ)
    ws = workspace_name(environ)
    home = paths.state_home(ws, environ)
    with lease_lock(pd):
        mine = read_lease(pd, sid)
        if not home.workspace_json.exists():
            keep = (mine or {}).get("intake") if mine and mine.get("home") == str(home.path) else None
            lease = write_lease(pd, sid, home=str(home.path), workspace=ws, feature=None,
                                intake=text or keep)
            from janus import intake, workspace
            if cwd and not workspace.draft_path(home).exists():
                # local refs only: no network inside UserPromptSubmit (7.1); a default
                # branch they cannot give is read by `janus prepare`
                workspace.start_registration(
                    home, [cwd, os.path.dirname(os.path.realpath(cwd))], network=False)
            found = workspace.load_draft(home)["detected"]
            intake.ensure_register_card(home, sid)
            names = ", ".join(r["id"] for r in found) or "none found"
            return Bound(lease, "no workspace yet: registration starts (workspace %s; "
                                "repositories: %s)" % (ws, names))
        features = open_features(home)
        slug = None
        first = text.split()[0] if text else ""
        if first == "new":
            features = []
            text = text[len("new"):].strip()
        elif first in dict(features):
            slug, text = first, text[len(first):].strip()
        elif first and cleanable(home, first):  # named: a done feature, to clean it
            slug, text = first, text[len(first):].strip()
        elif len(features) == 1:
            slug = features[0][0]
        elif len(features) > 1 and not text:  # 16.1: a choosing card, four most recent
            names = [s for s, _ in features[:CHOOSE_MAX]]
            lease = write_lease(pd, sid, home=str(home.path), workspace=ws, feature=None)
            from janus import cards
            more = len(features) - len(names)
            try:
                cards.issue_generic(home, CHOOSE_GATE, "confirm", names, {
                    "session": sid, "text": "Several features are open. Which one should this "
                    "session work on?%s" % (" %d older ones: type /janus <slug>." % more
                                            if more else "")}, session=sid)
            except machine.Refused:
                pass  # a choosing card is already pending
            return Bound(lease, "several open features (%s): a card asks which one; or type "
                                "/janus <slug>" % ", ".join(names))
        if slug is None:
            lease = write_lease(pd, sid, home=str(home.path), workspace=ws, feature=None)
            if text:
                from janus import intake
                intake.issue_intake(environ, home, text, sid)
            return Bound(lease, "no open feature: intake staged" if text else
                         "no open feature: type /janus <what to change>")
        holder = _holder(pd, home, slug, exclude=sid)
        if holder:
            hsid, hlease = holder
            if hlease.get("transferable") or not (is_live(pd, hsid, now) or open_agents(pd, hsid)):
                write_lease(pd, hsid, **dict(hlease, state="detached"))
                _record(home, slug, sid, "lease_transferred", {"from": hsid})
            else:  # 16.1: a live holder: the operator decides on a takeover card, here
                lease = write_lease(pd, sid, home=str(home.path), workspace=ws, feature=None,
                                    takeover=slug, held_by=hsid)
                from janus import cards
                try:
                    cards.issue_generic(home, TAKEOVER_GATE, "confirm", TAKEOVER_LABELS, {
                        "slug": slug, "from": hsid, "session": sid,
                        "text": "Feature %s is held by another live session. Take it over? The "
                                "other session will then refuse everything until it types "
                                "/janus again." % slug}, session=sid)
                except machine.Refused:
                    pass  # a takeover card is already pending
                return Bound(lease, "feature %s is held by another live session; a takeover "
                             "card asks whether to move it here" % slug)
        lease = write_lease(pd, sid, home=str(home.path), workspace=ws, feature=slug, state="active")
        if not (mine and mine.get("feature") == slug and mine.get("state") == "active"):
            _record(home, slug, sid, "bound", {})
        state = machine.feature_ledger(home, slug).view().state
    from janus import fetch  # binding starts background fetches (16.1, 13.5); never waits
    fetch.start_all(home, ws, [state["repo"]] if state.get("repo") else [], environ=environ)
    return Bound(lease, "bound to %s" % slug, feature=slug, state=state)


TAKEOVER_GATE, TAKEOVER_LABELS = "takeover", ("Take over", "Not now")
CHOOSE_GATE, CHOOSE_MAX = "choose", 4


def choose(environ, home, lease, option, answers, sid, rec):
    """The choosing card's answer (16.1): bind this session to the chosen feature, as
    `/janus <slug>` would (a live holder still gets its takeover card)."""
    if (rec.get("detail") or {}).get("session") != sid:
        return "this card belongs to the session that asked"
    return bind(environ, sid, option).message


def take_over(environ, home, lease, option, answers, sid, rec):
    """The takeover card's answer (16.1): the old lease is detached and denies
    everything; this session holds the feature."""
    d = rec.get("detail") or {}
    if d.get("session") != sid:
        return "this card belongs to the session that asked for the feature"
    pd = paths.plugin_data(environ)
    if option != TAKEOVER_LABELS[0]:
        return "the feature stays with the other session"
    slug = d.get("slug")
    with lease_lock(pd):
        old = read_lease(pd, d.get("from"))
        if old and old.get("feature") == slug:
            write_lease(pd, d["from"], **dict(old, state="detached"))
        write_lease(pd, sid, **{k: v for k, v in dict(lease, feature=slug, state="active").items()
                                if k not in ("takeover", "held_by")})
    _record(home, slug, sid, "lease_transferred", {"from": d.get("from"), "takeover": True})
    return "feature %s is bound here; the other session is detached" % slug


def _holder(pd, home, slug, *, exclude):
    """Another active lease on the same feature of the same state home. Leases from
    different janus roots share one plugin-data dir, so the home path is compared,
    not only the workspace name (found by live tracer one)."""
    for s, lease in leases(pd).items():
        if s != exclude and lease.get("home") == str(home.path) \
                and lease.get("feature") == slug and lease.get("state") == "active":
            return s, lease
    return None


def _record(home, slug, sid, ev, data):
    machine.feature_ledger(home, slug, session=sid).transact(
        lambda st: ledger.event(ev, data))


def bound_feature(environ, lease, sid):
    """(home, ledger, folded state) of the lease's feature, as the main session acts on
    it; (None, None, None) when no feature is bound."""
    if not lease.get("feature"):
        return None, None, None
    home = home_of(lease, environ)
    L = machine.feature_ledger(home, lease["feature"], session=sid, actor="main")
    return home, L, L.view().state


def home_of(lease, environ):
    """The state home a lease was bound in (its recorded path; older leases: by name)."""
    if lease.get("home"):
        return paths.StateHome(lease["home"])
    return paths.state_home(lease["workspace"], environ)


def summary(environ, lease, limit=3000):
    """Rehydration text for SessionStart on a resumed, bound session (spec 7.2)."""
    ws, slug = lease.get("workspace"), lease.get("feature")
    if lease.get("state") == "detached":
        text = "janus: this session's lease is detached; type /janus to re-bind."
    elif not slug:
        text = "janus: bound to workspace %s, no feature yet." % ws
    else:
        st = machine.feature_ledger(home_of(lease, environ), slug).view().state
        text = rehydrate(st)
    return text[:limit]


def rehydrate(st, limit=3000):
    """4.12: what a new session needs, from the ledger alone (no model writes a
    handoff): the feature, where it stands, what was decided, the one next action."""
    a = machine.next_action(st)
    lines = ["janus: feature %s (%s, %s preset), stage %s%s." % (
        st.get("slug"), st.get("size"), st.get("preset"), st.get("stage"),
        " (parked: %s)" % st["park"]["reason"] if st.get("park") else "")]
    if machine.is_feature(st):
        g = st.get("grant") or {}
        lines.append("Slice %s of %s; grant %s; tasks done: %s; current task: %s." % (
            st.get("slice"), max(st.get("slices") or [st.get("slice") or 0]),
            g.get("kind") or "none", ", ".join(st.get("tasks_done") or []) or "none",
            (st.get("task") or {}).get("id") or "none"))
    rulings = [r for r in st.get("rulings") or [] if not r.get("undone") and not r.get("superseded_by")]
    if rulings:
        lines.append("Decided: " + "; ".join("%s=%s" % (r.get("topic"), r.get("answer"))
                                              for r in rulings[-12:]) + ".")
    lines.append("Do what `janus next %s` prints; now: %s." % (st.get("slug"), a.text))
    return "\n".join(lines)[:limit]


# --- the state-home rule ---------------------------------------------------------

DOT_JANUS = re.compile(r"\.janus(?![A-Za-z0-9_-])")
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
               "NotebookEdit": "notebook_path"}


def touches_state_home(environ, payload):
    """True if a tool call would write under the janus root (spec 4.3, 7.2)."""
    tool, ti = payload.get("tool_name"), payload.get("tool_input") or {}
    root = paths.janus_root(environ)
    if tool in WRITE_TOOLS:
        target = ti.get(WRITE_TOOLS[tool])
        if not isinstance(target, str) or not target:
            return False
        if not os.path.isabs(target):
            target = os.path.join(payload.get("cwd") or "/", target)
        return paths.is_within(target, root)
    if tool == "Bash":
        cmd = ti.get("command") or ""
        from janus import requests
        if requests.words(cmd) is not None:
            return False
        return os.fspath(root) in cmd or "JANUS_HOME" in cmd or DOT_JANUS.search(cmd) \
            or os.fspath(root).replace(os.path.expanduser("~"), "~", 1) in cmd
    return False
