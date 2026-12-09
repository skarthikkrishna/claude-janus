"""`janus prepare` (spec 17.3, 13.5; P1-20): the slow work after a card answer,
run by PreToolUse(Bash) under the long timeout.

`janus prepare` with no feature, during registration: read the default branches
the local refs could not give (`ls-remote --symref`, once), then issue the
register card.

`janus prepare <feature>`, worktree mode, for the feature's repo:
1. take the base at a fetch wait point (at most 10 s); a stale result parks
   `fetch_stale` unless the operator chose `Use the base fetched <age> ago`;
2. provision: worktree, recipe, `core.hooksPath` check, first check
   (provision.py; each step leaves an event, so a killed run resumes).
"""
import calendar
import time

from janus import fetch, gitx, intake, knowledge, machine, provision, requests, session, workspace
from janus.hook.decision import Decision


def request(payload, ctx, args):
    """requests.HANDLERS['prepare']."""
    if payload.get("agent_id"):
        return Decision.deny("janus: only the main session runs `janus prepare`."), ""
    sid = payload.get("session_id")
    lease = session.read_lease(ctx.plugin_data, sid)
    home = session.home_of(lease, ctx.environ)
    if not args and not lease.get("feature"):
        return _registration(ctx, lease, home, sid)
    if not lease.get("feature") or args != [lease["feature"]]:
        return Decision.deny("janus: usage `janus prepare <bound feature>`."), ""
    L = machine.feature_ledger(home, lease["feature"], session=sid, actor="main")
    st = L.view().state
    if not st["park"] and st["stage"] == "awaiting_external" and st.get("release_wait"):
        out, st = _release_wait(ctx.environ, home, L, st, lease), L.view().state
        if st["park"] or st["stage"] != "prepare":
            return Decision(), out
        # 23.3: the consumer's slice opened without a plan card; its base is taken from the
        # fetch this very call waited for
        return Decision(), out.split("\n")[0] + "\n" + _prepare(ctx.environ, home, L, st, lease, ctx.remaining)
    if st["park"] or st["stage"] != "prepare":
        return requests.refused_here(st, "prepare"), ""
    return Decision(), _prepare(ctx.environ, home, L, st, lease, ctx.remaining)


def _registration(ctx, lease, home, sid):
    if home.workspace_json.exists():
        return Decision.deny("janus: the workspace is registered; type /janus <what to change>."), ""
    draft = workspace.resolve_defaults(home)
    for d in draft["detected"]:  # tried once (spec 3 point 3); a miss needs `set base:`
        d["resolved"] = True
    workspace.save_draft(home, draft)
    intake.ensure_register_card(home, sid)
    found = ", ".join("{}: {}".format(d["id"], d["default_branch"] or "unknown, set base:")
                      for d in draft["detected"]) or "no repositories"
    return Decision(), f"janus: default branches read ({found}).\nnext: call AskUserQuestion " \
                       "(janus shows the register card)\n"


def _answer_time(ts):
    try:
        return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return None


def _release_wait(environ, home, L, st, lease):
    """6.2, 13.5, the `Released` wait point: only a fetch of the consumer's repo (the next
    slice's) that finished after the answer counts; otherwise park fetch_stale (its
    `Use the base fetched` proceeds)."""
    repo_id = st["release_wait"]["repo"]
    spec = fetch.repo_specs(home).get(repo_id)
    chose_old = (st.get("park_choice") or "").startswith("Use the base fetched")
    if spec is None or not spec.enabled or chose_old:
        L.transact(lambda s: machine.release_fetched(s, used_old=chose_old))
        return requests.outcome(L, "janus: release of {} taken{}".format(
            repo_id, " on the older base" if chose_old else " (fetching is off; base as on disk)"))
    res = fetch.wait(home, lease.get("workspace"), [spec], environ=environ)[repo_id]
    v, age = fetch.verdict(res, max_age_s=fetch.settings(home)["max_age_s"],
                           finished_after=_answer_time(st["release_wait"]["at"]))
    if v == "stale":
        L.transact(lambda s: machine.park(s, "fetch_stale", {
            "age": fetch.human_age(age) if age is not None else "an unknown time",
            "repo": repo_id, "text": res.get("err") or "no fetch finished after your answer"}))
        return requests.outcome(L, f"janus: no fetch of {repo_id} finished after the release answer")
    L.transact(lambda s: machine.release_fetched(s, fetched_at=res.get("last_ok")))
    return requests.outcome(L, f"janus: release of {repo_id} fetched {fetch.human_age(age)} ago")


