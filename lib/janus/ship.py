"""Ship prep, commit for me, commit detection, release detection, abandon and clean
(spec 17.4, 17.5, 6.2). One repo at a time: a multi-repo feature ships each repo
after its last slice. Worktree mode and in-place mode.

- prep(): when the diff card is about to be shown (and on `janus ship`), draft a
  commit message in the repo's convention, read from the base's `git log`, into
  local/ship/<feature>/<repo>.msg; `ship_prepped` records its hash and first
  line, which the diff card shows. No mention of the harness, no trailer. A
  message already there (an earlier draft, or `set message:`) is kept.
- `set message: <text>` replaces it; the diff card is re-issued with it (7.5).
- `janus ship <feature>`: the full text and the exact commands to commit by hand.
- `janus commit <feature> <repo>`, after `Approve and commit`: (1) the guard in
  transact(); (2) the work tree's snapshot must equal the evaluated tree, else
  park `changed_since_evaluation`; (3) `git add -A` in the work tree; (4) a
  rollback point, then `git commit -F` with the repo's own hooks; (5) read the
  result: no new commit parks `commit_failed` with 600 characters of output; a
  new commit whose tree differs (a hook reformatted) re-runs the checks on it.
  The same verb re-runs the checks on a commit the operator made by hand whose
  tree differs (commit detection found it), and acts on the
  `changed_since_evaluation` card's answer.
- detect(): at the operator's next prompt, a commit on the feature branch whose
  tree equals the evaluated tree finishes the feature; a different tree is left
  for `janus commit` to check (checks do not run inside UserPromptSubmit's 15 s).
- `janus clean <feature>`: after Abandon, removes the work tree, deletes the
  branch if it has no commits (else keeps and names it), archives the feature;
  after done, raises a confirm card and then removes the work tree (branch stays).

Time: the request verbs run in the long Bash hook entry (7.1: commit time box +
60 s). Each slow step (checks, the commit) first checks the handler's remaining
time; a step that does not fit is left for the next `janus commit`, which
resumes from the ledger (a commit already on the branch is recognised, a commit
whose checks have not run is recorded as `commit_detected`).
"""
import hashlib
import json
import os
import time
import re
import shlex
import shutil
import textwrap

from janus import checks, fetch, fresh, gitx, ledger, machine, provision, render, session, stop, store
from janus.hook.decision import Decision

COMMIT_TIMEOUT_S = 300   # 17.4: a first pre-commit run installs its environments
COMMIT_TIMEOUT_MAX = 300  # 7.1: hooks.json's Bash entry (360 s) is this plus 60 s
KILL_GRACE_S = 30
MARGIN_S = 10             # kept back from the handler deadline after every step
MIN_COMMIT_S = 20         # a commit is not started with less time box than this
EXCERPT = 600
LOG_SAMPLE = 20
CONVENTIONAL = re.compile(r"^[a-z]+(\([^)]*\))?!?: ")
FEAT_WORDS = {"add", "new", "support", "introduce", "implement", "allow"}
SUBJECT_MAX = 72


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def first_line(text):
    return (text.strip().splitlines() or [""])[0]


# --- drafting ----------------------------------------------------------------------

def base_log(checkout, base, n=LOG_SAMPLE):
    """[(subject, body)] of the base's last n non-merge commits."""
    out = gitx.run(["log", "-n", str(n), "--no-merges", "--format=%s%x1f%b%x1e", base], checkout,
                   check=False)
    rows = []
    for rec in out.split("\x1e"):
        rec = rec.strip("\n")
        if rec:
            subj, _, body = rec.partition("\x1f")
            rows.append((subj.strip(), body.strip()))
    return rows


def convention(rows):
    """The repo's subject style: conventional prefix, capital first letter, final
    period, and whether most commits carry a body. Each by majority."""
    subjects = [s for s, _ in rows if s]
    if not subjects:
        return {"conventional": False, "capital": True, "period": False, "body": False}
    n = len(subjects)
    rests = [CONVENTIONAL.sub("", s) for s in subjects]
    letters = [r for r in rests if r[:1].isalpha()]
    return {"conventional": sum(bool(CONVENTIONAL.match(s)) for s in subjects) * 2 > n,
            "capital": sum(r[0].isupper() for r in letters) * 2 > len(letters) if letters else True,
            "period": sum(s.endswith(".") for s in subjects) * 2 > n,
            "body": sum(bool(b) for _, b in rows) * 2 > len(rows)}


def draft(rows, text, note=""):
    """A commit message for the intake text in the convention of `rows`."""
    c = convention(rows)
    subject = " ".join((text or "").split()).rstrip(".") or "small fix"
    subject = (subject[0].upper() if c["capital"] else subject[0].lower()) + subject[1:]
    if c["conventional"]:
        kind = "feat" if subject.split()[0].lower() in FEAT_WORDS else "fix"
        subject = kind + ": " + subject
    if len(subject) > SUBJECT_MAX:
        subject = subject[:SUBJECT_MAX].rsplit(" ", 1)[0]
    if c["period"]:
        subject += "."
    body = ""
    if c["body"] and note.strip():
        body = "\n\n" + textwrap.fill(" ".join(note.split()), SUBJECT_MAX)
    return subject + body + "\n"


