"""Cards (spec 9): construction, show, capture, epochs, void (P1-13).

A card is issued as a ledger event (gate, epoch, kind, labels, detail). Its
content is built when the main session calls AskUserQuestion: PreToolUse builds
it from the issued record and live state, stores it under local/cards/, appends
card_shown with the card's hash and the artifact hashes it is about, and replaces
the tool's input with it (updatedInput only: with `allow` the dialog is skipped,
probe 0.2). PostToolUse accepts the answer only if the tool input is the card
that was shown, the artifacts still hash the same, and the value is one of the
card's labels; free text never approves; no answer leaves the gate pending.

Cards before any feature (register, intake) live in the workspace ledger.
"""
import hashlib
import json
import os

from janus import ledger, machine, paths, render, store
from janus import checks as checks_mod
from janus.hook.decision import Decision

# gate -> fn(environ, home, state) -> {name: hash}: what a card is about. A change
# between show and answer voids the card (9.3).
ARTIFACTS = {}
# generic gate -> fn(environ, home, lease, option, answers, sid, record) -> status
# text: acts on an answer (register, intake; confirm: per verb).
ON_ANSWER = {}


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _workdir(home, state):
    from janus import provision
    return provision.workdir(home, state)


def file_hash(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _register_artifacts(environ, home, state):
    from janus import workspace
    return {"draft": file_hash(workspace.draft_path(home))}


ARTIFACTS["register"] = _register_artifacts


def _repo_path(home, repo):
    loc = store.read_json(home.workspace_local_json, "workspace_local") or {}
    return ((loc.get("repos") or {}).get(repo) or {}).get("path")


def _setup_artifacts(environ, home, state):
    from janus import checks
    return {"checks": checks.proposal_hash(home, state["repo"])}


def _setup_detail(environ, home, state):
    """The checks the card shows: the staged proposal, staged from the repo's
    manifests the first time (12)."""
    from janus import checks
    repo = state["repo"]
    note = None
    if state.get("park_choice") == "Raise the time box":  # check_hung (6.3): re-stage longer
        rec = checks.approved(home, repo)
        if checks.staged(home, repo)["checks"] == rec["checks"]:  # once, not on every show
            raised = [dict(c, timeout_s=min(c["timeout_s"] * 2, checks.MAX_TIMEOUT_S))
                      for c in rec["checks"]]
            checks.stage(home, repo, raised, rec.get("copy"))
        note = "Time boxes doubled, up to %d s (a longer box needs probe 0.7 run again)." % \
            checks.MAX_TIMEOUT_S
    doc = checks.ensure_staged(home, repo, _repo_path(home, repo))
    out = {"repo": repo, "checks": [c["argv"] for c in doc["checks"]], "copy": doc["copy"],
           "timeouts": [c["timeout_s"] for c in doc["checks"]]}
    if note:
        out["note"] = note
    return out


def _setup_answered(environ, home, lease, state, option, answers):
    if option == "Approve":
        from janus import checks
        checks.approve(home, state["repo"], state["cards"]["setup"]["artifacts"].get("checks"))


def _diff_detail(environ, home, state):
    """The evaluated diff (task_done evidence), the branch it is on, and the drafted
    commit message's first line (ship.prep, run just before)."""
    from janus import provision
    ev = state.get("evaluated") or {}
    try:
        branch, _ = provision.branch_for(home, state["repo"], state["slug"])
    except provision.ProvisionError:
        branch = "?"
    if provision.in_place(state):  # 17.2: the operator's own branch
        branch = state.get("in_place_branch") or branch
    from janus import ship
    return dict({"files": [list(r) for r in (ev.get("diff") or [])], "branch": branch,
                 "message": state.get("message_first_line", ""),
                 "checkout_changed": list(state.get("checkout_changed") or []),
                 "judge": state.get("judge"),
                 "conductor": state.get("conductor_drift")},
                **ship.digest_notes(home, state))


def _diff_artifacts(environ, home, state):
    """The work tree and the commit message as they are at show time: an edit to
    either before the answer voids the card."""
    from janus import fresh, gitx
    wt = _workdir(home, state)
    msg = file_hash(home.ship_message(state["slug"], state["repo"]))
    try:
        from janus import provision
        if provision.in_place(state):  # in place only the builder's paths are the artifact
            from janus import inplace, stop
            return {"tree": inplace.snapshot(home, state, stop.repo_context(home, state)),
                    "message": msg}
        return {"tree": fresh.snapshot_tree(home, state["slug"], state["repo"], wt), "message": msg}
    except (gitx.GitError, OSError):
        return {"tree": None, "message": msg}


def _diff_before_show(environ, home, L, remaining=None):
    from janus import ship
    ship.prep(environ, home, L, remaining)


ARTIFACTS["setup"] = _setup_artifacts
ARTIFACTS["diff"] = _diff_artifacts
ARTIFACTS["ship"] = _diff_artifacts   # the feature path's commit is asked on the ship card
ARTIFACTS["slice"] = _diff_artifacts  # or on the last slice card (Approve and commit)


def _register_detail(environ, home, state):
    from janus import intake
    return intake.register_detail(environ, home, state)


def _on_register(*a):
    from janus import intake
    return intake.on_register(*a[:6])


def _on_intake(*a):
    from janus import intake
    return intake.on_intake(*a)


ON_ANSWER.update(register=_on_register, intake=_on_intake)
# gate -> fn(environ, home, state) -> dict merged into the issued detail at show time
DETAIL = {"setup": _setup_detail, "diff": _diff_detail, "register": _register_detail}
# gate -> fn(environ, home, Ledger): work due before the card is built (ship prep)
BEFORE_SHOW = {"diff": _diff_before_show, "ship": _diff_before_show,  # 17.4: the message
               "slice": _diff_before_show}
# machine gate -> fn(environ, home, lease, state before the answer, option, answers):
# side effects of an answer that the pure machine cannot do
def _hand_edit_artifacts(environ, home, state):
    """The work tree at show time: a further edit before the answer voids the card."""
    from janus import fresh, gitx
    try:
        return {"tree": fresh.snapshot_tree(home, state["slug"], state["repo"],
                                            _workdir(home, state))}
    except (gitx.GitError, OSError):
        return {"tree": None}


def _hand_edit_answered(environ, home, lease, state, option, answers):
    """Exclude: rollback point, then the work tree goes back to the last snapshot (11)."""
    if option != machine.EXCLUDE_EDIT:
        return
    from janus import fresh, gitx, stop
    d = state["cards"]["hand_edit"].get("detail") or {}
    ctx = stop.repo_context(home, state)
    L = ledger.Ledger(home.feature(state["slug"]), fold=machine.FOLD)
    point = fresh.snapshot_tree(home, state["slug"], ctx["repo"], ctx["worktree"])
    L.transact(lambda s: ledger.event("rollback_point", {"repo": ctx["repo"], "tree": point,
                                                         "why": "hand_edit"}))
    gitx.rollback(ctx["worktree"], ctx["objdir"], ctx["index"], d["last"])


ARTIFACTS["hand_edit"] = _hand_edit_artifacts
# --- feature-path gates (6.2, 9.1; P3-01) ----------------------------------------
# The spec card approves spec.md; the plan card the slice's design.md, slices.json and
# tasks.jsonl. What they hash is what an approval keeps under local/approved/ (9.3),
# so `Restore the approved version` has something to restore.

GATE_FILES = {"spec": ("spec.md",), "plan": ("design.md", "slices.json", "tasks.jsonl")}


def _gate_artifacts(gate):
    def arts(environ, home, state):
        fdir = home.feature(state["slug"]).dir
        return {n: {"path": n, "hash": file_hash(fdir / n), "gate": gate}
                for n in GATE_FILES[gate] if (fdir / n).exists()}
    return arts


def _spec_detail(environ, home, state):
    from janus import drafts
    path = home.feature(state["slug"]).spec
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    reqs = [m.group(1) for m in map(drafts.REQ_LINE.match, text.splitlines()) if m]
    head = next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("#")), "")
    return {"path": str(path), "title": head, "requirements": len(reqs),
            "lines": len(text.splitlines())}