def _prepare(environ, home, L, st, lease, remaining=None):
    repo_id = st["repo"]
    r = workspace.repo(home, repo_id)
    lines = []
    fetched_at = None
    try:
        checkout = provision.checkout_of(home, repo_id)
    except provision.ProvisionError as e:
        why = str(e)
        L.transact(lambda s: machine.prepared(s, repo=repo_id, ok=False, reason="env_blocked",
                                              detail={"text": why}))
        return requests.outcome(L, f"janus: {e}")
    if provision.in_place(st):
        base = None  # 17.2: the operator's branch HEAD, taken by provision
    elif repo_id not in st.get("bases", {}):
        spec = fetch.repo_specs(home).get(repo_id)
        if spec is not None and spec.enabled:
            res = fetch.wait(home, lease.get("workspace"), [spec], environ=environ)[repo_id]
            v, age = fetch.verdict(res, max_age_s=fetch.settings(home)["max_age_s"])
            fetched_at = res.get("last_ok")
            chose_old = (st.get("park_choice") or "").startswith("Use the base fetched")
            if v == "stale" and not chose_old:
                L.transact(lambda s: machine.prepared(
                    s, repo=repo_id, ok=False, reason="fetch_stale",
                    detail={"age": fetch.human_age(age) if age is not None else "an unknown time",
                            "text": res.get("err") or ""}))
                return requests.outcome(L, f"janus: no successful fetch of {repo_id} within the allowed age")
            lines.append(f"base fetched {fetch.human_age(age)} ago")
        ref = workspace.base_ref(r)
        base = gitx.rev(checkout, ref)
        if base is None:
            reason = "fetch_stale" if spec is not None and spec.enabled else "env_blocked"
            L.transact(lambda s: machine.prepared(s, repo=repo_id, ok=False, reason=reason,
                                                  detail={"text": f"{ref} does not resolve",
                                                          "age": "?"}))
            return requests.outcome(L, f"janus: base {ref} does not resolve in {repo_id}")
    else:
        base = st["bases"][repo_id]["commit"]
    progress = provision.provision(environ, home, L, repo_id, base, fetched_at=fetched_at,
                                   remaining=remaining)
    if progress:  # the call stopped early; what it did is kept and the next call goes on
        return requests.outcome(L, progress)
    _record_prepared(home, L.view().state, repo_id, checkout, lines)
    return requests.outcome(L, "janus: prepared {}: {}".format(repo_id, "; ".join(lines) or "done"))


def _record_prepared(home, after, repo_id, checkout, lines):
    """A repo whose work tree is ready: its knowledge cards the first time, its record in
    feature.json, and the line `janus prepare` prints (appended to `lines`)."""
    if after["stage"] == "build":
        try:  # 4.9 step 2, 13.4: commands and tests cards, the first time a feature touches it
            if not knowledge.card_path(home, repo_id, "commands").exists():
                knowledge.derive(home, repo_id, checkout,
                                 after["bases"][repo_id]["commit"])
        except Exception:  # noqa: BLE001 - fail-safe: cards are hints; a failure here must not stop the preparation
            pass
        branch, _ = provision.branch_for(home, repo_id, after["slug"])
        b = after["bases"].get(repo_id, {})
        if provision.in_place(after):
            branch = after.get("in_place_branch")
            intake.record_repo(home, after["slug"], repo_id, mode="in_place", branch=branch,
                               base_commit=b.get("commit"), excluded=[])
            lines.append("in place in {} on {} at {}".format(checkout, branch,
                                                         (b.get("commit") or "")[:12]))
        else:
            intake.record_repo(home, after["slug"], repo_id, mode="worktree",
                               worktree=str(home.worktree(after["slug"], repo_id)), branch=branch,
                               base_commit=b.get("commit"), base_fetched_at=b.get("fetched_at"),
                               excluded=[])
            lines.append("work tree {} on {} at {}".format(home.worktree(after["slug"], repo_id),
                                                       branch, (b.get("commit") or "")[:12]))
