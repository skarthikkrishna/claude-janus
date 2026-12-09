"""The background fetcher (spec 13.5, D20).

One fixed command per repo moves exactly refs/remotes/<remote>/<default>:
explicit refspec plus an empty --refmap, so the repo's own fetch refspecs can
neither widen nor remap it; no tags, no prune, no FETCH_HEAD, auto-gc off.

`start()` launches `python3 -m janus.fetch <workspace> <repo> <requested-at>`
detached and returns at once. The fetcher holds local/fetch/<repo>.lock and
writes local/fetch/<repo>.json. A fetcher that finds a fetch already started
after its request skips, so two starters run one fetch. Wait points
(`wait()`) start fetches in parallel and wait at most 10 s in total.
Fetch results are machine-local, never ledger events.
"""
import json
import os
import sys
import time
from dataclasses import dataclass

from janus import gitx, graph, hostos, paths, store, workspace

WAIT_CAP_S = 10.0
POLL_S = 0.05
DEFAULTS = {"min_interval_s": 600, "max_age_s": 86400, "timeout_s": 30}


@dataclass(frozen=True)
class RepoSpec:
    id: str
    path: str
    remote: str
    default_branch: str
    enabled: bool = True


def argv(remote, default):
    """The command of 13.5 (gitx.run adds --no-optional-locks and credential.interactive=false)."""
    return ["-c", "gc.auto=0", "-c", "maintenance.auto=false",
            "fetch", "--no-tags", "--no-prune", "--no-recurse-submodules",
            "--no-write-fetch-head", "--refmap=", remote,
            "+refs/heads/%s:refs/remotes/%s/%s" % (default, remote, default)]


def settings(home):
    ws = workspace.read(home)
    return dict(DEFAULTS, **(ws.get("fetch") or {}))


def repo_specs(home):
    """RepoSpec per registered repo, from workspace.json plus workspace.local.json."""
    local = workspace.repo_paths(home)
    out = {}
    for r in workspace.read(home).get("repos", []):
        path = local.get(r["id"])
        if not path or not r.get("remote_name"):
            continue
        out[r["id"]] = RepoSpec(r["id"], path, r["remote_name"], r["default_branch"],
                                bool((r.get("fetch") or {}).get("enabled", True)))
    return out


def read_result(home, repo):
    try:
        return json.loads(home.fetch_result(repo).read_text())
    except (OSError, ValueError):
        return {}


def _write_result(home, repo, doc):
    store.write_text(home.fetch_result(repo), json.dumps(doc, sort_keys=True))


# --- the fetcher process -----------------------------------------------------------

def run_fetch(home, spec, requested_at, *, timeout_s=None, now=time.time):
    """Do one fetch unless one already started after `requested_at`. Returns the
    result dict, or None if it skipped."""
    home.fetch_dir.mkdir(parents=True, exist_ok=True)
    timeout_s = timeout_s or settings(home)["timeout_s"]
    try:
        with hostos.lock(home.fetch_lock(spec.id), blocking=False):
            prev = read_result(home, spec.id)
            if prev.get("started") is not None and prev["started"] >= requested_at:
                return None  # served by a fetch that started after this request
            ref = "refs/remotes/%s/%s" % (spec.remote, spec.default_branch)
            doc = dict(prev, started=now(), finished=None, exit=None, err=None, pid=os.getpid(),
                       old=gitx.rev(spec.path, ref), runs=prev.get("runs", 0) + 1)
            doc["new"] = doc["old"]
            _write_result(home, spec.id, doc)
            ssh_set = gitx.config_get(spec.path, "core.sshCommand") is not None
            try:
                gitx.run(argv(spec.remote, spec.default_branch), spec.path, timeout=timeout_s,
                         ssh_command_set=ssh_set)
                doc["exit"] = 0
            except gitx.GitTimeout:
                doc.update(exit=124, err="timed out after %ss" % timeout_s)
            except gitx.GitError as e:
                first = (e.stderr.strip().splitlines() or ["git failed"])[0]
                doc.update(exit=e.exit if e.exit is not None else 1, err=first[:300])
            doc["finished"] = now()
            doc["new"] = gitx.rev(spec.path, ref)
            if doc["exit"] == 0:
                doc["last_ok"] = doc["finished"]
            _write_result(home, spec.id, doc)
            return doc
    except hostos.LockBusy:
        return None  # one is running; it serves this request


# --- when (13.5): the moments a hook starts fetches --------------------------------

FETCH_GATES = ("intake", "plan")  # issuing one of these cards starts fetches