def subject_text(home, st):
    """What the drafted subject describes. In a multi-repo feature, the titles of this
    repo's own slices in slices.json (live P6-07: every consumer's commit reused the
    intake text, which described the provider's change); otherwise the intake text."""
    text = st.get("text", "")
    if len(set((st.get("slice_repo") or {}).values())) < 2 or not st.get("repo"):
        return text
    try:
        rows = json.loads((home.feature(st["slug"]).dir / "slices.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return text
    if not isinstance(rows, list):
        return text
    titles = [" ".join(r["title"].split()) for r in rows
              if isinstance(r, dict) and r.get("repo") == st["repo"]
              and isinstance(r.get("title"), str) and r["title"].strip()]
    if not titles:
        return text
    return "; ".join([titles[0]] + [t[:1].lower() + t[1:] for t in titles[1:]])


def message_path(home, st):
    return home.ship_message(st["slug"], st["repo"])


def _note(L):
    done = [e["data"] for e in L.events() if e["ev"] == "task_done"]
    return (done[-1].get("note") or "") if done else ""


def _read(path):
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _file_hash(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def prep(environ, home, L, remaining=None):
    """Ship prep (17.4) for the evaluated tree: the short fetch wait that never parks
    (13.5; at most 10 s, within the handler's remaining time), then the message.
    Returns the state after it."""
    st = L.view().state
    if st["feature"] is None or st["park"] or st["stage"] not in ("diff_review", "ship_prep",
                                                                  "slice_ready") \
            or not (st.get("evaluated") or {}).get("tree"):
        return st
    tree = st["evaluated"]["tree"]
    if st.get("prepped_tree") != tree:  # once per evaluated tree
        spec = fetch.repo_specs(home).get(st["repo"])
        cap = fetch.WAIT_CAP_S if remaining is None else min(fetch.WAIT_CAP_S, remaining() - 4)
        if spec is not None and spec.enabled and cap > 0.5:
            try:
                fetch.wait(home, home.path.name, [spec], cap=cap, environ=environ)
            except Exception:  # the wait only feeds a note; it never parks
                pass
    path = message_path(home, st)
    text = _read(path)
    fresh_draft = not (text and text.strip())
    if fresh_draft:
        c = stop.repo_context(home, st)
        base = (st["bases"].get(st["repo"]) or {}).get("commit")
        text = draft(base_log(c["checkout"], base) if base else [], subject_text(home, st), _note(L))
    h, line = _sha(text), first_line(text)
    L.transact(lambda s: machine.ship_prepped(s, repo=s["repo"], tree=tree, message_hash=h,
                                              first_line=line))
    if fresh_draft:
        store.write_text(path, text)  # side file after its event (5.3)
    return L.view().state


def digest_notes(home, st):
    """What the diff card shows beside the diff (17.4): check results at the
    evaluated tree, and how far the branch is behind the base (base drift)."""
    out = {}
    last = {}
    ev_tree = (st.get("evaluated") or {}).get("tree")
    for r in st.get("checks_run") or []:  # only evidence about the evaluated tree itself
        if r.get("id") != "setup" and ev_tree and r.get("tree") == ev_tree:
            last[r["id"]] = r
    if last:
        out["checks"] = ", ".join("%s %s" % (i, "passed" if r.get("exit") == 0 and
                                             not r.get("timed_out") else "failed")
                                  for i, r in sorted(last.items()))
    try:
        from janus import workspace
        c = stop.repo_context(home, st)
        ws = store.read_json(home.workspace_json, "workspace") or {}
        rec = next(r for r in ws["repos"] if r["id"] == c["repo"])
        ref = workspace.base_ref(rec)
        base = (st["bases"].get(c["repo"]) or {}).get("commit")
        now = gitx.rev(c["checkout"], ref)
        if base and now:
            n = int(gitx.run(["rev-list", "--count", "%s..%s" % (base, now)], c["checkout"]).strip()
                    or 0)
            ok = fetch.read_result(home, c["repo"]).get("last_ok")
            age = (" (fetched %s ago)" % fetch.human_age(time.time() - ok)) if ok else ""
            short = ref.replace("refs/remotes/", "").replace("refs/heads/", "")
            out["drift"] = ("%s is %d commit%s ahead of this branch's base%s; rebasing is yours"
                            % (short, n, "" if n == 1 else "s", age)) if n else \
                ("up to date with %s%s" % (short, age))
    except (gitx.GitError, StopIteration, KeyError, ValueError, OSError):
        pass
    return out


def set_message(home, L, value):
    """`set message: <text>` (7.5): staged, shown back on the re-issued diff card."""
    text = (value or "").strip()
    if not text:
        raise machine.Refused("the message is empty")
    text += "\n"
    st = L.view().state
    h, line = _sha(text), first_line(text)
    L.transact(lambda s: machine.stage_message(s, repo=s["repo"], message_hash=h, first_line=line))
    store.write_text(message_path(home, st), text)
    return line


# --- the eval card ------------------------------------------------------------------------

def eval_text(home, st):
    """The eval card (render.eval_card) for a feature's evaluated, and maybe
    committed, change. Never raises: a card that cannot be built is left out."""
    try:
        c = stop.repo_context(home, st)
        shipped = st.get("shipped") or {}
        committer = None
        if shipped.get("commit"):
            committer = gitx.run(["show", "-s", "--format=%an", shipped["commit"]],
                                 c["checkout"], check=False).strip() or None
        wt = c["worktree"]
        return render.eval_card({
            "feature": st["feature"], "slug": st["slug"], "repo": c["repo"],
            "branch": c["branch"], "worktree": str(wt),
            "files": [tuple(r) for r in (st.get("evaluated") or {}).get("diff") or []],
            "checks": digest_notes(home, st).get("checks"),
            "try": [shlex.join(x["argv"]) for x in _check_list(home, c["repo"])],
            "commit": shipped.get("commit"), "by": shipped.get("by"), "committer": committer,
            "remote": c["remotes"][0] if c["remotes"] else None,
            "checkout_changed": list(st.get("checkout_changed") or []),
            "uncalibrated": _uncalibrated(home, st),
            "cleaned": bool(st.get("cleaned")) or not (wt / ".git").exists()})
    except Exception:
        return ""


def _uncalibrated(home, st):
    """Roles that ran on this feature whose (model, effort) has no passing
    calibration (spec 15)."""
    from janus import orders, profiles
    roles = sorted({orders.parse_token(t)["role"] for t in st.get("orders") or {}})
    out = []
    for role in roles:
        model, effort = profiles.role_model(role)
        prof = profiles.capture(home, model or "unknown")
        if not profiles.calibrated(prof, role, effort):
            out.append("%s (%s, %s)" % (role, prof["model"], effort or "default"))
    return out


def _with_eval(home, L, text):
    st = L.view().state
    card = eval_text(home, st) if st["stage"] == "done" else ""
    return text + ("\n" + card + "\n" if card else "")


# --- request verbs: shared -------------------------------------------------------------

def _open(payload, ctx, args, verb, usage, nargs):
    if payload.get("agent_id"):
        return Decision.deny("janus: only the main session runs `janus %s`." % verb)
    sid = payload.get("session_id")
    lease = session.read_lease(ctx.plugin_data, sid)
    if not lease or not lease.get("feature") or len(args) != nargs or args[0] != lease["feature"]:
        return Decision.deny("janus: usage `janus %s %s`." % (verb, usage))
    home = session.home_of(lease, ctx.environ)
    L = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD, session=sid, actor="main")
    return lease, home, L


def _out(L, head, lines=()):
    st = L.view().state
    park = " (parked: %s)" % st["park"]["reason"] if st["park"] else ""
    body = "".join("  %s\n" % l for l in lines)
    return "%s\n%sstage %s%s\nnext: %s\n" % (head, body, st["stage"], park,
                                            machine.next_action(st).text)


class OutOfTime(Exception):
    """A step does not fit in the handler's remaining time; the next run resumes."""


def _need(remaining, seconds, what):
    if remaining() < seconds + MARGIN_S:
        raise OutOfTime(what)


def _snapshot(home, st, c):
    if provision.in_place(st):
        from janus import inplace
        return inplace.snapshot(home, st, c)
    return _snapshot_full(home, st, c)


def _snapshot_full(home, st, c):
    return fresh.snapshot_tree(home, st["slug"], c["repo"], c["worktree"])


def _check_list(home, repo):
    return [x for x in checks.approved(home, repo)["checks"] if x["id"] != "setup"]


def checks_budget(home, repo):
    return sum(int(x.get("timeout_s") or checks.DEFAULT_TIMEOUT_S) + checks.GRACE_S
               for x in _check_list(home, repo))


def _run_checks(environ, home, L, st, c, tree):
    """The repo's approved checks against `tree` (17.4: on the committed tree, not
    on whatever the work tree holds). If the work tree holds something else (a
    partial commit, an index-only hook edit), it is snapshotted as a rollback
    point, set to `tree` for the checks, and put back after. Returns (green, excerpt)."""
    restore_pending(home, L)
    wt, cur = c["worktree"], _snapshot(home, st, c)
    moved = cur != tree
    if moved:
        # the event comes BEFORE the switch: a run killed in between is put back by the
        # next entry point (restore_pending), so the operator's work is never left out
        L.transact(lambda s: ledger.event("rollback_point", {"repo": c["repo"], "tree": cur,
                                                             "why": VERIFY_WHY, "verify": tree}))
        gitx.rollback(wt, c["objdir"], c["index"], tree)
    try:
        for chk in _check_list(home, c["repo"]):
            ev = checks.run(home, c["repo"], chk["id"], wt, tree=tree, environ=environ)
            data = {k: ev[k] for k in ("repo", "id", "exit", "timed_out", "duration_s", "tree",
                                       "log_hash")}
            L.transact(lambda s, data=data: ledger.event("check_run", dict(data, phase="ship")))
            if ev["exit"] != 0 or ev["timed_out"]:
                return False, checks.excerpt(ev)
        return True, ""
    finally:
        if moved:
            gitx.rollback(wt, c["objdir"], c["index"], cur)
            L.transact(lambda s: ledger.event("reconciled", {"phase": "verify", "tree": cur,
                                                             "how": "work tree put back"}))


VERIFY_WHY = "checks on a committed tree"


def restore_pending(home, L):
    """If a run was killed while the work tree held a committed tree for its checks,
    put the work tree back to the rollback point taken before the switch. Called
    first by every entry point that touches the feature's work tree. Returns True
    if it restored."""
    st = L.view().state
    pend = st.get("verify_pending")
    if not pend or st["feature"] is None or not st.get("repo"):
        return False
    c = stop.repo_context(home, st)
    if (c["worktree"] / ".git").exists():
        gitx.rollback(c["worktree"], c["objdir"], c["index"], pend["point"])
    L.transact(lambda s: ledger.event("reconciled", {"phase": "verify", "tree": pend["point"],
                                                     "how": "work tree put back after a kill"})
               if s.get("verify_pending") else None)
    return True


def change_commit(home, st, c, tip):
    """Is `tip` a commit of this change (17.4 commit detection)? All must hold:
    - the base commit is an ancestor of tip (the branch grew from where janus left it);
    - tip is not contained in the base ref (a fast-forward to upstream is not a commit
      of the change, nor is anything already on the default branch);
    - against the merge base of tip and the base ref, tip changes at least one path
      the evaluated change touches. A merge of upstream into the branch, with the
      change still uncommitted, changes none of them, so it is not the change either.
    """
    from janus import workspace
    base = (st["bases"].get(c["repo"]) or {}).get("commit")
    co = c["checkout"]
    if not base or not tip or tip == base or not gitx.ok(["merge-base", "--is-ancestor", base, tip], co):
        return False
    ws = store.read_json(home.workspace_json, "workspace") or {}
    rec = next((r for r in ws.get("repos", []) if r["id"] == c["repo"]), None)
    upstream = gitx.rev(co, workspace.base_ref(rec)) if rec else None
    fork = base
    if upstream:
        if gitx.ok(["merge-base", "--is-ancestor", tip, upstream], co):
            return False
        fork = gitx.run(["merge-base", tip, upstream], co, check=False).strip() or base
    ev_tree = (st.get("evaluated") or {}).get("tree")
    base_tree = gitx.rev(co, base + "^{tree}")
    if not ev_tree or not base_tree:
        return False
    paths_ = {p for _, p in gitx.diff_names(co, c["objdir"], c["index"], base_tree, ev_tree)}
    moved = {p for _, p in gitx.diff_names(co, c["objdir"], c["index"],
                                            gitx.rev(co, fork + "^{tree}"), tip + "^{tree}")}
    return bool(paths_ & moved)


def commit_timeout(home, repo):
    """`commit.timeout_s` of the repo, capped so the Bash hook entry covers it (7.1)."""
    ws = store.read_json(home.workspace_json, "workspace") or {}
    r = next((x for x in ws.get("repos", []) if x["id"] == repo), {})
    t = int((r.get("commit") or {}).get("timeout_s") or COMMIT_TIMEOUT_S)
    return max(1, min(t, COMMIT_TIMEOUT_MAX))


# --- janus commit ------------------------------------------------------------------------

def commit_request(payload, ctx, args):
    """requests HANDLERS['commit']: `janus commit <feature> <repo>` (17.4)."""
    got = _open(payload, ctx, args, "commit", "<bound feature> <repo>", 2)
    if isinstance(got, Decision):
        return got, ""
    lease, home, L = got
    restore_pending(home, L)
    st = L.view().state
    repo = args[1]
    try:
        if st["stage"] == "ship_prep" and not st["park"] and st["to_verify"] and repo == st["repo"]:
            return Decision(), _with_eval(home, L, _verify(ctx.environ, home, L, st, ctx.remaining))
        box = {}

        def guard(s):  # step 1, with 17.1 read inside the transaction
            machine.commit_check(s, repo)
            try:
                c = box["c"] = stop.repo_context(home, s)
            except (KeyError, StopIteration, OSError) as e:
                raise machine.Refused("repo %s is not set up on this machine (%s)" % (repo, e))
            if not (c["worktree"] / ".git").exists():
                raise machine.Refused("the work tree %s is missing" % c["worktree"])
            b = gitx.head_branch(c["worktree"])
            if b is None or b == c["default"] or b != c["branch"]:
                raise machine.Refused("the work tree is on %s, not %s" % (
                    b or "a detached HEAD", c["branch"]))
            return []
        try:
            L.transact(guard)
        except machine.Refused as e:
            return Decision.deny("janus: commit refused: %s. Next: %s." % (
                e, machine.next_action(st).text)), ""
        return Decision(), _with_eval(home, L, _commit(ctx.environ, home, L, L.view().state,
                                                       box["c"], ctx.remaining))
    except OutOfTime as e:
        return Decision(), _out(L, "janus: stopped before %s to stay inside the hook's time box; "
                                "run `janus commit %s %s` again to continue" % (e, args[0], repo))


def _commit(environ, home, L, st, c, remaining):
    lines, wt, ev_tree = [], c["worktree"], st["evaluated"]["tree"]
    # 0. a commit already on the branch: a run killed after `git commit` landed, or the
    # operator committed by hand. Recognise it instead of committing again.
    tip, base = gitx.rev(wt, "HEAD"), (st["bases"].get(c["repo"]) or {}).get("commit")
    if tip and tip != (st["shipped"] or {}).get("commit") and change_commit(home, st, c, tip):
        by = "janus" if st["commit_inflight"] else "operator"
        lines.append("commit %s is already on %s (by %s)" % (tip[:12], c["branch"], by))
        _record(environ, home, L, c, tip, by, remaining, lines)
        return _out(L, "janus: found the commit on %s" % c["branch"], lines)
    lock = gitx.git_path(wt, "index.lock")
    if os.path.exists(lock):
        try:
            age = time.time() - os.stat(lock).st_mtime
        except OSError:
            age = 0
        if age > commit_timeout(home, c["repo"]) + KILL_GRACE_S + MARGIN_S:  # nothing alive holds it
            text = ("git's index lock %s is %d s old, older than any commit janus runs: a git "
                    "process was killed and left it. If no git command is running in that work "
                    "tree, delete the file, then choose Try again." % (lock, age))[:EXCERPT]
            L.transact(lambda s: machine.commit_failed(s, repo=c["repo"], excerpt_hash=_sha(text),
                                                       detail={"text": text}))
            return _out(L, "janus: a stale index lock blocks the commit", [text])
        return _out(L, "janus: a git process holds the work tree's index (an earlier commit may "
                    "still be running); run `janus commit %s %s` again in a minute" % (
                        st["slug"], c["repo"]))
    # the message must be the one the approved diff card showed (9.3)
    msg = message_path(home, st)
    gate = "diff" if not machine.is_feature(st) else ("ship" if "ship" in st["cards"] else "slice")
    shown = ((st["cards"].get(gate) or {}).get("artifacts") or {}).get("message")
    if shown is None or _file_hash(msg) != shown:
        L.transact(machine.message_changed)
        return _out(L, "janus: the commit message is not the one the diff card showed; the diff "
                    "card is issued again, nothing committed")
    choice = st.get("park_choice")
    if choice == machine.RESTORE:  # the changed_since_evaluation card's answer
        point = _snapshot(home, st, c)
        L.transact(lambda s: ledger.event("rollback_point", {"repo": c["repo"], "tree": point,
                                                             "why": "restore the evaluated tree"}))
        if provision.in_place(st):  # only the builder's paths go back (11)
            from janus import inplace
            gitx.restore_paths(wt, c["objdir"], c["index"], ev_tree, inplace.mine(home, st))
        else:
            gitx.rollback(wt, c["objdir"], c["index"], ev_tree)
        L.transact(lambda s: ledger.event("reconciled", {"phase": "ship", "tree": ev_tree,
                                                         "how": "restored"}))
        lines.append("restored the evaluated tree (rollback point %s kept)" % point[:12])
    elif choice == machine.RERUN:
        _need(remaining, checks_budget(home, c["repo"]), "re-running the checks")
        now = _snapshot(home, st, c)
        green, text = _run_checks(environ, home, L, st, c, now)
        if not green:
            L.transact(lambda s: machine.commit_blocked(s, repo=c["repo"], reason="check_failed",
                                                        detail={"text": text}))
            return _out(L, "janus: the checks failed on the changed tree; nothing committed")
        base_tree = gitx.rev(wt, base + "^{tree}")
        rows = gitx.numstat(wt, c["objdir"], c["index"], base_tree, now)
        files, nlines = len(rows), sum(a + r for _, a, r in rows)
        caps = machine.S_CAPS
        # the green tree is adopted as evaluated either way, so the diff card shows and
        # binds the same tree (over the caps: `Raise the cap` reviews it, as in build)
        L.transact(lambda s: ledger.event("reconciled", {
            "phase": "ship", "tree": now, "adopt": True, "how": "re-run", "files": files,
            "lines": nlines, "diff": [list(r) for r in rows[:50]]}))
        if files > caps["files"] or nlines > caps["lines"]:
            text = "%d files, %d changed lines; a small fix allows %d files, %d lines." % (
                files, nlines, caps["files"], caps["lines"])
            L.transact(lambda s: machine.commit_blocked(s, repo=c["repo"], reason="resize", detail={
                "over_caps": True, "files": files, "lines": nlines, "text": text}))
            return _out(L, "janus: the changed tree is over the small-fix caps; nothing committed")
        ev_tree = now
        lines.append("checks green on the changed tree; it is the evaluated tree now")
    # 2. the tree to commit is the evaluated tree
    now = _snapshot(home, st, c)
    if now != ev_tree:
        changed = [p for _, p in gitx.diff_names(wt, c["objdir"], c["index"], ev_tree, now)]
        text = "Changed after the checks ran: %s%s" % (", ".join(changed[:10]),
                                                       " …" if len(changed) > 10 else "")
        L.transact(lambda s: machine.commit_blocked(s, repo=c["repo"],
                                                    reason="changed_since_evaluation",
                                                    detail={"text": text}))
        return _out(L, "janus: the work tree is not the evaluated tree; nothing committed", lines)
    floor = min(MIN_COMMIT_S, commit_timeout(home, c["repo"]))
    _need(remaining, 60 + floor + KILL_GRACE_S, "staging and the commit")
    # 3. stage, in the work tree's own index. In place: nothing but the change (17.2):
    # the operator's own staged work is never committed with it
    if provision.in_place(st):
        from janus import inplace
        staged = gitx.staged_changes(wt)
        if staged:
            text = ("your checkout has staged changes (%s); janus commits nothing but the "
                    "change. Unstage them or commit them yourself, then choose Try again."
                    % ", ".join(staged[:8]))
            L.transact(lambda s: machine.commit_failed(s, repo=c["repo"], excerpt_hash=_sha(text),
                                                       detail={"text": text}))
            return _out(L, "janus: staged changes in your checkout; nothing committed", [text])
        mine = inplace.mine(home, st)
        if mine:
            try:
                gitx.run(["add", "-A", "--"] + mine, wt, timeout=60, extra_env=inplace.LITERAL)
            except gitx.GitError as e:
                text = ("staging the change failed: %s" % e)[:EXCERPT]
                L.transact(lambda s: machine.commit_failed(s, repo=c["repo"],
                                                           excerpt_hash=_sha(text),
                                                           detail={"text": text}))
                return _out(L, "janus: could not stage the change; nothing committed", [text])
    else:
        gitx.run(["add", "-A", "--", "."], wt, timeout=60)
    # the commit's time box is what is left after staging (add + commit + grace fit, 7.1)
    timeout = min(commit_timeout(home, c["repo"]), remaining() - KILL_GRACE_S - MARGIN_S)
    if timeout < floor:
        raise OutOfTime("the commit")
    # 4. rollback point, then the commit with the repo's own hooks
    L.transact(lambda s: ledger.event("rollback_point", {"repo": c["repo"], "tree": now,
                                                         "why": "commit"}))
    old = gitx.rev(wt, "HEAD")
    code, output, timed_out = gitx.commit(wt, msg, timeout=timeout, grace=KILL_GRACE_S,
                                          base_env=environ)
    new = gitx.rev(wt, "HEAD")
    # 5. read the result
    parent = gitx.rev(wt, "HEAD^") if new and new != old else None
    if new == old or parent != old:
        excerpt = ("timed out after %d s\n" % timeout if timed_out else "") + output.strip()
        excerpt = (excerpt or "git commit exited %s" % code)[:EXCERPT]
        L.transact(lambda s: machine.commit_failed(s, repo=c["repo"], excerpt_hash=_sha(excerpt),
                                                   detail={"text": excerpt}))
        return _out(L, "janus: the commit did not go through", [excerpt.splitlines()[0]])
    _record(environ, home, L, c, new, "janus", remaining, lines)
    who = gitx.config_get(wt, "user.name") or "your git identity"
    if c["remotes"] and L.view().state["stage"] != "done":  # done: the eval card says it
        lines.append("janus never pushes; when ready: git push -u %s %s" % (c["remotes"][0],
                                                                           c["branch"]))
    return _out(L, "janus: committed %s as %s on %s" % (new[:12], who, c["branch"]), lines)


def _record(environ, home, L, c, commit, by, remaining, lines):
    """Record a commit on the branch: equal to the evaluated tree is done; a different
    tree re-runs the checks on it, now if they fit in the time left, else on the
    next `janus commit` (commit_detected)."""
    st = L.view().state
    tree = gitx.rev(c["worktree"], commit + "^{tree}")
    try:
        if tree == st["evaluated"]["tree"]:
            L.transact(lambda s: machine.commit_seen(s, repo=c["repo"], commit=commit,
                                                     tree_matches=True, tree=tree, by=by))
            return
        if remaining() < checks_budget(home, c["repo"]) + MARGIN_S:
            L.transact(lambda s: machine.commit_detected(s, repo=c["repo"], commit=commit,
                                                         tree=tree, by=by))
            lines.append("the committed tree differs; its checks run on the next `janus commit`")
            return
        green, text = _run_checks(environ, home, L, st, c, tree)
        L.transact(lambda s: machine.commit_seen(s, repo=c["repo"], commit=commit,
                                                 tree_matches=False, checks_green=green,
                                                 tree=tree, detail={"text": text}, by=by))
        lines.append("the committed tree differs (a hook changed it?); the checks re-ran on it: "
                     "%s" % ("green" if green else "red"))
    except machine.Refused as e:  # e.g. the prompt-time detection recorded it first
        lines.append("not recorded again: %s" % e)


def _verify(environ, home, L, st, remaining):
    """A commit on the branch with a tree other than the evaluated one: the checks
    re-run on the committed tree (17.4, commit detection). Green is done; red parks."""
    c = stop.repo_context(home, st)
    tv = st["to_verify"]
    _need(remaining, checks_budget(home, c["repo"]), "re-running the checks")
    green, text = _run_checks(environ, home, L, st, c, tv["tree"])
    try:
        L.transact(lambda s: machine.commit_seen(
            s, repo=c["repo"], commit=tv["commit"], tree_matches=False, checks_green=green,
            tree=tv["tree"], detail={"text": text}, by=tv.get("by") or "operator"))
    except machine.Refused as e:
        return _out(L, "janus: commit %s not recorded: %s" % (tv["commit"][:12], e))
    return _out(L, "janus: checks on commit %s: %s" % (tv["commit"][:12], "green" if green else "red"))


# --- commit detection (UserPromptSubmit) ---------------------------------------------------

def detect(environ, lease, sid):
    """At the operator's prompt: has a commit appeared on the feature branch? Also
    while a commit_failed or changed_since_evaluation park is pending (a commit
    resolves it). Returns the line to show, or None. Never raises."""
    if not lease.get("feature"):
        return None
    home = session.home_of(lease, environ)
    L = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD, session=sid, actor="main")
    st = L.view().state
    if st["feature"] is None or st["stage"] != "ship_prep":
        return None
    if st["park"] and st["park"]["reason"] not in machine.SHIP_PARKS:
        return None
    try:
        c = stop.repo_context(home, st)
        if restore_pending(home, L):
            st = L.view().state
        tip = gitx.rev(c["checkout"], "refs/heads/" + c["branch"])
        known = {(st["bases"].get(c["repo"]) or {}).get("commit"),
                 (st["shipped"] or {}).get("commit"), (st["to_verify"] or {}).get("commit")}
        if not tip or tip in known:
            return None
        if not change_commit(home, st, c, tip):
            return None  # e.g. a fast-forward to upstream: not a commit of the change
        by = "janus" if st["commit_inflight"] else "operator"  # a `janus commit` in flight
        tree = gitx.rev(c["checkout"], tip + "^{tree}")
        if tree == (st.get("evaluated") or {}).get("tree"):
            L.transact(lambda s: machine.commit_seen(s, repo=c["repo"], commit=tip, tree_matches=True,
                                                     tree=tree, by=by))
            return "commit %s holds the evaluated tree; %s is done" % (tip[:12], st["slug"])
        L.transact(lambda s: machine.commit_detected(s, repo=c["repo"], commit=tip, tree=tree, by=by))
        return "commit %s is not the evaluated tree; the checks re-run on it" % tip[:12]
    except Exception:  # detection must never break the operator's prompt
        return None


# --- janus ship ----------------------------------------------------------------------------

def ship_request(payload, ctx, args):
    """requests HANDLERS['ship']: the message and the commands to commit by hand."""
    got = _open(payload, ctx, args, "ship", "<bound feature>", 1)
    if isinstance(got, Decision):
        return got, ""
    lease, home, L = got
    st = L.view().state
    if st["park"] or st["stage"] not in ("diff_review", "ship_prep") or not st.get("evaluated"):
        return Decision.deny("janus: nothing to ship yet (stage %s%s). Next: %s." % (
            st["stage"], ", parked" if st["park"] else "", machine.next_action(st).text)), ""
    st = prep(ctx.environ, home, L, ctx.remaining)
    c = stop.repo_context(home, st)
    path = message_path(home, st)
    text = (_read(path) or "").rstrip()
    notes = digest_notes(home, st)
    out = ["janus: commit message for %s (%s):" % (c["repo"], path), "", text, ""]
    out += ["%s: %s" % (k.capitalize(), v) for k, v in sorted(notes.items())]
    out += ["To commit by hand:", "  cd '%s'" % c["worktree"], "  git add -A",
            "  git commit -F '%s'" % path,
            "Then send any prompt; janus compares the commit with the evaluated tree."]
    if c["remotes"]:
        out.append("Janus never pushes; when ready: git push -u %s %s" % (c["remotes"][0],
                                                                         c["branch"]))
    return Decision(), "\n".join(out) + "\n"


# --- janus clean and abandon (17.5) ----------------------------------------------------------

def clean_request(payload, ctx, args):
    """requests HANDLERS['clean']. Every step is idempotent, and the ledger says what
    is left, so a run killed half way is finished by the next one."""
    got = _open(payload, ctx, args, "clean", "<bound feature>", 1)
    if isinstance(got, Decision):
        return got, ""
    lease, home, L = got
    sid, slug = payload.get("session_id"), lease["feature"]
    if not home.feature(slug).ledger.exists():
        if (home.path / "features" / ".archive" / slug).exists():  # archived, lease left bound
            _unbind(ctx.environ, sid, lease)
            return Decision(), "janus: %s is archived; this session is unbound from it.\n" % slug
        return Decision.deny("janus: no feature %s." % slug), ""
    restore_pending(home, L)
    st = L.view().state
    if st["stage"] not in machine.TERMINAL:
        return Decision.deny("janus: `janus clean` is for a done or abandoned feature (stage %s); "
                             "Abandon is on every park card. Next: %s." % (
                                 st["stage"], machine.next_action(st).text)), ""
    if machine.live_orders(st):
        return Decision.deny("janus: an order is live; wait for the agent."), ""
    if st["stage"] == "abandoned":
        if st["cleaned"]:  # killed after the cleaned event: archive and unbind remain
            return Decision(), _archive(ctx.environ, home, st, lease, sid, [])
        if provision.in_place(st) and st.get("bases"):  # 17.2: keep or roll back, asked
            c = st["cards"].get(IN_PLACE_GATE) or {}
            if c.get("status") != "passed":
                if machine.pending_gate(st) != IN_PLACE_GATE:
                    from janus import inplace
                    mine = inplace.mine(home, st)
                    text = ("Abandoned in place in your checkout. The builder's changes: %s. Keep "
                            "them, or roll them back (a rollback point is taken first)? Your "
                            "branch is not touched." % (", ".join(mine[:10]) or "none"))
                    L.transact(lambda s: machine.issue_card(s, IN_PLACE_GATE, kind="confirm",
                                                            labels=IN_PLACE_LABELS,
                                                            detail={"text": text}))
                return Decision(), "janus: a card is pending: call AskUserQuestion.\n"
        return Decision(), _clean(ctx.environ, home, L, st, lease, sid)
    if st["cleaned"] or not st.get("bases") or not st.get("repo") or provision.in_place(st):
        return Decision.deny("janus: nothing to clean for %s." % slug), ""
    if st["clean_choice"] != machine.CLEAN_LABELS[0]:
        if machine.pending_gate(st) != "clean":
            text = ("Remove the work tree of %s? Its branch %s stays, with its commits; while the "
                    "work tree exists the branch cannot be checked out in your checkout." % (
                        slug, stop.repo_context(home, st)["branch"]))
            L.transact(lambda s: machine.issue_card(s, "clean", kind="confirm",
                                                    labels=machine.CLEAN_LABELS,
                                                    detail={"text": text}))
        return Decision(), "janus: a clean card is pending: call AskUserQuestion.\n"
    return Decision(), _clean(ctx.environ, home, L, st, lease, sid)


def drop_registration(checkout, wt):
    """The work tree directory is gone but the checkout still lists it: remove that
    one registration (what `git worktree prune` would do for it, and only for it)."""
    common = gitx.common_dir(checkout)
    reg = os.path.join(common, "worktrees")
    try:
        names = os.listdir(reg)
    except OSError:
        return False
    for name in names:
        try:
            with open(os.path.join(reg, name, "gitdir"), encoding="utf-8") as f:
                gd = f.read().strip()
        except OSError:
            continue
        if os.path.normpath(os.path.dirname(gd)) == os.path.normpath(os.fspath(wt)):
            shutil.rmtree(os.path.join(reg, name))
            try:
                os.rmdir(reg)  # leave no empty worktrees/ behind
            except OSError:
                pass
            return True
    return False


def _clean(environ, home, L, st, lease, sid):
    abandon = st["stage"] == "abandoned"
    lines, kept = [], None
    if st.get("repo"):  # a feature abandoned before its repo was resolved has nothing in git
        kept, failed = _clean_repo(home, L, st, abandon, lines)
        if failed:
            return failed
    L.transact(lambda s: machine.cleaned(s, repo=st.get("repo"), removed=bool(lines),
                                         branch_kept=kept)
               if not s["cleaned"] else None)
    if not abandon:
        return "janus: cleaned %s\n%s" % (st["slug"], "".join("  %s\n" % l for l in lines))
    return _archive(environ, home, st, lease, sid, lines)


IN_PLACE_GATE = "abandon_in_place"
IN_PLACE_LABELS = ("Keep the changes", "Roll back the change")


def _clean_in_place(home, L, st, lines):
    """17.2 in-place abandon: the branch is the operator's and is never touched."""
    from janus import inplace
    c = stop.repo_context(home, st)
    choice = (st["cards"].get(IN_PLACE_GATE) or {}).get("option")
    if choice == IN_PLACE_LABELS[1]:
        mine = inplace.mine(home, st)
        point = fresh.snapshot_tree(home, st["slug"], c["repo"], c["worktree"])
        L.transact(lambda s: ledger.event("rollback_point", {"repo": c["repo"], "tree": point,
                                                             "why": "abandon"}))
        base = (st["bases"].get(c["repo"]) or {}).get("commit")
        if mine:
            gitx.restore_paths(c["worktree"], c["objdir"], c["index"], base, mine)
        lines.append("rolled back %s (rollback point %s kept)" % (", ".join(mine) or "nothing",
                                                                  point[:12]))
    else:
        lines.append("kept the changes in your checkout")
    return None, None


def _clean_repo(home, L, st, abandon, lines):
    """The git side of clean, each step idempotent. Returns (branch kept, failure text)."""
    if provision.in_place(st):
        return _clean_in_place(home, L, st, lines) if abandon else (None, None)
    c = stop.repo_context(home, st)
    wt, kept = c["worktree"], None
    # 1. the work tree (idempotent: absent is done)
    if (wt / ".git").exists():
        try:
            gitx.worktree_remove(c["checkout"], wt, force=abandon)
        except gitx.GitError as e:
            L.transact(lambda s: ledger.event("clean_failed", {"repo": c["repo"], "why": str(e)}))
            return None, "janus: could not remove %s: %s\nnothing removed; commit or discard " \
                         "what is there, then run `janus clean %s` again\n" % (wt, e, st["slug"])
        lines.append("removed the work tree %s" % wt)
    elif drop_registration(c["checkout"], wt):
        lines.append("removed the stale registration of %s" % wt)
    try:
        wt.parent.rmdir()  # wt/<slug>/, now empty
    except OSError:
        pass
    # 2. the branch, on abandon: deleted only while it is still at the base
    if abandon:
        tip = gitx.rev(c["checkout"], "refs/heads/" + c["branch"])
        base = (st["bases"].get(c["repo"]) or {}).get("commit")
        if tip and tip == base:
            gitx.run(["update-ref", "-d", "refs/heads/" + c["branch"], base], c["checkout"])
            lines.append("deleted the branch %s (it had no commits)" % c["branch"])
        elif tip:
            kept = c["branch"]
            lines.append("kept the branch %s: it has commits (%s)" % (c["branch"], tip[:12]))
    # 3. snapshot files of this feature; the repo's snapshot objects only when no other
    # feature (open or done) is left that might roll back to them
    if abandon:
        try:
            os.unlink(c["index"])
        except OSError:
            pass
        if not _repo_in_use(home, c["repo"], st["slug"]):
            shutil.rmtree(c["objdir"], ignore_errors=True)
    return kept, None


def _repo_in_use(home, repo, slug):
    fdir = home.path / "features"
    try:
        dirs = [p for p in fdir.iterdir() if p.is_dir() and not p.name.startswith(".")]
    except OSError:
        return False
    for d in dirs:
        if d.name == slug:
            continue
        s = ledger.Ledger(home.feature(d.name), fold=machine.FOLD).view().state
        if s.get("repo") == repo:
            return True
    return False


def _archive(environ, home, st, lease, sid, lines):
    """Abandon's last steps: archive features/<slug>/, then unbind the session."""
    fp = home.feature(st["slug"])
    src = fp.dir
    if src.exists():
        dst = src.parent / ".archive" / st["slug"]
        n = 2
        while dst.exists():
            dst, n = src.parent / ".archive" / ("%s-%d" % (st["slug"], n)), n + 1
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dst)
        lines.append("archived the feature under %s" % dst)
        try:
            os.unlink(fp.snapshot_cache)
        except OSError:
            pass
    _unbind(environ, sid, lease)
    return "janus: abandoned %s\n%snext: type /janus <what to change>\n" % (
        st["slug"], "".join("  %s\n" % l for l in lines))


