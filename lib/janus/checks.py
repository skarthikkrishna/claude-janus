"""Checks (spec 12; P1-14).

A check is { id, repo, argv, timeout_s }: an argv list, never a shell string.
Placeholder elements "{slot}" are filled, one whole element each, from a task's
check_args, validated against [A-Za-z0-9_./:#-]+; unused slots are dropped and
surplus args refused.

Proposal from the repo's manifests -> staged in local/proposals/<repo>.json ->
shown on the setup card (its hash is the card's artifact) -> approved on
`Approve` only if the staged proposal still hashes to what the card showed ->
knowledge/<repo>/checks.json with a hash per check. A check whose definition no
longer matches its approved hash does not run.

Running: in the work tree, its own process group, through hostos.spawn; on
timeout a polite stop, then a hard kill after 5 s. Output to local/logs/, capped
at 2 MB; the caller records exit code, duration, tree hash and log hash.

A ratchet (spec 23.4) is a check whose exit code is not its verdict: the repo's own
linter, copy-paste detector or dead-code finder, which may already fail on code that
was there before. Its output lines, numbers aside, are findings; it passes when the
tree has none beyond the baseline taken on the pristine work tree.
"""
import collections
import hashlib
import json
import os
import re
import shlex
import shutil
import tempfile
import time
import tomllib

from janus import gitx, hostos, ledger, paths, store

SLOT = "{slot}"
SLOT_ARG = re.compile(r"^[A-Za-z0-9_./:#-]+$")
ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
DEFAULT_TIMEOUT_S = 180   # spec 19 row 0.7: hooks honoured 240 s; SubagentStop allows 240
MAX_TIMEOUT_S = 180
LOG_CAP = 2 * 1024 * 1024
GRACE_S = 5.0


class CheckError(ValueError):
    pass


def canonical(check):
    keep = {k: check[k] for k in ("id", "repo", "argv", "timeout_s")}
    if check.get("ratchet"):  # part of what was approved; absent, the hash is as it was
        keep["ratchet"] = True
    return json.dumps(keep, sort_keys=True, separators=(",", ":"))


def check_hash(check):
    return hashlib.sha256(canonical(check).encode("utf-8")).hexdigest()


def make(repo, cid, argv, timeout_s=DEFAULT_TIMEOUT_S, *, ratchet=False):
    if not ID.match(cid or ""):
        raise CheckError(f"check id {cid!r}: lower-case letters, digits, '-', '_'")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
        raise CheckError("argv must be a non-empty list of strings")
    if argv[0] == SLOT:
        raise CheckError("the program itself cannot be a slot")
    if not isinstance(timeout_s, int) or not 1 <= timeout_s <= MAX_TIMEOUT_S:
        raise CheckError(f"timeout_s must be 1 to {MAX_TIMEOUT_S}")
    out = {"id": cid, "repo": repo, "argv": list(argv), "timeout_s": timeout_s}
    return dict(out, ratchet=True) if ratchet else out


def fill(check, args):
    """argv with slots filled from check_args (8.3 / 12)."""
    args = list(args or [])
    for a in args:
        if not isinstance(a, str) or not SLOT_ARG.match(a):
            raise CheckError(f"check argument {a!r} is not allowed (only [A-Za-z0-9_./:#-])")
    slots = check["argv"].count(SLOT)
    if len(args) > slots:
        raise CheckError("check %s takes at most %d argument(s)" % (check["id"], slots))
    out, it = [], iter(args)
    for a in check["argv"]:
        if a == SLOT:
            nxt = next(it, None)
            if nxt is not None:
                out.append(nxt)
        else:
            out.append(a)
    return out


def display_argv(check, args=()):
    """argv for showing to a person or a model: slots filled from `args`, unfilled
    slots dropped (the literal placeholder confuses both)."""
    argv = check["argv"] if isinstance(check, dict) else list(check)
    out, it = [], iter(args or ())
    for a in argv:
        if a == SLOT:
            nxt = next(it, None)
            if nxt is not None:
                out.append(nxt)
        else:
            out.append(a)
    return out


def takes_args(check):
    argv = check["argv"] if isinstance(check, dict) else list(check)
    return SLOT in argv


# --- proposal from manifests (12) --------------------------------------------------

