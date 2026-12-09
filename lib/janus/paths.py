"""State-root resolver (spec 4, 5, 4.16): the only place a state path is built.

The janus root is $JANUS_HOME, else ~/.janus; a workspace's state home is
<root>/<workspace>. Paths are real paths; comparison follows git's
core.ignorecase, so case-insensitive file systems and macOS's /var symlink behave.
"""
import hashlib
import os
import re
from pathlib import Path

from janus import hostos, store

ENV_HOME = "JANUS_HOME"
ENV_PLUGIN_DATA = "CLAUDE_PLUGIN_DATA"
DEFAULT_DIR = ".janus"
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
GITIGNORE_LINES = ("wt/", "local/", "objects/")


class PathRefused(Exception):
    """A state path that janus will not use; the message says why."""


def real(p):
    return Path(os.path.realpath(os.path.expanduser(os.fspath(p))))


def _key(p, ignorecase):
    s = os.path.normcase(os.fspath(real(p)))
    return s.casefold() if ignorecase else s


def same_path(a, b, *, ignorecase=False):
    return _key(a, ignorecase) == _key(b, ignorecase)


def is_within(path, root, *, ignorecase=False):
    """True if `path` is `root` or below it, after resolving both."""
    p, r = _key(path, ignorecase), _key(root, ignorecase)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def check_name(kind, name):
    if not isinstance(name, str) or not NAME.match(name) or name in (".", ".."):
        raise PathRefused(f"{kind} name {name!r}: use lower-case letters, digits, '.', '_', '-'")
    return name


def janus_root(environ=None):
    environ = os.environ if environ is None else environ
    raw = environ.get(ENV_HOME)
    if not raw:
        return real(Path.home() / DEFAULT_DIR)
    if not os.path.isabs(os.path.expanduser(raw)):
        raise PathRefused(f"{ENV_HOME} must be an absolute path, got {raw!r}")
    return real(raw)


def request_out(environ, verb, args):
    """Where PreToolUse leaves a request verb's output for the CLI to print (D5).
    Under the janus root, not a workspace: the CLI cannot learn its caller's lease."""
    key = hashlib.sha256(("\0".join([verb] + list(args))).encode("utf-8")).hexdigest()[:20]
    return janus_root(environ) / "out" / ("{}.{}.txt".format(check_name("verb", verb), key))


def refuse_windows_drive(path, *, wsl=None):
    """On WSL2 a state home on a mounted Windows drive is refused (spec 18, 19 row 0.14)."""
    wsl = hostos.is_wsl() if wsl is None else wsl
    drive = hostos.windows_drive_mount(os.fspath(real(path)))
    if wsl and drive:
        raise PathRefused(
            "state home {} is on Windows drive {}: locking and atomic rename are not "
            "reliable there; set {} to a path in the Linux file system".format(
                    path, drive.upper() + ":", ENV_HOME))


def state_home(workspace, environ=None, *, wsl=None):
    home = StateHome(janus_root(environ) / check_name("workspace", workspace))
    refuse_windows_drive(home.path, wsl=wsl)
    return home


class StateHome:
    def __init__(self, path):
        self.path = real(path)

    def __repr__(self):
        return f"StateHome({os.fspath(self.path)!r})"

    # tracked state
    @property
    def workspace_json(self):
        return self.path / "workspace.json"

    @property
    def workspace_local_json(self):
        return self.path / "workspace.local.json"

    @property
    def gitignore(self):
        return self.path / ".gitignore"

    @property
    def graph(self):
        return self.path / "graph"

    @property
    def knowledge_dir(self):
        return self.path / "knowledge"

    def knowledge(self, repo):
        return self.knowledge_dir / check_name("repo", repo)

    def feature(self, slug):
        return FeaturePaths(self, check_name("feature", slug))

    def workspace_ledger(self):
        return WorkspaceLedgerPaths(self)

    @property
    def features_dir(self):
        return self.path / "features"

    def archived_feature(self, slug):
        return self.features_dir / ".archive" / check_name("feature", slug)

    @property
    def worktrees_dir(self):
        return self.path / "wt"

    def feature_worktrees(self, feature):
        return self.worktrees_dir / check_name("feature", feature)

    def worktree(self, feature, repo):
        return self.feature_worktrees(feature) / check_name("repo", repo)

    def objects(self, repo):
        return self.path / "objects" / check_name("repo", repo)

    # local/ : untracked
    def local(self, *parts):
        p = self.path / "local"
        for part in parts:
            p = p / check_name("local path part", part)
        return p

    def lock_file(self, name):
        return self.local("locks") / (check_name("lock", name) + ".lock")

    @property
    def snapshot_cache(self):
        return self.local() / "snapshot.json"

    def fetch_result(self, repo):
        return self.local("fetch") / (check_name("repo", repo) + ".json")

    def fetch_lock(self, repo):
        return self.local("fetch") / (check_name("repo", repo) + ".lock")

    def snapshot_index(self, feature, repo):
        """janus's own index for a feature's work tree snapshots (11)."""
        return self.local("snap") / ("{}-{}.index".format(check_name("feature", feature),
                                                   check_name("repo", repo)))

    @property
    def fetch_dir(self):
        return self.local("fetch")

    def fetch_requested(self, repo):
        return self.fetch_dir / (check_name("repo", repo) + ".requested")

    def fetch_start_lock(self, repo):
        return self.fetch_dir / (check_name("repo", repo) + ".start")

    @property
    def orders_dir(self):
        return self.local("orders")

    def order_file(self, token):
        return self.orders_dir / (check_name("token", token) + ".txt")

    def draft_dir(self, token):
        return self.local("drafts", token)

    def turns_file(self, token):
        return self.local("turns") / (check_name("token", token) + ".json")

    def release_baseline(self, token):
        return self.local("baselines") / (check_name("token", token) + ".json")

    def card_file(self, ledger_id, gate, epoch):
        return self.local("cards") / ("%s-%s-%d.json" % (check_name("ledger", ledger_id.strip("_")),
                                                       check_name("gate", gate), int(epoch)))

    def denials_file(self, session_id):
        return self.local("denials") / (check_session(session_id) + ".json")

    @property
    def torn_dir(self):
        return self.local("torn")

    @property
    def register_draft(self):
        return self.local("register") / "draft.json"

    def proposal(self, repo):
        return self.local("proposals") / (check_name("repo", repo) + ".json")

    def check_log(self, repo, check_id, started_ms):
        return self.local("logs") / ("%s-%s-%d.log" % (check_name("repo", repo),
                                                     check_name("check", check_id), int(started_ms)))

    @property
    def profiles_dir(self):
        return self.local("profiles")

    def profile(self, name):
        return self.profiles_dir / (check_name("profile", name) + ".json")

    def footprint_baseline(self, repo):
        return self.local("footprint") / (check_name("repo", repo) + ".json")

    def owned_paths(self, feature, repo):
        return self.local("owned") / ("{}-{}.json".format(check_name("feature", feature),
                                                    check_name("repo", repo)))

    def ratchet_baseline(self, feature, repo, check_id):
        return self.local("ratchet", feature, repo) / (check_name("check", check_id) + ".json")

    def approved_copy(self, feature, name):
        return self.local("approved", feature) / check_name("artifact", name)

    def ship_message(self, feature, repo):
        return self.local("ship", feature) / (check_name("repo", repo) + ".msg")

    def meter_month(self, yyyy_mm):
        if not re.match(r"^\d{4}-\d{2}$", yyyy_mm):
            raise PathRefused(f"meter month {yyyy_mm!r}")
        return self.local("meter") / (yyyy_mm + ".jsonl")

    def ensure(self):
        """Create the state home and, if it is a git repository, its .gitignore (spec 5)."""
        self.path.mkdir(parents=True, exist_ok=True)
        self.local("locks").mkdir(parents=True, exist_ok=True)
        if (self.path / ".git").exists() and not self.gitignore.exists():
            store.write_text(self.gitignore, "".join(l + "\n" for l in GITIGNORE_LINES))
        return self