def scope_repos(home, state):
    """The feature's repos (every slice's) and their graph neighbours, from the facts
    already on disk (never a bootstrap: this runs in a hook)."""
    own = sorted({r for r in [state.get("repo")] + list((state.get("slice_repo") or {}).values())
                  if r})
    try:
        facts = graph.all_facts(home, list(graph.read_index(home)))
        return own + graph.neighbours(facts, own)
    except (OSError, ValueError, KeyError):  # unreadable facts: the feature's own repos only
        return own


def due(envelopes):
    return any((e["ev"] == "card_issued" and e.get("data", {}).get("gate") in FETCH_GATES)
               or e["ev"] == "order_authorised" for e in envelopes)


def on_appended(L, envelopes, *, environ=None):
    """Ledger observer (registered by the hook package): an intake or plan card issued,
    or an order authorised, starts a background fetch for the repos it touches, subject
    to min_interval_s. Before a feature exists (the workspace ledger) that is every
    registered repo."""
    if not due(envelopes):
        return
    home = L.fp.home
    if L.fp.slug == "workspace":
        repos = sorted(repo_specs(home))
    else:
        repos = scope_repos(home, L.view().state)
    start_all(home, home.path.name, repos, environ=environ)


# --- starting and waiting (hook side) ------------------------------------------------

def running(home, repo):
    return hostos.is_locked(home.fetch_lock(repo)) if home.fetch_lock(repo).exists() else False


def start(home, workspace, spec, *, force=False, now=None, environ=None):
    """Launch a detached fetch for `spec` unless rate-limited or already running.
    Returns the request time, or None if nothing was started."""
    if not spec.enabled:
        return None
    now = time.time() if now is None else now
    home.fetch_dir.mkdir(parents=True, exist_ok=True)
    req = home.fetch_requested(spec.id)
    with hostos.lock(home.fetch_start_lock(spec.id), timeout=2):
        try:
            last_req = float(req.read_text())
        except (OSError, ValueError):
            last_req = 0.0
        result = read_result(home, spec.id)
        cfg = settings(home)
        last = max(result.get("started", 0), last_req)
        in_flight = last_req > (result.get("finished") or 0) and \
            now - last_req < cfg["timeout_s"] + 30  # requested, not yet finished
        if running(home, spec.id) or in_flight or \
                (not force and now - last < cfg["min_interval_s"]):
            return None
        store.write_text(req, "%.6f\n" % now, durable=False)  # only start() writes this file
    gitx.detach_janus("fetch", [workspace, spec.id, "%.6f" % now], environ=environ)
    return now


def start_all(home, workspace, repo_ids, *, environ=None):
    """Best effort from a hook: never raises, never waits."""
    try:
        specs = repo_specs(home)
        for rid in repo_ids:
            if rid in specs:
                start(home, workspace, specs[rid], environ=environ)
    except Exception:  # noqa: BLE001 - fail-safe: a fetch must never break the hook that asked for it
        pass


def wait(home, workspace, specs, *, cap=WAIT_CAP_S, environ=None, clock=time.time):
    """A wait point: force a fetch for each repo at once, wait at most `cap` s in
    total for each to finish after the request. Returns {repo: result}."""
    t0 = clock()
    for spec in specs:
        start(home, workspace, spec, force=True, now=t0, environ=environ)
    pending = {s.id for s in specs if s.enabled}
    while pending and clock() - t0 < cap:
        for rid in list(pending):
            r = read_result(home, rid)
            if r.get("finished") and r["finished"] >= t0:  # incl. one already running at t0
                pending.discard(rid)
        if pending:
            time.sleep(POLL_S)
    return {s.id: dict(read_result(home, s.id), waited_from=t0) for s in specs}


def verdict(result, *, max_age_s, now=None, finished_after=None):
    """('fresh' | 'stale', age of the last good fetch in seconds or None).

    Worktree base: fresh if the last successful fetch is within max_age_s.
    `Released`: pass finished_after=<answer time>; only a fetch finished after it counts.
    """
    now = time.time() if now is None else now
    last_ok = result.get("last_ok")
    age = None if last_ok is None else now - last_ok
    if finished_after is not None:
        good = last_ok is not None and last_ok >= finished_after
        return ("fresh" if good else "stale"), age
    return ("fresh" if age is not None and age <= max_age_s else "stale"), age


def human_age(seconds):
    if seconds is None:
        return "never"
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= n:
            return "%d%s" % (seconds // n, unit)
    return "%ds" % seconds


def main(argv_=None):
    argv_ = sys.argv[1:] if argv_ is None else argv_
    name, repo, requested = argv_[0], argv_[1], float(argv_[2])
    home = paths.state_home(name)
    spec = repo_specs(home).get(repo)
    if spec is None or not spec.enabled:
        return 2
    run_fetch(home, spec, requested)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