def propose(repo, path):
    """Checks a repo's manifests suggest; [] if none."""
    p = lambda *x: os.path.join(path, *x)
    out = []
    try:
        with open(p("package.json"), encoding="utf-8") as f:
            scripts = (json.load(f).get("scripts") or {})
        for name in ("test", "lint", "typecheck"):
            if name in scripts:
                argv = ["npm", "test"] if name == "test" else ["npm", "run", name]
                out.append(make(repo, name, argv + ([SLOT] if name == "test" else []),
                                ratchet=name == "lint"))  # a linter judges the diff, not the repo
    except (OSError, ValueError, AttributeError):
        pass
    if os.path.exists(p("mvnw")):
        out.append(make(repo, "test", ["./mvnw", "-q", "test", SLOT]))
    elif os.path.exists(p("pom.xml")):
        out.append(make(repo, "test", ["mvn", "-q", "test", SLOT]))
    if os.path.exists(p("gradlew")):
        out.append(make(repo, "test", ["./gradlew", "test", SLOT]))
    if os.path.exists(p("pytest.ini")) or _pyproject_has_pytest(p("pyproject.toml")):
        out.append(make(repo, "test", ["python3", "-m", "pytest", "-q", SLOT]))
    out += quality_tools(repo, path)
    seen, uniq = set(), []
    for c in out:  # one check per id: the first manifest wins
        if c["id"] not in seen:
            seen.add(c["id"])
            uniq.append(c)
    return uniq


DUPLICATION = "duplication"  # the id of a repo's own duplicate-code check
# (text that shows the tool is configured in a Maven build, check id, goals)
MAVEN_TOOLS = (("maven-pmd-plugin", DUPLICATION, ["pmd:cpd-check"]),
               ("maven-pmd-plugin", "pmd", ["pmd:check"]),
               ("maven-checkstyle-plugin", "checkstyle", ["checkstyle:check"]),
               ("spotbugs-maven-plugin", "spotbugs", ["compile", "spotbugs:check"]))
# (pattern for the plugin in a Gradle build, check id, task)
GRADLE_TOOLS = ((r"de\.aaschmid\.cpd", DUPLICATION, "cpdCheck"),
                (r"""(?:id\s*\(?\s*|apply\s+plugin:\s*)['"]pmd['"]|^\s*pmd\s*$""", "pmd", "pmdMain"),
                (r"""(?:id\s*\(?\s*|apply\s+plugin:\s*)['"]checkstyle['"]|^\s*checkstyle\s*$""",
                 "checkstyle", "checkstyleMain"),
                (r"com\.github\.spotbugs", "spotbugs", "spotbugsMain"))
SONAR = re.compile(r"sonar-maven-plugin|org\.sonarqube|sonarqube")


def _text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def quality_tools(repo, path):
    """Checks for the quality tools a repo has already configured: its own linters and
    duplicate-code detector are better judges of its code than anything built in (a
    token-based detector such as PMD's CPD sees a copy whose names were changed). Only
    what the build files show is proposed; janus installs nothing. Each is a ratchet
    (23.4): on a repo janus did not build, the tool passes when this change adds no
    new finding."""
    p = lambda *x: os.path.join(path, *x)
    out = []
    pom = _text(p("pom.xml"))
    mvn = "./mvnw" if os.path.exists(p("mvnw")) else "mvn"
    for mark, cid, goals in MAVEN_TOOLS:
        if mark in pom:
            out.append(make(repo, cid, [mvn, "-q"] + goals, ratchet=True))
    gradle = _text(p("build.gradle")) + _text(p("build.gradle.kts"))
    if gradle and os.path.exists(p("gradlew")):
        for pattern, cid, task in GRADLE_TOOLS:
            if re.search(pattern, gradle, re.M):
                out.append(make(repo, cid, ["./gradlew", task], ratchet=True))
    try:
        scripts = json.loads(_text(p("package.json")) or "{}").get("scripts") or {}
        name = next((n for n, cmd in sorted(scripts.items()) if "jscpd" in str(cmd)), None)
        if name:
            out.append(make(repo, DUPLICATION, ["npm", "run", name], ratchet=True))
    except (ValueError, AttributeError):
        pass
    tool = _pyproject_tools(p("pyproject.toml"))
    if "ruff" in tool or os.path.exists(p("ruff.toml")):
        out.append(make(repo, "ruff", ["ruff", "check", "."], ratchet=True))
    if "vulture" in tool:
        out.append(make(repo, "unused", ["vulture"], ratchet=True))
    return out


