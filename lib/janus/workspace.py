"""The minimal workspace (spec 5.1, 7.5, 17.1): scan, detection, the registration
draft with staged `set` values, and the committed workspace.json plus its
machine-local file. The `register` card itself lands with P1-20.

The draft lives in local/register/draft.json (untracked). Detected values and
the operator's staged values are kept apart, so a `set` always wins and is shown
back as the operator's.
"""
import json
import os
import re

from janus import gitx, paths, store

ROLES = ("service", "library", "infra", "contract")
FIELDS = ("path", "remote", "base", "branch_pattern", "role", "consumers", "tests")
DEFAULT_PATTERN = "feature/{slug}"
LS_REMOTE_TIMEOUT = 10


class SetRefused(ValueError):
    """A staged value that cannot be accepted; the message says why."""


# --- scanning and detection ------------------------------------------------------

def scan(dirs, *, exclude=()):
    """Main checkouts at each dir or directly below it (linked worktrees, whose
    .git is a file, are skipped). Real paths, de-duplicated, in a stable order."""
    seen, out = set(), []
    for d in dirs:
        d = os.path.realpath(d)
        try:
            children = sorted(os.path.join(d, c) for c in os.listdir(d))
        except OSError:
            continue
        for cand in [d] + children:
            if os.path.isdir(os.path.join(cand, ".git")) and cand not in seen \
                    and not any(paths.is_within(cand, x) for x in exclude):
                seen.add(cand)
                out.append(cand)
    return out


def normalise_remote(url):
    """'git@github.com:Acme/x.git' and 'https://u@github.com/Acme/x' -> 'github.com/Acme/x'.
    Local paths become real paths. Hosts lower-cased; paths keep their case."""
    if not url:
        return None
    u = url.strip()
    m = re.match(r"^[a-z][a-z0-9+.-]*://(?:[^@/]*@)?([^/:]+)(?::\d+)?/(.*)$", u, re.I)
    if m:
        host, path = m.group(1).lower(), m.group(2)
    else:
        m = re.match(r"^(?:[^@/]+@)?([^/:]+):(?!/)(.*)$", u)  # scp-like
        if m and not os.path.isabs(u):
            host, path = m.group(1).lower(), m.group(2)
        else:
            return os.path.realpath(os.path.expanduser(u[7:] if u.startswith("file://") else u))
    path = path.rstrip("/")
    if path.endswith(".git"):
        path = path[:-4]
    return host + "/" + path


def repo_id(path, taken=()):
    base = re.sub(r"[^a-z0-9._-]+", "-", os.path.basename(path).lower()).strip("-._") or "repo"
    base = base[:60]
    rid, n = base, 2
    while rid in taken:
        rid, n = "%s-%d" % (base, n), n + 1
    return rid


def tracked(path):
    """Paths in HEAD's tree (registration reads the commit, not the working tree)."""
    try:
        return gitx.run(["ls-tree", "-r", "--name-only", "HEAD"], path).splitlines()
    except gitx.GitError:
        return []


OPENAPI_NAME = re.compile(r"(^|/)(openapi|asyncapi|swagger)[^/]*\.(ya?ml|json)$", re.I)


def guess_role(path, files=None):
    """service | library | infra | contract, from what HEAD tracks (5.1). A guess: the
    register card shows it and `set role:` corrects it."""
    files = tracked(path) if files is None else files
    top = {f.split("/", 1)[0] for f in files}
    if any(f.endswith(".tf") for f in files):
        return "infra"
    code = [f for f in files if f.endswith((".java", ".kt", ".py", ".ts", ".js", ".go", ".rs"))]
    contract_files = [f for f in files if f.endswith(".proto") or OPENAPI_NAME.search(f)]
    if contract_files and len(code) <= len(contract_files):
        return "contract"
    if top & {"Dockerfile", "compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml"}:
        return "service"
    if top & {"pom.xml", "pyproject.toml", "setup.py", "package.json", "build.gradle",
              "build.gradle.kts", "Cargo.toml"}:
        try:
            with open(os.path.join(path, "package.json"), encoding="utf-8") as f:
                if json.load(f).get("private"):
                    return "service"
        except (OSError, ValueError):
            pass
        return "library"
    return "service"


TEST_DIRS = ("src/test", "tests", "test", "__tests__", "spec", "src/tests")