def _unbind(environ, sid, lease):
    from janus import intake
    intake._set_lease(environ, sid, lease, feature=None)


def release_check(environ, lease, sid):
    """6.2, P6-05: in awaiting_external, has the shipped provider commit reached the
    provider's base ref? By ancestry (a merge or fast-forward), by patch-id (a rebase
    merge, `git cherry`), or by tree (a squash merge of exactly that change). Starts a
    background fetch of the provider first (never waits). Returns a line, or None."""
    if not lease.get("feature"):
        return None
    home = session.home_of(lease, environ)
    L = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD, session=sid, actor="main")
    st = L.view().state
    if st.get("stage") != "awaiting_external" or st.get("park") or not st.get("awaiting"):
        return None
    try:
        fetch.start_all(home, lease.get("workspace"), [st["repo"]], environ=environ)
    except Exception:
        pass
    try:
        from janus import workspace
        c = stop.repo_context(home, st)
        ws = store.read_json(home.workspace_json, "workspace") or {}
        rec = next(r for r in ws["repos"] if r["id"] == st["repo"])
        base = gitx.rev(c["checkout"], workspace.base_ref(rec))
        commit = st["awaiting"].get("commit")
        if not base or not commit:
            return None
        how = None
        if gitx.ok(["merge-base", "--is-ancestor", commit, base], c["checkout"]):
            how = "ancestry"
        else:
            cherry = gitx.run(["cherry", base, commit], c["checkout"], check=False)
            if cherry.strip() and all(l.startswith("-") for l in cherry.splitlines() if l.strip()):
                how = "patch-id"
            else:
                tree = gitx.rev(c["checkout"], commit + "^{tree}")
                recent = gitx.run(["log", "-n", "50", "--format=%T", base], c["checkout"], check=False)
                if tree and tree in recent.split():
                    how = "tree"
        if how is None:
            return None
        L.transact(lambda s: machine.release_seen(s, how=how) if s.get("stage") == "awaiting_external"
                   else None)
        return "the provider release of %s is on its base (%s)" % (st["repo"], how)
    except (gitx.GitError, StopIteration, KeyError, machine.Refused):
        return None