def tool_notes(path):
    """Lines for the setup card about tools janus found and does not run."""
    p = lambda *x: os.path.join(path, *x)
    builds = _text(p("pom.xml")) + _text(p("build.gradle")) + _text(p("build.gradle.kts"))
    if os.path.exists(p("sonar-project.properties")) or SONAR.search(builds):
        return ["Sonar is configured here. janus does not run it: a scan needs your server and "
                "token. If you have a local command for it, add it with `set check: <argv>`."]
    return []


def has_duplication_check(home, repo):
    """True when the repo's approved checks include its own duplicate-code detector."""
    return any(c["id"] == DUPLICATION for c in runnable(home, repo))


SETUP_BY_LOCKFILE = (  # first match wins
    ("package-lock.json", ["npm", "ci"]),
    ("pnpm-lock.yaml", ["pnpm", "install", "--frozen-lockfile"]),
    ("yarn.lock", ["yarn", "install", "--frozen-lockfile"]),
    ("uv.lock", ["uv", "sync"]),
    ("poetry.lock", ["poetry", "install"]),
)
COPY_CANDIDATES = (".env", ".env.local", ".env.development.local", ".npmrc", ".tool-versions")


def propose_recipe(repo, path):
    """Worktree provisioning (17.3): a `setup` check from the lock file, and the
    ignored files present in the main checkout that a work tree usually needs."""
    setup = None
    for lock, argv in SETUP_BY_LOCKFILE:
        if os.path.exists(os.path.join(path, lock)):
            setup = make(repo, "setup", argv)
            break
    copy = [f for f in COPY_CANDIDATES if os.path.isfile(os.path.join(path, f))
            and gitx.ok(["check-ignore", "-q", "--", f], path)]
    return setup, copy


def _pyproject_tools(path):
    """The `[tool.*]` tables of a pyproject.toml; {} if it has none or cannot be read."""
    try:
        with open(path, "rb") as f:
            return tomllib.load(f).get("tool") or {}
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _pyproject_has_pytest(path):
    return "pytest" in _pyproject_tools(path)


# --- staging, `set check:`, approval ------------------------------------------------

def proposal_path(home, repo):
    return home.proposal(repo)


def approved_path(home, repo):
    return home.knowledge(repo) / "checks.json"


def stage(home, repo, checks, copy=None):
    doc = {"repo": repo, "checks": checks, "copy": list(copy or [])}
    store.write_text(proposal_path(home, repo), json.dumps(doc, sort_keys=True, indent=1))
    return doc


def stage_from_manifests(home, repo, path):
    setup, copy = propose_recipe(repo, path)
    return stage(home, repo, ([setup] if setup else []) + propose(repo, path), copy)


def ensure_staged(home, repo, path):
    """The proposal the setup card shows: staged from the repo's manifests the
    first time it is needed (by the card or by a `set check:`)."""
    if not proposal_path(home, repo).exists():
        if path:
            stage_from_manifests(home, repo, path)
        else:
            stage(home, repo, [])
    return staged(home, repo)


def staged(home, repo):
    try:
        doc = json.loads(proposal_path(home, repo).read_text())
    except (OSError, ValueError):
        doc = {"repo": repo, "checks": []}
    doc.setdefault("copy", [])
    return doc


def proposal_hash(home, repo):
    try:
        return hashlib.sha256(proposal_path(home, repo).read_bytes()).hexdigest()
    except OSError:
        return None


def stage_set(home, repo, value):
    """`set check: [<id>=]<argv>` (7.5): split with shlex, never run through a shell.
    Replaces the staged check with the same id (default id: test)."""
    m = re.match(r"^([a-z0-9][a-z0-9_-]{0,31})=(.*)$", value.strip(), re.S)
    cid, text = (m.group(1), m.group(2)) if m else ("test", value)
    try:
        argv = shlex.split(text)
    except ValueError as e:
        raise CheckError(f"cannot split {text!r}: {e}") from None
    check = make(repo, cid, argv)
    doc = staged(home, repo)
    doc["checks"] = [c for c in doc["checks"] if c["id"] != cid] + [check]
    return stage(home, repo, doc["checks"], doc["copy"])