def test_roots(files):
    """Directory prefixes that hold tests (5.1 `test_roots`): the common layouts, at
    the top or one level down (Gradle and npm sub-projects)."""
    roots = set()
    for f in files:
        parts = f.split("/")
        for depth in (0, 1, 2):
            for t in TEST_DIRS:
                tp = t.split("/")
                if parts[depth:depth + len(tp)] == tp and len(parts) > depth + len(tp):
                    roots.add("/".join(parts[:depth + len(tp)]) + "/")
    # a root inside another root is redundant
    return sorted(r for r in roots if not any(r != o and r.startswith(o) for o in roots))


def operator_list(path):
    """An operator's list of repository paths, one per line; `#` starts a comment;
    relative paths are relative to the list file."""
    base = os.path.dirname(os.path.abspath(path))
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(os.path.normpath(os.path.join(base, os.path.expanduser(line))))
    return out


def editor_workspace(path):
    """Folders of an editor workspace file (`*.code-workspace`: JSON with comments
    allowed by the editor, so line comments are stripped first)."""
    base = os.path.dirname(os.path.abspath(path))
    with open(path, encoding="utf-8") as f:
        text = re.sub(r"(?m)^\s*//.*$", "", f.read())
    doc = json.loads(re.sub(r",\s*([}\]])", r"\1", text))  # trailing commas, as the editor allows
    return [os.path.normpath(os.path.join(base, os.path.expanduser(x["path"])))
            for x in doc.get("folders") or [] if isinstance(x, dict) and x.get("path")]


def sources(dirs):
    """Expand registration inputs: a directory is scanned; a `*.code-workspace` file or
    a `.txt` list names repositories directly; a scanned directory's own workspace
    files are read too."""
    out = []
    for d in dirs:
        if os.path.isfile(d):
            out += editor_workspace(d) if d.endswith(".code-workspace") else operator_list(d)
            continue
        out.append(d)
        try:
            for n in sorted(os.listdir(d)):
                if n.endswith(".code-workspace"):
                    out += editor_workspace(os.path.join(d, n))
        except (OSError, ValueError):
            continue
    return out


def remotes(path):
    return [r for r in gitx.run(["remote"], path).split() if r]


def default_branch(path, remote, *, network=True):
    """refs/remotes/<remote>/HEAD, then `ls-remote --symref <remote> HEAD` (spec 3
    point 3: once, at registration), else None."""
    head = gitx.run(["symbolic-ref", "--quiet", "refs/remotes/%s/HEAD" % remote], path,
                    check=False).strip()
    prefix = "refs/remotes/%s/" % remote
    if head.startswith(prefix):
        return head[len(prefix):]
    if not network:
        return None
    try:
        out = gitx.run(["ls-remote", "--symref", remote, "HEAD"], path, timeout=LS_REMOTE_TIMEOUT)
    except gitx.GitError:
        return None
    for line in out.splitlines():
        m = re.match(r"^ref:\s+refs/heads/(\S+)\s+HEAD$", line)
        if m:
            return m.group(1)
    return None


def detect(path, taken=(), *, network=True):
    rs = remotes(path)
    remote = "origin" if "origin" in rs else (rs[0] if len(rs) == 1 else None)
    url = gitx.config_get(path, "remote.%s.url" % remote) if remote else None
    files = tracked(path)
    return {"id": repo_id(path, taken), "path": os.path.realpath(path),
            "remote_name": remote, "remotes": rs,
            "remote": normalise_remote(url) if url else None,
            "default_branch": default_branch(path, remote, network=network) if remote else None,
            "role": guess_role(path, files), "test_roots": test_roots(files),
            "branch_pattern": DEFAULT_PATTERN}


# --- the draft --------------------------------------------------------------------

def draft_path(home):
    return home.local("register") / "draft.json"


def start_registration(home, dirs, *, network=True):
    """Scan and write a fresh draft. Called by the binding hook (16.1)."""
    found, taken = [], set()
    for p in scan(sources(dirs), exclude=[home.path.parent]):
        d = detect(p, taken, network=network)
        taken.add(d["id"])
        found.append(d)
    draft = {"schema": 1, "detected": found, "set": {}}
    save_draft(home, draft)
    return draft


def resolve_defaults(home):
    """Fill default branches the local refs could not give, with `ls-remote --symref`.
    Network: call only from a request verb under the long Bash hook entry (7.1)."""
    draft = load_draft(home)
    for d in draft["detected"]:
        if d["remote_name"] and not d["default_branch"]:
            d["default_branch"] = default_branch(d["path"], d["remote_name"], network=True)
    save_draft(home, draft)
    return draft


def load_draft(home):
    return store.read_json(draft_path(home)) or {"schema": 1, "detected": [], "set": {}}


def save_draft(home, draft):
    store.write_text(draft_path(home), store.dumps(draft))