def _plan_detail(environ, home, state):
    fdir = home.feature(state["slug"]).dir
    try:
        tasks = [l for l in (fdir / "tasks.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    except OSError:
        tasks = []
    where = []
    repo = state.get("repo")
    if repo and repo not in (state.get("bases") or {}):  # 17.2: a repo entering build for the first time
        try:
            from janus import provision
            branch, _ = provision.in_place_eligible(home, repo)
        except Exception:
            branch = None
        if branch:
            where.append({"repo": repo, "branch": branch})
    obl = [o for o in state.get("obligations") or [] if not o.get("acknowledged")]
    return {"path": str(fdir / "design.md"), "tasks": len(tasks), "size": state.get("size"),
            "slice": state.get("slice"), "where": where[:3], "obligations": obl,
            "reopens": {t: v for t, v in (state.get("reopens") or {}).items()
                        if t in set(state.get("plan", {}).get(str(state.get("slice"))) or [])},
            "migration_note": state.get("migration_note")}


def _keep_approved(environ, home, lease, state, option, answers):
    gate = "spec" if option == "Approve" and state["stage"] == "spec" else         "plan" if option in machine.GRANTS else None
    if gate is None:
        return
    from janus import recover
    fdir = home.feature(state["slug"]).dir
    for name, a in (state["cards"][gate].get("artifacts") or {}).items():
        # only the bytes that were approved: an edit since the answer is not kept
        # (release then finds the file changed and parks artifact_edited)
        if file_hash(fdir / a["path"]) == a.get("hash"):
            recover.keep_approved(home, state["slug"], name, fdir / a["path"])


ARTIFACTS["spec"] = _gate_artifacts("spec")
ARTIFACTS["plan"] = _gate_artifacts("plan")
def _slice_detail(environ, home, state):
    from janus import provision
    try:
        branch, _ = provision.branch_for(home, state["repo"], state["slug"])
    except Exception:
        branch = "?"
    done = [t for t in (state.get("tasks_done") or [])]
    hits = (state.get("discharges") or {}).get("%s/%s" % (state.get("repo"), state.get("slice")), {})
    findings = None
    if hits is None:  # 14: unknown fan-out or external consumers: never discharged by search
        findings = "Compatibility: consumers unknown; acknowledged with the note: %s" % (
            state.get("migration_note") or "none")
    elif hits:
        findings = "Compatibility: consumers still use changed names: %s. Note: %s" % (
            "; ".join("%s: %s" % (c, ", ".join(h[:3])) for c, h in sorted(hits.items())),
            state.get("migration_note") or "none")
    stale = machine.stale_done(state)
    if stale:  # 4.6: built on a decision undone since
        findings = "Stale: %s built on a decision you have since undone. `Request changes` " \
            "redesigns them.%s" % (", ".join(stale) + (" was" if len(stale) == 1 else " were"),
                                   "\n" + findings if findings else "")
    if state.get("unresolved"):  # converge findings the redesign added no task for
        findings = ("Converge left this open: %s" % state["unresolved"]) + \
            ("\n" + findings if findings else "")
    return {"slice": state.get("slice"), "tasks": done[-12:], "branch": branch,
            "worktree": str(provision.workdir(home, state)), "findings": findings}


def _ship_detail(environ, home, state):
    d = _slice_detail(environ, home, state)
    d["message"] = state.get("message_first_line") or ""
    if d.get("findings"):  # 14: compatibility notes ride on the ship text
        d["message"] = (d["message"] + "\n" + d["findings"]).strip()
    return d


DETAIL.update(spec=_spec_detail, plan=_plan_detail, slice=_slice_detail, ship=_ship_detail)

def _on_verb(*a):
    from janus import verbs
    return verbs.on_confirm(*a)


ON_ANSWER["verb"] = _on_verb
ON_ANSWER["takeover"] = lambda *a: __import__("janus.session", fromlist=["take_over"]).take_over(*a)

AFTER_ANSWER = {"setup": _setup_answered, "hand_edit": _hand_edit_answered,
                "spec": _keep_approved, "plan": _keep_approved}


# --- construction (9.1) ---------------------------------------------------------

def build(rec, state):
    """The tool input for an issued card record."""
    kind, d, labels = rec["kind"], rec.get("detail") or {}, rec["labels"]
    opts = lambda ls, desc=None: [(l, (desc or {}).get(l, "")) for l in ls]
    if kind == "register":
        from janus import render as r
        text = "Janus found these repositories:\n%s\nRegister them?" % r.digest_repos(d.get("rows", []))
        if d.get("note"):
            text = d["note"] + "\n" + text
        qs = [render.question("Register", render.clip(text, render.MAX_QUESTION_CHARS), opts(labels))]
    elif kind == "intake":
        text = "New change: %s\nHow big is it?" % render.clip(d.get("text", ""), 400)
        if d.get("repo"):
            text += " (repo %s)" % d["repo"]
        if d.get("note"):
            text = d["note"] + "\n" + text
        small = "One repo, a few files." + (" Recommended." if d.get("recommend") != "Feature" else "")
        feature = "Planned in slices, with a spec." + (
            " Recommended." if d.get("recommend") == "Feature" else "")
        qs = [render.question("Size", text, opts(labels, {"Small fix": small, "Feature": feature})),
              render.question("Preset", "How much rigour?", opts(["Standard", "Prototype", "Strict"], {
                  "Standard": "Recommended.", "Strict": "Adds a judge on small fixes."})),
              render.question("Delegation", "May janus decide reversible things for you?",
                              opts(["Ask me", "Decide reversible things for me"]))]
        if d.get("in_place_branch"):
            qs.append(render.question("Where", "Where should the change be made?",
                                      opts(["Here, on %s" % d["in_place_branch"], "New worktree"])))
    elif kind == "setup":
        checks = d.get("checks") or []
        lines = ["  " + " ".join(checks_mod.display_argv(c))
                 + ("   (a task may add test names)" if checks_mod.takes_args(c) else "")
                 for c in checks] or ["  (none found: stage one with `set check: <argv>`)"]
        if d.get("copy"):
            lines.append("Copied into each work tree from your checkout: " + ", ".join(d["copy"]))
        text = "Checks janus will run for %s:\n%s\nApprove?" % (
            d.get("repo") or state.get("repo") or "?", "\n".join(lines))
        if d.get("note"):
            text = d["note"] + "\n" + text
        qs = [render.question("Setup", render.clip(text, render.MAX_QUESTION_CHARS), opts(labels))]
    elif kind == "diff":
        text = render.digest_diff(d.get("files", []), d.get("branch", "?"), d.get("message", ""),
                                  checks=d.get("checks"), drift=d.get("drift"),
                                  notes=d.get("compat_notes"))
        j = d.get("judge") or {}
        if j.get("verdict") == "concern":
            text = "Judge concern%s: %s\n%s" % (
                " (a reject without checkable evidence)" if j.get("demoted") else "",
                (j.get("note") or "")[:300], text)
        elif j.get("verdict") == "approve":
            text = "Judge: approve.\n" + text
        if d.get("conductor"):
            text = "Conductor differs: %s\n%s" % (d["conductor"], text)
        if d.get("note"):
            text = d["note"] + "\n" + text
        qs = [render.question("Diff", render.clip(text + "\nApprove this change?",
                                                  render.MAX_QUESTION_CHARS), opts(labels))]
        if d.get("checkout_changed"):  # D9: acknowledged on this card
            paths_ = ", ".join(d["checkout_changed"][:8]) + (
                " …" if len(d["checkout_changed"]) > 8 else "")
            qs.append(render.question(
                machine.ACK_HEADER, render.clip(
                    "Your main checkout changed while the builder worked: %s. Approving needs "
                    "this acknowledged." % paths_, render.MAX_QUESTION_CHARS),
                opts(machine.ACK_LABELS)))
    elif kind == "park":
        detail = d.get("text", "")
        if "age" in d:
            detail = (detail + "\n" if detail else "") + "Last good fetch: %s ago." % d["age"]
        text = render.digest_park(d.get("reason", "?"), d.get("stage", "?"), detail)
        qs = [render.question("Parked", render.clip(text, render.MAX_QUESTION_CHARS), opts(labels))]
    elif kind == "spec":
        text = "Spec%s: %d requirements, %d lines. Read it at %s.\nApprove it?" % (
            (" for " + d["title"]) if d.get("title") else "", d.get("requirements", 0),
            d.get("lines", 0), d.get("path", "spec.md"))
        if d.get("note"):
            text = d["note"] + "\n" + text
        qs = [render.question("Spec", render.clip(text, render.MAX_QUESTION_CHARS), opts(labels))]
    elif kind == "plan":
        text = "Design for slice %s: %d tasks (feature size %s). Read it at %s.\nApprove, and how " \
               "far should it run?" % (d.get("slice", "?"), d.get("tasks", 0), d.get("size") or "?",
                                       d.get("path", "design.md"))
        if d.get("obligations"):  # 14: approving acknowledges them, with the migration note
            lines = [o.get("error") or "%s changes exported surface in %s (%s%s; consumers: %s)" % (
                o["task"], o["repo"], ", ".join(o["files"][:3]),
                " +%d more" % (len(o["files"]) - 3) if len(o["files"]) > 3 else "",
                ", ".join(o["consumers"]) or o["fanout"]) for o in d["obligations"][:6]]
            if len(d["obligations"]) > 6:
                lines.append("+%d more tasks (see design.md)" % (len(d["obligations"]) - 6))
            text = "Compatibility: %s. Approving acknowledges them; migration note: %s.\n%s" % (
                "; ".join(lines), d.get("migration_note") or "none (stage one with `set note: <text>`)",
                text)
        if d.get("reopens"):  # 5.4: approving reopens these locked tests for their task
            r = ["%s reopens %s" % (t, ", ".join(v[:2]) + (" +%d" % (len(v) - 2) if len(v) > 2 else ""))
                 for t, v in sorted(d["reopens"].items())]
            text = "Tests: %s%s.\n%s" % ("; ".join(r[:4]), " +%d more" % (len(r) - 4) if len(r) > 4 else "",
                                          text)
        if d.get("note"):
            text = d["note"] + "\n" + text
        qs = [render.question("Plan", render.clip(text, render.MAX_QUESTION_CHARS), opts(labels, {
            "Approve and run to ship prep": "Runs every slice; stops before any commit.",
            "Approve and run this slice": "Runs this slice, then asks again.",
            "Approve, stepwise": "One task at a time; type `go` for each."}))]
        for n, w in enumerate(d.get("where") or [], 1):  # 9.1: New worktree first on the plan card
            qs.append(render.question("Where %d" % n, "Where should %s's work happen?" % w["repo"],
                                      opts(["New worktree", "Here, on %s" % w["branch"]], {
                                          "New worktree": "Recommended: you keep using your checkout.",
                                          "Here, on %s" % w["branch"]: "In your checkout, on that branch."})))
    elif kind == "slice":
        text = "Slice %s is built: %s. Its changes are in %s (branch %s).\nApprove the slice?" % (
            d.get("slice", "?"), ", ".join(d.get("tasks") or []) or "no tasks",
            d.get("worktree", "?"), d.get("branch", "?"))
        if d.get("findings"):
            text = d["findings"] + "\n" + text
        if d.get("note"):
            text = d["note"] + "\n" + text
        qs = [render.question("Slice", render.clip(text, render.MAX_QUESTION_CHARS), opts(labels, {
            "Approve and commit": "The last slice: janus commits the feature branch (never pushes).",
            "Approve": "The next slice's plan, or ship prep after the last."}))]
    elif kind == "ship":
        text = "Every slice is built (%s), on %s in %s. janus never pushes.%s\nCommit it?" % (
            ", ".join(d.get("tasks") or []) or "no tasks", d.get("branch", "?"), d.get("worktree", "?"),
            ("\nCommit message: " + d["message"]) if d.get("message") else "")
        qs = [render.question("Ship", render.clip(text, render.MAX_QUESTION_CHARS), opts(labels, {
            "Commit for me": "janus commits the work tree to the feature branch.",
            "I'll commit": "You commit; janus sees the commit and checks it."}))]
    elif kind == "release":
        text = ("%s is shipped (commit %s). The next slice builds on its release. Tell janus "
                "when it is released (on %s's base), or janus will see it after a fetch.") % (
            d.get("repo") or state.get("repo"), (d.get("commit") or ((state.get("awaiting") or {})
                                                                    .get("commit")) or "?")[:12],
            d.get("repo") or state.get("repo"))
        qs = [render.question("Release", render.clip(text, render.MAX_QUESTION_CHARS), opts(labels, {
            "Released": "Merged; the consumer's dependency pin must change.",
            "Released, no pin change needed": "Merged; consumers pick it up as they are."}))]
    elif kind == "challenge":
        # the reviewer's admitted items (P3-04 composes them); the first question's
        # options are the card's labels
        qs = [render.question(q.get("header", "Q%d" % (i + 1)),
                              render.clip(q.get("question", ""), render.MAX_QUESTION_CHARS),
                              opts(q["options"], q.get("descriptions")))
              for i, q in enumerate(d.get("questions") or [])] or \
            [render.question("Challenge", "The reviewer raised these points.", opts(labels))]
    elif kind == "confirm":
        qs = [render.question("Confirm", render.clip(d.get("text", "Confirm?"), render.MAX_QUESTION_CHARS),
                              opts(labels))]
    else:
        raise render.RenderError("unknown card kind %r" % kind)
    doc = render.tool_input(qs)
    if [o["label"] for o in doc["questions"][0]["options"]] != list(labels):
        raise render.RenderError("first question's labels must be the issued labels")
    return doc


# --- where cards live -----------------------------------------------------------

def ledgers(environ, lease):
    """(id, Ledger) for the bound feature's ledger, then the workspace ledger."""
    from janus import session
    home = session.home_of(lease, environ)
    out = []
    if lease.get("feature"):
        out.append((lease["feature"], ledger.Ledger(home.feature(lease["feature"]),
                                                     fold=machine.FOLD)))
    out.append(("_workspace", ledger.Ledger(home.workspace_ledger(), fold=machine.FOLD)))
    return home, out


def card_file(home, lid, gate, epoch):
    return home.local("cards") / ("%s-%s-%d.json" % (lid.strip("_"), gate, epoch))


def issue_generic(home, gate, kind, labels, detail=None, *, feature=None, session=None):
    """Issue a generic card (register, intake, confirm) from a hook."""
    fp = home.feature(feature) if feature else home.workspace_ledger()
    L = ledger.Ledger(fp, fold=machine.FOLD, session=session)
    return L.transact(lambda st: machine.issue_card(st, gate, kind=kind, labels=labels,
                                                    detail=detail))


# --- show (PreToolUse) ------------------------------------------------------------

def show(payload, ctx, lease):
    sid, tid = payload.get("session_id"), payload.get("tool_use_id")
    home, lgs = ledgers(ctx.environ, lease)
    for lid, L in lgs:
        st = L.view().state
        gate = machine.pending_gate(st)
        if gate is None:
            continue
        rec = st["cards"][gate]
        if rec["status"] == "shown":
            return Decision.deny("janus: the %s card is already on screen; the operator answers "
                                 "it. Wait." % gate)
        where = answer_timeout(ctx.environ) if rec["kind"] in TIMEOUT_KINDS else None
        if where:  # 9.2: a dialog that closes and submits by itself must not approve
            text = ("askUserQuestionTimeout is set in %s: a card could close and answer itself. "
                    "Remove the setting, then choose Re-check." % where)
            L.session, L.actor = sid, "main"
            L.transact(lambda s: machine.park(s, "answer_timeout", {"text": text})
                       if s["feature"] and s["park"] is None and s["stage"] not in machine.TERMINAL
                       else None)
            return Decision.deny("janus: the %s card is withheld: %s Run `janus next`." % (gate, text))
        if gate in BEFORE_SHOW:
            L.session, L.actor = sid, "main"
            BEFORE_SHOW[gate](ctx.environ, home, L, ctx.remaining)
            st = L.view().state
            rec = st["cards"][gate]
        if gate in DETAIL:
            rec = dict(rec, detail=dict(rec.get("detail") or {}, **DETAIL[gate](ctx.environ, home, st)))
        doc = build(rec, st)
        canon = render.canonical(doc)
        arts = ARTIFACTS.get(gate, lambda *a: {})(ctx.environ, home, st)
        epoch = rec["epoch"]

        def guard(state, gate=gate, epoch=epoch):
            c = state["cards"].get(gate) or {}
            if c.get("status") != "issued" or c.get("epoch") != epoch:
                raise machine.Refused("the %s card changed while it was being shown" % gate)
            return machine.show_card(state, tid, hash=_sha(canon), artifacts=arts, gate=gate)
        L.session, L.actor = sid, "main"
        try:
            L.transact(guard)
        except machine.Refused as e:
            return Decision.deny("janus: %s. Run `janus next`." % e)
        # side file after its event (5.3)
        store.write_text(card_file(home, lid, gate, epoch), canon)
        return Decision.rewrite(doc)
    return Decision.deny("janus: no janus card is pending. Run `janus next <feature>` for the "
                         "next action.")


# --- capture (PostToolUse) --------------------------------------------------------

def capture(payload, ctx, lease):
    tid = payload.get("tool_use_id")
    home, lgs = ledgers(ctx.environ, lease)
    for lid, L in lgs:
        st = L.view().state
        gate = machine.shown_gate(st, tid)
        if gate is None:
            continue
        rec = st["cards"][gate]
        try:
            stored = card_file(home, lid, gate, rec["epoch"]).read_text()
        except OSError:
            stored = None
        # the platform adds `answers` and `annotations` to the tool input on the way
        # back (P1-T2, live); the card is the `questions` part
        shown_input = {"questions": (payload.get("tool_input") or {}).get("questions")}
        resp = payload.get("tool_response") or {}
        L.session, L.actor = payload.get("session_id"), "main"
        try:
            same = stored is not None and render.canonical(shown_input) == stored and \
                _sha(stored) == rec.get("hash")
        except render.RenderError:
            same = False
        if not same:  # a question janus did not put on screen cannot pass a gate (7.3)
            L.transact(lambda s, g=gate: [ledger.event("card_unanswered",
                                                       {"gate": g, "why": "not the card shown"})]
                       if machine.shown_gate(s, tid) == g else None)
            return Decision(status=_status(ctx, payload, "janus: that answer was not to the card "
                                           "janus showed; nothing recorded"))
        doc = json.loads(stored)
        answers = resp.get("answers") if isinstance(resp.get("answers"), dict) else \
            ((payload.get("tool_input") or {}).get("answers") or {})
        q0 = doc["questions"][0]["question"]
        option = answers.get(q0)
        by_header = {q["header"]: answers.get(q["question"]) for q in doc["questions"]}
        arts_now = ARTIFACTS.get(gate, lambda *a: {})(ctx.environ, home, st)
        try:
            evs = L.transact(lambda s: machine.answer_card(s, tid, option, answers=by_header,
                                                           artifacts_now=arts_now))
        except machine.Refused as e:
            return Decision(status=_status(ctx, payload, "janus: answer not recorded: %s" % e))
        names = [e["ev"] for e in evs]
        if "card_answered" in names:
            opt = evs[0]["data"]["option"]
            if gate in ON_ANSWER:
                said = ON_ANSWER[gate](ctx.environ, home, lease, opt, by_header,
                                       payload.get("session_id"), rec)
                if said:
                    return Decision(status=_status(ctx, payload, "janus: %s card: %s; %s" % (
                        gate, opt, said)))
            if gate in AFTER_ANSWER:
                AFTER_ANSWER[gate](ctx.environ, home, lease, st, opt, by_header)
        return Decision(status=_status(ctx, payload, "janus: %s card: %s" % (
            gate, evs[0]["data"].get("option") or names[0].replace("card_", ""))))
    return Decision()


def _status(ctx, payload, line):
    return render.status_message(render.surface(ctx.environ, payload.get("transcript_path")), line)


# --- re-ask on the operator's next prompt ---------------------------------------------

def reissue_on_prompt(environ, lease, session_id):
    """6.3: an unanswered, voided or dismissed card is issued again only when the
    operator sends a prompt. Returns the gate re-issued, or None."""
    home, lgs = ledgers(environ, lease)
    for lid, L in lgs:
        L.session = session_id
        try:
            evs = L.transact(lambda s: machine.reissue_card(s))
        except machine.Refused:
            continue
        if evs:
            return evs[0]["data"]["gate"]
    return None


# --- the answer-timeout setting (9.2) ---------------------------------------------------

# card kinds that approve work or rule on it; park, confirm and setup cards still show
TIMEOUT_KINDS = ("spec", "plan", "diff", "slice", "ship", "challenge")
MANAGED_SETTINGS = ("/etc/claude-code/managed-settings.json",
                    "/Library/Application Support/ClaudeCode/managed-settings.json")


def answer_timeout(environ):
    """Where askUserQuestionTimeout is set (user or managed settings), else None."""
    cfg = environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    for p in [os.path.join(cfg, "settings.json")] + list(MANAGED_SETTINGS):
        try:
            with open(p, encoding="utf-8") as f:
                if json.load(f).get("askUserQuestionTimeout"):
                    return p
        except (OSError, ValueError, AttributeError):
            continue
    return None