def recipe_file_problem(checkout, rel):
    """17.3: why `rel` cannot be a file the recipe copies into a work tree, or None. It
    must be a relative path to a regular file in the checkout that git ignores (tracked
    files come with the work tree)."""
    if os.path.isabs(rel) or ".." in rel.replace("\\", "/").split("/"):
        return f"recipe file {rel!r} must be a relative path inside the checkout"
    full = os.path.join(checkout, rel)
    if os.path.islink(full) or not os.path.isfile(full) or not paths.is_within(full, checkout):
        return f"recipe file {rel!r} is not a regular file in the checkout"
    if not gitx.ok(["check-ignore", "-q", "--", rel], checkout):
        return f"recipe file {rel!r} is not ignored by git; tracked files come with the work tree"
    return None


def stage_recipe(home, repo, path, value):
    """`set recipe: <file> ...` (7.5, 17.3): the ignored files of the main checkout the
    recipe copies into each work tree. `none` clears the list. Each file must be a
    relative path to a regular file that git ignores; it is checked again at copy time."""
    words = value.split()
    files = [] if words == ["none"] else words
    for rel in files:
        why = recipe_file_problem(path, rel)
        if why:
            raise CheckError(why)
    doc = staged(home, repo)
    return stage(home, repo, doc["checks"], sorted(set(files)))


def approve(home, repo, shown_hash):
    """The setup card was answered Approve: approve exactly the proposal it showed."""
    if shown_hash is None or proposal_hash(home, repo) != shown_hash:
        raise CheckError("the staged checks changed after the card was shown")
    doc = staged(home, repo)
    rec = {"repo": repo, "checks": doc["checks"], "copy": doc["copy"],
           "hashes": {c["id"]: check_hash(c) for c in doc["checks"]}, "approved_at": time.time()}
    store.write_json(approved_path(home, repo), "checks", rec)
    return rec


def approved(home, repo):
    rec = store.read_json(approved_path(home, repo), "checks") or {"checks": [], "hashes": {}}
    rec.setdefault("copy", [])
    return rec


# argv words that make an approved check an ecosystem compatibility checker (spec 14); a
# check the operator names `compat` counts too, and one whose id starts `consumer` is the
# operator's consumer build. Both run only to discharge obligations at `janus close`: a
# breaking change acknowledged on the plan card is expected to turn them red until the
# consumers move, so they never judge a single task.
CHECKERS = (("buf", "breaking"), ("oasdiff", "breaking"), ("cargo", "semver-checks"),
            ("cargo-semver-checks",), ("japicmp",), ("japicmp:cmp",), ("revapi:check",),
            ("apiCheck",), ("griffe", "check"), ("api-extractor",))


def _words(check):
    argv = check.get("argv") or []
    return {os.path.basename(argv[0])} | set(argv[1:]) if argv else set()


def is_checker(check):
    return check["id"] == "compat" or any(set(k) <= _words(check) for k in CHECKERS)


def is_consumer_build(check):
    return check["id"].startswith("consumer")


def runnable(home, repo):
    """The repo's approved checks that judge a change: all but `setup`, the recipe step,
    and the discharge checks (compatibility checkers, consumer builds)."""
    return [c for c in approved(home, repo)["checks"] if c["id"] != "setup"
            and not is_checker(c) and not is_consumer_build(c)]


def discharge_checks(home, repo):
    """(checker ids, consumer build ids) among the repo's approved checks (spec 14)."""
    rec = [c for c in approved(home, repo)["checks"] if c["id"] != "setup"]
    return [c["id"] for c in rec if is_checker(c)], \
        [c["id"] for c in rec if is_consumer_build(c) and not is_checker(c)]


EVENT_FIELDS = ("repo", "id", "exit", "timed_out", "duration_s", "tree", "log_hash", "ok")


def run_recorded(L, home, repo, cid, worktree, args=(), *, tree, environ, phase, token=None,
                 feature=None, timeout_s=None):
    """Run one approved check and append its `check_run` event. Returns the evidence,
    with `ok`: the exit code's verdict, or for a ratchet judged for `feature`, whether
    the tree has no finding beyond its baseline (`new_findings` lists them). A ratchet
    with no baseline (approved after `janus prepare` took them) is not judged: it passes,
    marked `unjudged`, and the diff card says so."""
    ev = run(home, repo, cid, worktree, args, tree=tree, environ=environ, timeout_s=timeout_s)
    ev["ok"] = ev["exit"] == 0 and not ev["timed_out"]
    if ev["ratchet"] and feature and not ev["timed_out"]:
        ev["new_findings"] = ratchet_new(home, feature, repo, cid, ev["log"])
        ev["ok"] = not ev["new_findings"]
    data = dict({k: ev[k] for k in EVENT_FIELDS}, phase=phase)
    if ev["ratchet"] and feature and ev.get("new_findings", []) is None:
        data["unjudged"] = True
    if token:
        data["token"] = token
    if args:
        data["args"] = list(args)
    L.transact(lambda s: ledger.event("check_run", data))
    return ev