def effective(draft):
    """Detected values overlaid by staged ones, with what is still needed."""
    out = []
    for d in draft["detected"]:
        r = dict(d)
        for field, value in (draft["set"].get(d["id"]) or {}).items():
            r[{"base": "default_branch", "remote": "remote_name"}.get(field, field)] = value
        if r["remote_name"] and r["remote_name"] != d["remote_name"]:
            url = gitx.config_get(r["path"], "remote.%s.url" % r["remote_name"])
            r["remote"] = normalise_remote(url)
        needs = []
        if r["remotes"] and not r["remote_name"]:
            needs.append("remote")
        if not r["default_branch"]:
            needs.append("base")
        r["needs"] = needs
        r["set_fields"] = sorted((draft["set"].get(d["id"]) or {}).keys())
        out.append(r)
    return out


FREE_TEXT = ("message", "note", "recipe", "discovery")  # whole value, never `<repo> <value>`


def parse_set(text):
    """'set base: main' or 'set base: api main' -> (field, repo or None, value)."""
    m = re.match(r"^\s*set\s+([a-z_]+):\s*(.+?)\s*$", text or "", re.S)
    if not m:
        return None
    field = {"pattern": "branch_pattern", "branch": "branch_pattern"}.get(m.group(1), m.group(1))
    words = m.group(2).split()
    if len(words) == 2 and field not in FREE_TEXT:
        return field, words[0], words[1]
    return field, None, m.group(2)


def stage_set(home, field, value, repo=None, *, network=True):
    """Validate and stage one operator value into the draft (7.5)."""
    if field not in FIELDS:
        raise SetRefused("unknown field %r; one of: %s" % (field, ", ".join(FIELDS)))
    draft = load_draft(home)
    if field == "path":
        p = os.path.realpath(os.path.expanduser(value))
        if not os.path.isdir(os.path.join(p, ".git")):
            raise SetRefused("%s is not a repository's main checkout" % value)
        rows = [d for d in draft["detected"] if d["path"] == p]
        if not rows:
            draft["detected"].append(detect(p, {d["id"] for d in draft["detected"]},
                                            network=network))
        save_draft(home, draft)
        return draft
    target = _target(draft, repo, field)
    if field == "remote":
        if value not in target["remotes"]:
            raise SetRefused("%s has no remote %r (it has: %s)"
                             % (target["id"], value, ", ".join(target["remotes"]) or "none"))
    elif field == "base":
        if not re.match(r"^[A-Za-z0-9._/-]+$", value) or not gitx.ok(
                ["check-ref-format", "--branch", value], target["path"]):
            raise SetRefused("%r is not a branch name" % value)
        remote = (draft["set"].get(target["id"]) or {}).get("remote") or target["remote_name"]
        ref = ("refs/remotes/%s/%s" % (remote, value)) if remote else ("refs/heads/%s" % value)
        if gitx.rev(target["path"], ref) is None:
            raise SetRefused("%s has no %s" % (target["id"], ref))
    elif field == "branch_pattern":
        base = (draft["set"].get(target["id"]) or {}).get("base") or target["default_branch"]
        check_pattern(value, base, target["path"])
    elif field == "role" and value not in ROLES:
        raise SetRefused("role must be one of: %s" % ", ".join(ROLES))
    elif field == "consumers" and value not in ("external", "internal"):
        raise SetRefused("consumers must be external (outside the workspace) or internal")
    elif field == "tests":  # comma-separated test roots, relative paths
        roots = [v.strip().rstrip("/") + "/" for v in value.split(",") if v.strip()]
        if not roots or any(r.startswith("/") or ".." in r.split("/") for r in roots):
            raise SetRefused("tests takes relative directory paths, comma-separated")
        value = roots
    draft["set"].setdefault(target["id"], {})[field] = value
    save_draft(home, draft)
    return draft


def _target(draft, repo, field):
    rows = draft["detected"]
    if repo is not None:
        rows = [d for d in rows if d["id"] == repo]
        if not rows:
            raise SetRefused("no repo %r in the draft" % repo)
    elif len(rows) != 1:
        needing = [r for r in effective(draft) if field in ("base", "remote") and field in r["needs"]]
        if len(needing) == 1:
            return next(d for d in draft["detected"] if d["id"] == needing[0]["id"])
        raise SetRefused("name the repo: set %s: <repo> <value>" % field)
    return rows[0]


