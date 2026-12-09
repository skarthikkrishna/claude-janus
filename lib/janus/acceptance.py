"""Acceptance checks (spec 23.5): a spec's `Observe:` and `Keep:` examples, translated
by the planner into `acceptance.json`, each an argv with an expectation, run without a
shell in a work tree. `problem()` checks one entry at ingest; `run()` runs one, beside
a running instance when it names a `start` command. An `Observe:` check must fail on
the pristine tree and a `Keep:` check (`"keep": true`) must pass there (closing.guard);
both must pass on the built tree (closing.close_request).
"""
import os
import time

from janus import gitx, hostos, store
from janus.checks import DEFAULT_TIMEOUT_S, GRACE_S, LOG_CAP, MAX_TIMEOUT_S

KEYS = {"requirement", "example", "repo", "argv", "expect", "start", "ready_s", "timeout_s", "prose", "keep"}
MAX_READY_S = 60


def _argv_problem(argv):
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
        return "must be a non-empty list of strings (an argv, never a shell line)"
    return None


def problem(e, repos):
    """What is wrong with one acceptance.json entry, or None. An entry is `prose` (why
    no command can show the example), or `repo`, `argv` and `expect`, with `start`
    for a running instance."""
    if set(e) - KEYS:
        return "unknown key {}".format(", ".join(sorted(set(e) - KEYS)))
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


def check_id(e):
    return "{}.{}".format(e["requirement"], e["example"])


def _meets(e, r):
    text = (r.stdout + r.stderr).decode("utf-8", "replace")
    return not r.timed_out and r.exit == e["expect"].get("exit", 0) and \
        e["expect"].get("stdout_contains", "") in text


def run(home, e, worktree, *, environ=None):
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
    log = home.check_log(e["repo"], "accept-" + check_id(e).lower().replace(".", "-"), started * 1000)
    store.write_bytes(log, out[-LOG_CAP:], durable=False)
    return {"id": check_id(e), "requirement": e["requirement"], "met": met, "exit": code,
            "timed_out": timed_out, "log": str(log)}


def budget_s(e):
    """The longest one acceptance check can take: its tries until `ready_s`, the last
    one's time box, and stopping it and the running instance."""
    return e.get("ready_s", 1) + e.get("timeout_s", DEFAULT_TIMEOUT_S) + 2 * GRACE_S


def text(e):
    """One line for a card or a note: what runs and what it must show."""
    x = e.get("expect") or {}
    return "{} `{}` exits {}{}{}".format(
        check_id(e), " ".join(e.get("argv") or []), x.get("exit", 0),
        ' and prints "{}"'.format(x["stdout_contains"]) if x.get("stdout_contains") else "",
        " (with `{}` running)".format(" ".join(e["start"])) if e.get("start") else "") + \
        (" (already true; must still pass)" if e.get("keep") else "")