MARGIN_S = 10  # kept back from a hook's deadline after a check (ship.py keeps the same)
MIN_RUN_S = 5   # a check is not started with less time than this


def budget_s(check):
    """The longest one check can hold a hook: its time box and the stop after it."""
    return int(check.get("timeout_s") or DEFAULT_TIMEOUT_S) + GRACE_S


def run_all(L, home, repo, worktree, *, tree, environ, phase, token=None, skip=(), feature=None,
            remaining=None):
    """Run the repo's runnable checks in order on `tree`, each recorded. Stops at the
    first that fails or times out. Returns (reason, check, evidence): reason is None
    when all passed, else "check_hung" or "check_failed", or OUT_OF_TIME when the
    hook's `remaining()` time ran out first: each check's time box is cut to what the
    hook has left, and a check cut short is not a hung check. What passed is recorded,
    so a later run resumes with it in `skip`, and the check that was cut starts that
    run with its whole time box (every box fits in a fresh hook). Ratchets are judged
    against `feature`'s baselines."""
    for c in runnable(home, repo):
        if c["id"] in skip:
            continue
        own = int(c.get("timeout_s") or DEFAULT_TIMEOUT_S)
        room = own if remaining is None else int(remaining() - GRACE_S - MARGIN_S)
        if room < min(own, MIN_RUN_S):
            return OUT_OF_TIME, c, None
        ev = run_recorded(L, home, repo, c["id"], worktree, tree=tree, environ=environ,
                          phase=phase, token=token, feature=feature, timeout_s=min(own, room))
        if ev["timed_out"] and room < own:
            return OUT_OF_TIME, c, ev
        if ev["timed_out"]:
            return "check_hung", c, ev
        if not ev["ok"]:
            return "check_failed", c, ev
    return None, None, None


# --- ratchets (23.4) ----------------------------------------------------------------

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_NUMBER = re.compile(r"(?<![A-Za-z0-9_])\d+")  # line and column numbers, counts; not `E501`
MAX_NEW_FINDINGS = 50


def findings(text):
    """A tool's output as a multiset of findings: one per line that says something, with
    every number that is not part of a rule code replaced, so that a finding which only
    moved, and a summary line whose count changed, are what they were."""
    return collections.Counter(_NUMBER.sub("#", " ".join(_ANSI.sub("", line).split()))
                               for line in text.splitlines() if line.strip())


def _log_findings(log):
    with open(log, "rb") as f:
        return findings(f.read().decode("utf-8", "replace"))


def take_baselines(L, home, repo, worktree, *, tree, environ, feature):
    """`janus prepare`, on the pristine tree: run every ratchet once and keep what it
    finds as the feature's baseline. A baseline already kept is left (a resumed run)."""
    for c in runnable(home, repo):
        path = home.ratchet_baseline(feature, repo, c["id"])
        if not c.get("ratchet") or path.exists():
            continue
        ev = run_recorded(L, home, repo, c["id"], worktree, tree=tree, environ=environ,
                          phase="baseline")
        if ev["timed_out"]:
            raise CheckError(hung_text(c))
        found = dict(_log_findings(ev["log"]))
        store.write_text(path, json.dumps({"origin": found, "now": found}, sort_keys=True))


def ratchet_new(home, feature, repo, cid, log, *, against="now"):
    """The findings in `log` beyond the feature's baseline for this check, at most
    MAX_NEW_FINDINGS; [] when there are none; None when no baseline was taken (the check
    is then not judged). A clean run lowers the baseline to what is left. `against`
    "origin" compares with the pristine tree's findings instead (the whole feature)."""
    path = home.ratchet_baseline(feature, repo, cid)
    try:
        base = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    found = _log_findings(log)
    new = found - collections.Counter(base[against])
    if not new and against == "now":
        store.write_text(path, json.dumps(dict(base, now=dict(found)), sort_keys=True))
    return sorted(new.elements())[:MAX_NEW_FINDINGS]