def check_pattern(pattern, default, path):
    """17.1: a branch pattern must contain {slug} and a fixed part, so no slug can
    make it the default branch's name, and must give a valid branch name."""
    if "{slug}" not in pattern or pattern.count("{slug}") != 1:
        raise SetRefused("a branch pattern needs exactly one {slug}")
    if pattern == "{slug}":
        raise SetRefused("pattern {slug} could name the default branch; add a prefix, "
                         "for example feature/{slug}")
    pre, post = pattern.split("{slug}")
    if default and default.startswith(pre) and default.endswith(post) \
            and len(default) > len(pre) + len(post):
        raise SetRefused("pattern %s could produce %s, the default branch" % (pattern, default))
    if not gitx.ok(["check-ref-format", "--branch", pattern.replace("{slug}", "sample-slug")], path):
        raise SetRefused("pattern %s does not give a valid branch name" % pattern)


# --- the committed workspace ------------------------------------------------------

def commit(home, draft=None, name=None):
    """Write workspace.json and workspace.local.json from the draft. Refuses while
    any repo still needs a value (the register card shows what)."""
    draft = load_draft(home) if draft is None else draft
    repos = effective(draft)
    if not repos:
        raise SetRefused("no repositories found; stage one with set path: <dir>")
    blocked = ["%s needs %s" % (r["id"], " and ".join("set " + n + ":" for n in r["needs"]))
               for r in repos if r["needs"]]
    if blocked:
        raise SetRefused("; ".join(blocked))
    ws = {"name": name or home.path.name, "repos": [{
        "id": r["id"], "remote": r["remote"], "remote_name": r["remote_name"],
        "default_branch": r["default_branch"], "role": r["role"],
        "external_consumers": r.get("consumers") == "external",
        "branch_pattern": r["branch_pattern"], "test_roots": list(r.get("tests") or r.get("test_roots") or []),
        "fetch": {"enabled": r["remote_name"] is not None}} for r in repos],
        "fetch": {"min_interval_s": 600, "max_age_s": 86400, "timeout_s": 30},
        "conductor": {"model": "opus", "effort": "medium", "enforce": False},
        "budget": {"monthly_usd": 2000, "share": 1.0}}
    home.ensure()
    store.write_json(home.workspace_json, "workspace", ws)
    store.write_json(home.workspace_local_json, "workspace_local",
                     {"repos": {r["id"]: {"path": r["path"]} for r in repos}})
    return ws


def branch_pattern(r):
    return (r or {}).get("branch_pattern") or DEFAULT_PATTERN


def branch_name(r, slug):
    """The feature branch for a repo record (17.1): its pattern with the slug."""
    return branch_pattern(r).replace("{slug}", slug)


def base_ref(repo):
    """Derived, never stored (5.1)."""
    if repo.get("remote_name"):
        return "refs/remotes/%s/%s" % (repo["remote_name"], repo["default_branch"])
    return "refs/heads/%s" % repo["default_branch"]


def read(home):
    """workspace.json as a dict; empty before registration."""
    return store.read_json(home.workspace_json, "workspace") or {}


def repo(home, repo_id):
    """The registered repo's record, or None."""
    return next((r for r in read(home).get("repos", []) if r["id"] == repo_id), None)


def declared_test_roots(home, repo_id):
    """The repo's declared test directories; empty means the usual names are used."""
    return (repo(home, repo_id) or {}).get("test_roots") or []


def need(home, repo_id):
    """The registered repo's record; KeyError if it is not registered."""
    r = repo(home, repo_id)
    if r is None:
        raise KeyError(repo_id)
    return r


def repo_paths(home):
    """{repo id: path on this machine} from workspace.local.json."""
    local = (store.read_json(home.workspace_local_json, "workspace_local") or {}).get("repos", {})
    return {rid: v.get("path") for rid, v in local.items() if isinstance(v, dict)}


def located(home, repo_id):
    """(record or None, path on this machine or None) for one repo."""
    return repo(home, repo_id), repo_paths(home).get(repo_id)


def repo_status(home):
    """{id: 'ok' | 'missing'}: the disk wins (5.1). Missing when the recorded path
    holds no repository, or one whose normalised remote no longer matches."""
    local = repo_paths(home)
    out = {}
    for r in read(home).get("repos", []):
        p = local.get(r["id"])
        if not p or not os.path.isdir(os.path.join(p, ".git")):
            out[r["id"]] = "missing"
            continue
        if r.get("remote_name"):
            url = gitx.config_get(p, "remote.%s.url" % r["remote_name"])
            if normalise_remote(url) != r.get("remote"):
                out[r["id"]] = "missing"
                continue
        out[r["id"]] = "ok"
    return out