class FeaturePaths:
    def __init__(self, home, slug):
        self.home, self.slug = home, slug
        self.dir = home.path / "features" / slug

    feature_json = property(lambda s: s.dir / "feature.json")
    spec = property(lambda s: s.dir / "spec.md")
    decisions = property(lambda s: s.dir / "decisions.jsonl")
    questions = property(lambda s: s.dir / "questions.jsonl")
    ledger = property(lambda s: s.dir / "ledger.jsonl")
    evidence = property(lambda s: s.dir / "evidence")
    tasks = property(lambda s: s.dir / "tasks.jsonl")
    slices = property(lambda s: s.dir / "slices.json")
    findings = property(lambda s: s.dir / "findings.json")

    @property
    def ledger_lock(self):
        return self.home.lock_file("ledger-" + self.slug)

    @property
    def snapshot_cache(self):
        return self.home.local("snapshots") / (self.slug + ".json")


class WorkspaceLedgerPaths(FeaturePaths):
    """The workspace's own ledger, for cards that come before any feature
    (register, intake). Its names cannot collide with a feature's."""

    def __init__(self, home):
        self.home, self.slug = home, "workspace"
        self.dir = home.path / "ledger"

    @property
    def ledger_lock(self):
        return self.home.lock_file("workspace-ledger")

    @property
    def snapshot_cache(self):
        return self.home.local("snapshots") / ".workspace.json"


class PluginData:
    """Machine-local files under $CLAUDE_PLUGIN_DATA (spec 5.5). Nothing durable."""

    def __init__(self, path):
        self.path = real(path)

    def lease(self, session_id):
        return self.path / "sessions" / (check_session(session_id) + ".json")

    def heartbeat(self, session_id, event):
        return self.path / "heartbeat" / check_session(session_id) / check_name("event", event.lower())

    def agents(self, session_id):
        return self.path / "agents" / (check_session(session_id) + ".json")

    @property
    def sessions_dir(self):
        return self.path / "sessions"

    @property
    def heartbeats_dir(self):
        return self.path / "heartbeat"

    @property
    def errors_log(self):
        return self.path / "errors.log"

    @property
    def transcripts_dir(self):
        return self.path / "transcripts"

    def transcript_note(self, session_id):
        return self.transcripts_dir / (check_session(session_id) + ".txt")

    def continue_file(self, session_id):
        return self.path / "continue" / (check_session(session_id) + ".json")

    def drift_mark(self, session_id):
        return self.path / "drift" / (check_session(session_id) + ".txt")

    def compacted_mark(self, session_id):
        return self.path / "compacted" / (check_session(session_id) + ".txt")


SESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


def check_session(session_id):
    if not isinstance(session_id, str) or not SESSION.match(session_id):
        raise PathRefused(f"session id {session_id!r}")
    return session_id


def plugin_data(environ=None):
    environ = os.environ if environ is None else environ
    raw = environ.get(ENV_PLUGIN_DATA)
    if not raw:
        raise PathRefused(f"{ENV_PLUGIN_DATA} is not set: not running under a hook")
    return PluginData(raw)