OUT_OF_TIME = "out_of_time"


def hung_text(check):
    return "{} ran past {}s".format(check["id"], check["timeout_s"])


def has_approved(home, repo):
    """Approved checks exist (an approved, possibly empty, recipe comes with them)."""
    return bool(approved(home, repo)["checks"])


def first_check(rec):
    """The check `prepare` runs once on a fresh work tree: the first one that is not setup
    and must pass there (a ratchet may fail on the pristine tree; its run is its baseline)."""
    return next((c for c in rec["checks"] if c["id"] != "setup" and not c.get("ratchet")), None)


# --- running ----------------------------------------------------------------------

def run(home, repo, cid, worktree, args=(), *, tree=None, timeout_s=None, environ=None):
    """Run one approved check. Returns evidence for a `check_run` event."""
    rec = approved(home, repo)
    check = next((c for c in rec["checks"] if c["id"] == cid), None)
    if check is None:
        raise CheckError(f"check {cid} is not approved for {repo}")
    if rec["hashes"].get(cid) != check_hash(check):
        raise CheckError(f"check {cid} changed since it was approved; it does not run")
    argv = fill(check, args)
    t = timeout_s or check["timeout_s"]
    env = gitx.child_env(environ, ssh_command_set=True)
    started = time.time()
    try:
        r = hostos.spawn(argv, cwd=os.fspath(worktree), env=env, timeout=t, grace=GRACE_S)
        out = (r.stdout + (b"\n--- stderr ---\n" + r.stderr if r.stderr else b""))
        exit_code, timed_out, duration = r.exit, r.timed_out, r.duration_s
    except FileNotFoundError as e:
        out, exit_code, timed_out, duration = str(e).encode(), 127, False, time.time() - started
    capped = len(out) > LOG_CAP
    if capped:
        out = out[:LOG_CAP // 2] + b"\n... [log capped at 2 MB] ...\n" + out[-LOG_CAP // 2:]
    log_hash = hashlib.sha256(out).hexdigest()
    log = home.check_log(repo, cid, started * 1000)
    store.write_bytes(log, out, durable=False)
    return {"id": cid, "repo": repo, "argv": argv, "exit": exit_code, "timed_out": timed_out,
            "duration_s": round(duration, 3), "tree": tree, "log_hash": log_hash,
            "log": str(log), "capped": capped, "ratchet": bool(check.get("ratchet"))}


def excerpt(evidence, limit=600):
    """What a failed check says, for the one retry-with-feedback block (8.4): the tail
    of its log, or for a ratchet the findings this change added."""
    new = evidence.get("new_findings")
    if new:
        head = "check {}: {} finding(s) this change adds (what was there before does not " \
               "count):\n".format(evidence["id"], len(new))
        return (head + "\n".join(new))[:limit]
    try:
        with open(evidence["log"], "rb") as f:
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    head = "check {} {}:\n".format(evidence["id"], "timed out" if evidence["timed_out"]
                                else "exited {}".format(evidence["exit"]))
    room = max(0, limit - len(head))
    return head + data[-room:]


# --- acceptance checks (23.5): a spec's `Observe:` examples as argv with an expectation ----

ACCEPT_KEYS = {"requirement", "example", "repo", "argv", "expect", "start", "ready_s", "timeout_s", "prose",
               "keep"}
MAX_READY_S = 60


def _argv_problem(argv):
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
        return "must be a non-empty list of strings (an argv, never a shell line)"
    return None


def acceptance_problem(e, repos):
    """What is wrong with one acceptance.json entry, or None. An entry is `prose` (why
    no command can show the example), or `repo`, `argv` and `expect`, with `start`
    for a running instance."""
    if set(e) - ACCEPT_KEYS:
        return "unknown key {}".format(", ".join(sorted(set(e) - ACCEPT_KEYS)))
    if "prose" in e:
        ok = isinstance(e["prose"], str) and e["prose"].strip() and "argv" not in e
        return None if ok else "`prose` is text, and stands alone (no `argv` beside it)"
    if e.get("repo") not in repos:
        return "`repo` must be one of {}".format(", ".join(sorted(repos)) or "the design's repos")
    for key in ("argv", "start"):
        why = _argv_problem(e.get(key)) if key == "argv" or key in e else None
        if why:
            return f"`{key}` {why}"
    x = e.get("expect")
    if not isinstance(x, dict) or not isinstance(x.get("exit", 0), int) or set(x) - {"exit", "stdout_contains"} \
            or not isinstance(x.get("stdout_contains", ""), str):
        return '`expect` must be {"exit": <code>} with an optional "stdout_contains": "<text>"'
    if not isinstance(e.get("keep", False), bool):
        return "`keep` is true or false"
    if not 1 <= e.get("timeout_s", DEFAULT_TIMEOUT_S) <= MAX_TIMEOUT_S or \
            not 1 <= e.get("ready_s", 1) <= MAX_READY_S:
        return f"`timeout_s` is 1 to {MAX_TIMEOUT_S} and `ready_s` 1 to {MAX_READY_S}"
    return None


def acceptance_id(e):
    return "{}.{}".format(e["requirement"], e["example"])


def _meets(e, r):
    text = (r.stdout + r.stderr).decode("utf-8", "replace")
    return not r.timed_out and r.exit == e["expect"].get("exit", 0) and \
        e["expect"].get("stdout_contains", "") in text


def run_acceptance(home, e, worktree, *, environ=None):
    """Run one acceptance check in the work tree: {id, met, exit, timed_out, log}. With
    `start`, that command runs beside it (the running instance): the check is tried once
    a second until it is met or `ready_s` passes, then the instance is stopped."""
    env, cwd = gitx.child_env(environ, ssh_command_set=True), os.fspath(worktree)
    t, started = e.get("timeout_s", DEFAULT_TIMEOUT_S), time.time()
    instance = None
    try:
        if e.get("start"):
            instance = hostos.start(e["start"], cwd=cwd, env=env)
        while True:
            r = hostos.spawn(e["argv"], cwd=cwd, env=env, timeout=t, grace=GRACE_S)
            if _meets(e, r) or instance is None or time.time() - started >= e.get("ready_s", 1):
                break
            time.sleep(1.0)
        out, code, timed_out = r.stdout + r.stderr, r.exit, r.timed_out
        met = _meets(e, r)
    except FileNotFoundError as err:
        out, code, timed_out, met = str(err).encode(), 127, False, False
    finally:
        if instance is not None:
            hostos.terminate(instance, grace=GRACE_S)
    log = home.check_log(e["repo"], "accept-" + acceptance_id(e).lower().replace(".", "-"), started * 1000)
    store.write_bytes(log, out[-LOG_CAP:], durable=False)
    return {"id": acceptance_id(e), "requirement": e["requirement"], "met": met, "exit": code,
            "timed_out": timed_out, "log": str(log)}


def acceptance_budget_s(e):
    """The longest one acceptance check can take: its tries until `ready_s`, the last
    one's time box, and stopping it and the running instance."""
    return e.get("ready_s", 1) + e.get("timeout_s", DEFAULT_TIMEOUT_S) + 2 * GRACE_S


def acceptance_text(e):
    """One line for a card or a note: what runs and what it must show."""
    x = e.get("expect") or {}
    return "{} `{}` exits {}{}{}".format(
        acceptance_id(e), " ".join(e.get("argv") or []), x.get("exit", 0),
        ' and prints "{}"'.format(x["stdout_contains"]) if x.get("stdout_contains") else "",
        " (with `{}` running)".format(" ".join(e["start"])) if e.get("start") else "") + \
        (" (already true; must still pass)" if e.get("keep") else "")


# --- ctags (23.2): definitions of files that are not Python, when the tool is there -------

def ctags(texts, environ=None, timeout_s=20):
    """universal-ctags' JSON output for `texts` ({relative path: text}), run in a scratch
    directory; None when ctags is not installed, fails, or is not the universal one."""
    env = gitx.child_env(environ, ssh_command_set=True)
    exe = shutil.which("ctags", path=env.get("PATH"))
    if not exe or not texts:
        return None
    with tempfile.TemporaryDirectory(prefix="janus-ctags-") as tmp:
        for rel, text in texts.items():
            full = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)
        r = hostos.spawn([exe, "--output-format=json", "--fields=+ne", "-R", "-f", "-", "."],
                         cwd=tmp, env=env, timeout=timeout_s, grace=GRACE_S)
    return r.stdout.decode("utf-8", "replace") if r.exit == 0 and not r.timed_out else None
