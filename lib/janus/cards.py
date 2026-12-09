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
import json
import os

from janus import acceptance, checks, closing, conductor, decisions, drafts, fresh, gitx, hygiene, inplace, intake, \
    ledger, machine, meter, owners, parks, provision, reading, recover, render, session, ship, stop, \
    store, verbs, workspace
from janus import tasks as tasks_mod
from janus.hook.decision import Decision

def _register_artifacts(environ, home, state):
    return {"draft": store.file_sha(workspace.draft_path(home))}


def _setup_artifacts(environ, home, state):
    return {"checks": checks.proposal_hash(home, state["repo"])}


def _setup_detail(environ, home, state):
    """The checks the card shows: the staged proposal, staged from the repo's
    manifests the first time (12)."""
    repo = state["repo"]
    note = None
    if state.get("park_choice") == "Raise the time box":  # check_hung (6.3): re-stage longer
        rec = checks.approved(home, repo)
        if checks.staged(home, repo)["checks"] == rec["checks"]:  # once, not on every show
            raised = [dict(c, timeout_s=min(c["timeout_s"] * 2, checks.MAX_TIMEOUT_S))
                      for c in rec["checks"]]
            checks.stage(home, repo, raised, rec.get("copy"))
        note = f"Time boxes doubled, up to {checks.MAX_TIMEOUT_S} s (a longer box needs probe 0.7 run again)."
    doc = checks.ensure_staged(home, repo, workspace.repo_paths(home).get(repo))
    out = {"repo": repo, "checks": [c["argv"] for c in doc["checks"]], "copy": doc["copy"],
           "hygiene": (workspace.repo(home, repo) or {}).get("hygiene") is not False and
           not any(c["id"] == checks.DUPLICATION for c in doc["checks"]),
           "tool_notes": checks.tool_notes(workspace.repo_paths(home).get(repo) or ""),
           "timeouts": [c["timeout_s"] for c in doc["checks"]],
           "ratchets": [i for i, c in enumerate(doc["checks"]) if c.get("ratchet")]}
    if note:
        out["note"] = note
    return out


def _setup_answered(environ, home, lease, state, option, answers):
    if option == "Approve":
        checks.approve(home, state["repo"], state["cards"]["setup"]["artifacts"].get("checks"))


def _diff_detail(environ, home, state):
    """The evaluated diff (task_done evidence), the branch it is on, and the drafted
    commit message's first line (ship.prep, run just before)."""
    ev = state.get("evaluated") or {}
    try:
        branch, _ = provision.branch_for(home, state["repo"], state["slug"])
    except provision.ProvisionError:
        branch = "?"
    if provision.in_place(state):  # 17.2: the operator's own branch
        branch = state.get("in_place_branch") or branch
    return dict({"files": [list(r) for r in (ev.get("diff") or [])], "branch": branch,
                 "message": state.get("message_first_line", ""),
                 "checkout_changed": list(state.get("checkout_changed") or []),
                 "judge": state.get("judge"), "weak_tests": ev.get("weak_tests") or [],
                 "hygiene": hygiene.summary(ev.get("hygiene") or {}),
                 "conductor": state.get("conductor_drift")},
                **ship.digest_notes(home, state))


def _diff_artifacts(environ, home, state):
    """The work tree and the commit message as they are at show time: an edit to
    either before the answer voids the card."""
    wt = provision.workdir(home, state)
    msg = store.file_sha(home.ship_message(state["slug"], state["repo"]))
    try:
        if provision.in_place(state):  # in place only the builder's paths are the artifact
            return {"tree": inplace.snapshot(home, state, stop.repo_context(home, state)),
                    "message": msg}
        return {"tree": fresh.snapshot_tree(home, state["slug"], state["repo"], wt), "message": msg}
    except (gitx.GitError, OSError):
        return {"tree": None, "message": msg}


def _diff_before_show(environ, home, L, remaining=None):
    ship.prep(environ, home, L, remaining)


def _hand_edit_artifacts(environ, home, state):
    """The work tree at show time: a further edit before the answer voids the card."""
    try:
        return {"tree": fresh.snapshot_tree(home, state["slug"], state["repo"],
                                            provision.workdir(home, state))}
    except (gitx.GitError, OSError):
        return {"tree": None}


def _hand_edit_answered(environ, home, lease, state, option, answers):
    """Exclude: rollback point, then the work tree goes back to the last snapshot (11)."""
    if option != parks.EXCLUDE_EDIT:
        return
    d = state["cards"]["hand_edit"].get("detail") or {}
    ctx = stop.repo_context(home, state)
    L = machine.feature_ledger(home, state["slug"])
    stop.rollback_point(home, L, state, ctx, "hand_edit")
    gitx.rollback(ctx["worktree"], ctx["objdir"], ctx["index"], d["last"])


# --- feature-path gates (6.2, 9.1; P3-01) ----------------------------------------
# The spec card approves spec.md; the plan card the feature's design.md, delta.json,
# slices.json and tasks.jsonl. What they hash is what an approval keeps under local/approved/ (9.3),
# so `Restore the approved version` has something to restore.

GATE_FILES = {"spec": ("spec.md",),
              "plan": ("design.md", "delta.json", "slices.json", "tasks.jsonl", "acceptance.json")}


def _gate_artifacts(gate):
    def arts(environ, home, state):
        fdir = home.feature(state["slug"]).dir
        return {n: {"path": n, "hash": store.file_sha(fdir / n), "gate": gate}
                for n in GATE_FILES[gate] if (fdir / n).exists()}
    return arts


def _spec_detail(environ, home, state):
    path = home.feature(state["slug"]).spec
    text = _text(path)
    reqs = drafts.requirement_ids(text)
    head = next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("#")), "")
    return {"path": str(path), "title": head, "requirements": len(reqs),
            "lines": len(text.splitlines())}


def _plan_detail(environ, home, state):
    fdir = home.feature(state["slug"]).dir
    tasks = tasks_mod.rows(home, state)
    where = []
    sr = state.get("slice_repo") or {}
    n = state.get("slice") or 0
    # 17.2, 9.1: every repo entering build for the first time under this card: the one
    # plan card covers every slice (23.3)
    span = [state.get("repo")] + [sr[k] for k in sorted(sr, key=int) if int(k) > n]
    for repo in dict.fromkeys(r for r in span if r and r not in (state.get("bases") or {})):
        try:
            branch, _ = provision.in_place_eligible(home, repo)
        except (provision.ProvisionError, gitx.GitError, OSError):
            branch = None
        if branch:
            where.append({"repo": repo, "branch": branch,
                          "default": state.get("where_default") if repo == state.get("repo")
                          and n <= 1 else None})
    obl = [o for o in state.get("obligations") or [] if not o.get("acknowledged")]
    todo = {t for v in (state.get("plan") or {}).values() for t in v}
    roles = {"builder": len(todo), **({"judge": len(todo)} if machine.preset(state).get("judge") else {})}
    try:  # 15: the agents still to run at what each role has cost here so far
        cost = meter.projected(roles, meter.role_means(home), conductor=conductor.share(home, len(todo)))
    except Exception:  # noqa: BLE001 - fail-safe: a projection must never withhold the plan card
        cost = None
    return {"path": str(fdir / "design.md"), "tasks": len(tasks), "todo": len(todo),
            "slices": len(state.get("slices") or []) or 1, "projected": cost,
            "ownership": owners.digest(tasks_mod.delta(home, state), tasks),
            "acceptance": _acceptance_lines(home, state),
            "where": where[:3],
            "worktree_only": [w["repo"] for w in where[3:]], "obligations": obl,
            "reopens": {t: v for t, v in (state.get("reopens") or {}).items() if t in todo},
            "migration_note": state.get("migration_note")}


def _acceptance_lines(home, state, limit=6):
    """23.5: the spec's examples as the checks the plan card approves, and those left
    to the eye."""
    rows, _ = closing.entries(home, state)
    lines = [acceptance.text(e) for e in rows if "argv" in e]
    eye = sorted({e["requirement"] for e in rows if "prose" in e} | {
        r for r, _, kind, _ in drafts.examples(_text(home.feature(state["slug"]).spec)) if kind == "eye"})
    out = lines[:limit] + ([f"+{len(lines) - limit} more in acceptance.json"] if len(lines) > limit else [])
    return out + (["by eye, on the last card: " + ", ".join(eye)] if eye else [])


def _text(path):
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _keep_approved(environ, home, lease, state, option, answers):
    gate = "spec" if option == "Approve" and state["stage"] == "spec" else         "plan" if option in machine.GRANTS else None
    if gate is None:
        return
    fdir = home.feature(state["slug"]).dir
    for name, a in (state["cards"][gate].get("artifacts") or {}).items():
        # only the bytes that were approved: an edit since the answer is not kept
        # (release then finds the file changed and parks artifact_edited)
        if store.file_sha(fdir / a["path"]) == a.get("hash"):
            recover.keep_approved(home, state["slug"], name, fdir / a["path"])




def _slice_detail(environ, home, state):
    try:
        branch, _ = provision.branch_for(home, state["repo"], state["slug"])
    except provision.ProvisionError:
        branch = "?"
    done = [t for t in (state.get("tasks_done") or [])]
    key = "{}/{}".format(state.get("repo"), state.get("slice"))
    hits = (state.get("discharges") or {}).get(key, {})
    findings = None
    if hits is None:  # 14: unknown fan-out or external consumers: never discharged by search
        findings = "Compatibility: consumers unknown; acknowledged with the note: %s" % (
            state.get("migration_note") or "none")
    elif hits:
        findings = "Compatibility: consumers still use changed names: {}. Note: {}".format(
            "; ".join("{}: {}".format(c, ", ".join(h[:3])) for c, h in sorted(hits.items())),
            state.get("migration_note") or "none")
    elif (state.get("discharges") or {}).get(key) == {} and (state.get("discharged_by") or {}).get(key):
        findings = "Compatibility: discharged ({}).".format(state["discharged_by"][key])
    closed = closing.summary(home, state) if machine.last_slice(state) else ""
    if closed:  # 23.6: the traceability table, and what is left to the operator's eye
        findings = closed + ("\n" + findings if findings else "")
    notes = ["{}: {}".format(t, hygiene.summary(f)) for t, f in
             sorted((state.get("hygiene_notes") or {}).items())]
    if notes:
        findings = "By task: {}{}".format(" ".join(notes[:4]), "\n" + findings if findings else "")
    stale = decisions.stale_done(state)
    if stale:  # 4.6: built on a decision undone since
        findings = "Stale: {} built before a decision was undone or its requirement changed. " \
            "`Request changes` redesigns them.{}".format(
                ", ".join(stale) + (" was" if len(stale) == 1 else " were"),
                "\n" + findings if findings else "")
    if state.get("unresolved"):  # close findings the redesign added no task for
        findings = ("Still open after two redesigns: {}".format(state["unresolved"])) + \
            ("\n" + findings if findings else "")
    return {"slice": state.get("slice"), "tasks": done[-12:], "branch": branch,
            "worktree": str(provision.workdir(home, state)), "findings": findings}


def _ship_detail(environ, home, state):
    d = _slice_detail(environ, home, state)
    d["message"] = state.get("message_first_line") or ""
    if d.get("findings"):  # 14: compatibility notes ride on the ship text
        d["message"] = (d["message"] + "\n" + d["findings"]).strip()
    return d


# --- what each gate's card needs from this module ------------------------------------
# One row per gate that needs more than its issued record:
# - artifacts(environ, home, state) -> {name: hash}: what the card is about. A change
#   between show and answer voids the card (9.3).
# - detail(environ, home, state) -> dict merged into the issued detail at show time.
# - before_show(environ, home, ledger, remaining): work due before the card is built.
# - on_answer(environ, home, lease, option, answers, sid, record) -> status text: what
#   an answer does, for gates the state machine does not move by itself.
# - after_answer(environ, home, lease, state before the answer, option, answers): a
#   side effect of an answer that the pure machine cannot have.
# Other modules' functions are wrapped in a lambda so this table can be built while
# those modules are still being imported.

def _gate(artifacts=None, detail=None, before_show=None, on_answer=None, after_answer=None):
    return {"artifacts": artifacts, "detail": detail, "before_show": before_show,
            "on_answer": on_answer, "after_answer": after_answer}


# the commit is asked on the diff card, on a repo's last slice card, or on the ship card
_COMMIT = dict(artifacts=_diff_artifacts, before_show=_diff_before_show)
GATES = {
    "register": _gate(artifacts=_register_artifacts,
                      detail=lambda *a: intake.register_detail(*a),
                      on_answer=lambda *a: intake.on_register(*a[:6])),
    "intake": _gate(on_answer=lambda *a: intake.on_intake(*a)),
    "setup": _gate(artifacts=_setup_artifacts, detail=_setup_detail, after_answer=_setup_answered),
    "diff": _gate(detail=_diff_detail, **_COMMIT),
    "slice": _gate(detail=_slice_detail, **_COMMIT),
    "ship": _gate(detail=_ship_detail, **_COMMIT),
    "hand_edit": _gate(artifacts=_hand_edit_artifacts, after_answer=_hand_edit_answered),
    "spec": _gate(artifacts=_gate_artifacts("spec"), detail=_spec_detail,
                  after_answer=_keep_approved),
    "plan": _gate(artifacts=_gate_artifacts("plan"), detail=_plan_detail,
                  after_answer=_keep_approved),
    "verb": _gate(on_answer=lambda *a: verbs.on_confirm(*a)),
    "takeover": _gate(on_answer=lambda *a: session.take_over(*a)),
    "choose": _gate(on_answer=lambda *a: session.choose(*a)),
}


def hook(gate, name):
    """The gate's function for `name`, or None."""
    return (GATES.get(gate) or {}).get(name)


def artifacts(gate, environ, home, state):
    fn = hook(gate, "artifacts")
    return fn(environ, home, state) if fn else {}


# --- construction (9.1) ---------------------------------------------------------
# One function per card kind: (detail, state, labels) -> the card's questions. The
# first question's options are always the issued labels.

def _opts(labels, desc=None):
    return [(l, (desc or {}).get(l, "")) for l in labels]


def _ask(header, text, labels, d=None, desc=None):
    """One question: the card's note first, then its text, within the tool's limit."""
    if d and d.get("note"):
        text = d["note"] + "\n" + text
    return render.question(header, render.clip(text, render.MAX_QUESTION_CHARS), _opts(labels, desc))


def _more(items, shown, fmt=" +%d more"):
    return fmt % (len(items) - shown) if len(items) > shown else ""


def _register_card(d, state, labels):
    return [_ask("Register", "Janus found these repositories:\n{}\nRegister them?".format(
            render.digest_repos(d.get("rows", []))), labels, d)]


def _intake_card(d, state, labels):
    text = "New change: {}\nHow big is it?".format(render.clip(d.get("text", ""), 400))
    if d.get("repo"):
        text += " (repo {})".format(d["repo"])
    feature = d.get("recommend") == "Feature"
    qs = [_ask("Size", text, labels, d, {
              "Small fix": "One repo, a few files." + ("" if feature else " Recommended."),
              "Feature": "Planned in slices, with a spec." + (" Recommended." if feature else "")}),
          _ask("Preset", "How much rigour?", [p.capitalize() for p in reading.presets()], desc={
              "Standard": "Recommended.", "Strict": "Adds a judge on small fixes."}),
          _ask("Delegation", "May janus decide reversible things for you?",
               ["Ask me", "Decide reversible things for me"])]
    if d.get("in_place_branch"):
        qs.append(_ask("Where", "Where should the change be made?",
                       ["Here, on {}".format(d["in_place_branch"]), "New worktree"]))
    return qs


def _setup_card(d, state, labels):
    lines = ["  " + " ".join(checks.display_argv(c))
             + ("   (a task may add test names)" if checks.takes_args(c) else "")
             + ("   (ratchet: passes when a change adds no new finding)" if i in d.get("ratchets", ()) else "")
             for i, c in enumerate(d.get("checks") or [])] or \
        ["  (none found: stage one with `set check: <argv>`)"]
    if d.get("copy"):
        lines.append("Copied into each work tree from your checkout: " + ", ".join(d["copy"]))
    if d.get("hygiene"):
        lines.append("No duplicate-code check is configured here, so janus's built-in scan "
                     "stands in: copies of existing code send the builder back once.")
    lines += d.get("tool_notes") or []
    return [_ask("Setup", "Checks janus will run for {}:\n{}\nApprove?".format(
        d.get("repo") or state.get("repo") or "?", "\n".join(lines)), labels, d)]


def _diff_card(d, state, labels):
    text = render.digest_diff(d.get("files", []), d.get("branch", "?"), d.get("message", ""),
                              checks=d.get("checks"), drift=d.get("drift"),
                              notes=d.get("compat_notes"))
    j = d.get("judge") or {}
    if j.get("verdict") == "concern":
        text = "Judge concern{}: {}\n{}".format(
            " (a reject without checkable evidence)" if j.get("demoted") else "",
            (j.get("note") or "")[:300], text)
    elif j.get("verdict") == "approve":
        text = "Judge: approve.\n" + text
    if d.get("conductor"):
        text = "Conductor differs: {}\n{}".format(d["conductor"], text)
    if d.get("weak_tests"):
        text = "{}\n{}".format(render.weak_tests_line(d["weak_tests"]), text)
    if d.get("hygiene"):
        text = "{}\n{}".format(d["hygiene"], text)
    qs = [_ask("Diff", text + "\nApprove this change?", labels, d)]
    changed = d.get("checkout_changed")
    if changed:  # D9: acknowledged on this card
        qs.append(_ask(machine.ACK_HEADER, "Your main checkout changed while the builder worked: "
                       "{}{}. Approving needs this acknowledged.".format(
                               ", ".join(changed[:8]), " …" if len(changed) > 8 else ""),
                       machine.ACK_LABELS))
    return qs


def _park_card(d, state, labels):
    detail = d.get("text", "")
    if "age" in d:
        detail = (detail + "\n" if detail else "") + "Last good fetch: {} ago.".format(d["age"])
    return [_ask("Parked", render.digest_park(d.get("reason", "?"), d.get("stage", "?"), detail),
                 labels)]


def _spec_card(d, state, labels):
    return [_ask("Spec", "Spec%s: %d requirements, %d lines. Read it at %s.\nApprove it?" % (
        (" for " + d["title"]) if d.get("title") else "", d.get("requirements", 0),
        d.get("lines", 0), d.get("path", "spec.md")), labels, d)]


def _plan_card(d, state, labels):
    text = "Design: {} tasks{}{}. Read it at {}.\nApprove, and how far should it run?".format(
        d.get("tasks", 0), " in {} slices".format(d["slices"]) if d.get("slices", 1) > 1 else "",
        " ({} still to build)".format(d["todo"]) if d.get("todo") not in (None, d.get("tasks")) else "",
        d.get("path", "design.md"))
    cost = d.get("projected")
    if cost and not cost["unknown"]:  # 15: agents plus the main session's share
        text += "\nTo build: about {:.2f} USD (agents at what they have cost here so far, plus " \
                "the main session's turns).".format(cost["usd"])
    elif cost:
        text += "\nThe cost is not projected: no {} run is measured here yet.".format(
                " or ".join(cost["unknown"]))
    if d.get("acceptance"):  # 23.5: approving approves these checks; each must fail today
        text = "Done when:\n{}\n{}".format("\n".join("  " + l for l in d["acceptance"]), text)
    if d.get("ownership"):  # 23.3 (G4): who owns what this feature adds or changes
        text = "Ownership:\n{}\n{}".format("\n".join("  " + l for l in d["ownership"]), text)
    obl = d.get("obligations")
    if obl:  # 14: approving acknowledges them, with the migration note
        lines = [o.get("error") or "{} changes exported surface in {} ({}{}; consumers: {})".format(
            o["task"], o["repo"], ", ".join(o["files"][:3]), _more(o["files"], 3),
            ", ".join(o["consumers"]) or o["fanout"]) for o in obl[:6]]
        if len(obl) > 6:
            lines.append(f"+{len(obl) - 6} more tasks (see design.md)")
        text = "Compatibility: {}. Approving acknowledges them; migration note: {}.\n{}".format(
            "; ".join(lines), d.get("migration_note") or "none (stage one with `set note: <text>`)",
            text)
    if d.get("reopens"):  # 5.4: approving reopens these locked tests for their task
        r = ["{} reopens {}".format(t, ", ".join(v[:2]) + _more(v, 2, " +%d"))
             for t, v in sorted(d["reopens"].items())]
        text = "Tests: {}{}.\n{}".format("; ".join(r[:4]), _more(r, 4), text)
    qs = [_ask("Plan", text, labels, d, {
        "Approve and run to ship prep": "Runs every slice of a repo; stops before any commit.",
        "Approve and run this slice": "Runs one slice at a time; each slice card starts the next.",
        "Approve, stepwise": "One task at a time; type `go` for each."})]
    if d.get("worktree_only"):  # 9.1: at most three Where questions; the rest say so
        qs[0]["question"] += "\n{} will get a worktree (a card asks Where for three repos " \
            "at most).".format(", ".join(d["worktree_only"]))
    for n, w in enumerate(d.get("where") or [], 1):  # 9.1: New worktree first on the plan card
        here = "Here, on {}".format(w["branch"])
        mine = w.get("default") == "here"  # the intake card's answer is the default
        qs.append(_ask(f"Where {n}", "Where should {}'s work happen?".format(w["repo"]),
                       [here, "New worktree"] if mine else ["New worktree", here], desc={
                           "New worktree": "You keep using your checkout." if mine else
                           "Recommended: you keep using your checkout.",
                           here: "Your answer on the intake card." if mine else
                           "In your checkout, on that branch."}))
    return qs


def _slice_card(d, state, labels):
    text = "Slice {} is built: {}. Its changes are in {} (branch {}).\nApprove the slice?".format(
        d.get("slice", "?"), ", ".join(d.get("tasks") or []) or "no tasks",
        d.get("worktree", "?"), d.get("branch", "?"))
    if d.get("findings"):
        text = d["findings"] + "\n" + text
    return [_ask("Slice", text, labels, d, {
        "Approve and commit": "The last slice: janus commits the feature branch (never pushes).",
        "Approve": "The next slice's build, or ship prep after the last."})]


def _ship_card(d, state, labels):
    return [_ask("Ship", "Every slice is built ({}), on {} in {}. janus never pushes.{}\nCommit it?".format(
        ", ".join(d.get("tasks") or []) or "no tasks", d.get("branch", "?"), d.get("worktree", "?"),
        ("\nCommit message: " + d["message"]) if d.get("message") else ""), labels, desc={
            "Commit for me": "janus commits the work tree to the feature branch.",
            "I'll commit": "You commit; janus sees the commit and checks it."})]


def _release_card(d, state, labels):
    repo = d.get("repo") or state.get("repo")
    commit = d.get("commit") or (state.get("awaiting") or {}).get("commit") or "?"
    return [_ask("Release", f"{repo} is shipped (commit {commit[:12]}). The next slice builds on "
                            f"its release. "
                 f"Tell janus when it is released (on {repo}'s base), or janus will see it after a "
                 "fetch.", labels, desc={
                     "Released": "Merged; the consumer's dependency pin must change.",
                     "Released, no pin change needed": "Merged; consumers pick it up as they are."})]


def _challenge_card(d, state, labels):
    """The reviewer's admitted items, composed by pushback; the first question's options
    are the card's labels."""
    return [_ask(q.get("header", f"Q{i + 1}"), q.get("question", ""), q["options"],
                 desc=q.get("descriptions"))
            for i, q in enumerate(d.get("questions") or [])] or \
        [_ask("Challenge", "The reviewer raised these points.", labels)]


def _confirm_card(d, state, labels):
    return [_ask("Confirm", d.get("text", "Confirm?"), labels)]


TEXT = {"register": _register_card, "intake": _intake_card, "setup": _setup_card,
        "diff": _diff_card, "park": _park_card, "spec": _spec_card, "plan": _plan_card,
        "slice": _slice_card, "ship": _ship_card, "release": _release_card,
        "challenge": _challenge_card, "confirm": _confirm_card}


def build(rec, state):
    """The tool input for an issued card record."""
    kind, labels = rec["kind"], rec["labels"]
    if kind not in TEXT:
        raise render.RenderError(f"unknown card kind {kind!r}")
    doc = render.tool_input(TEXT[kind](rec.get("detail") or {}, state, labels))
    if [o["label"] for o in doc["questions"][0]["options"]] != list(labels):
        raise render.RenderError("first question's labels must be the issued labels")
    return doc


# --- where cards live -----------------------------------------------------------

def ledgers(environ, lease):
    """(id, Ledger) for the bound feature's ledger, then the workspace ledger."""
    home = session.home_of(lease, environ)
    out = []
    if lease.get("feature"):
        out.append((lease["feature"], machine.feature_ledger(home, lease["feature"])))
    out.append(("_workspace", machine.workspace_ledger(home)))
    return home, out


def card_file(home, lid, gate, epoch):
    return home.card_file(lid, gate, epoch)


def issue_generic(home, gate, kind, labels, detail=None, *, feature=None, session=None):
    """Issue a generic card (register, intake, confirm) from a hook."""
    L = machine.feature_ledger(home, feature, session=session) if feature else \
        machine.workspace_ledger(home, session=session)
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
            return Decision.deny(f"janus: the {gate} card is already on screen; the operator answers "
                                 "it. Wait.")
        where = answer_timeout(ctx.environ) if rec["kind"] in TIMEOUT_KINDS else None
        if where:  # 9.2: a dialog that closes and submits by itself must not approve
            text = (f"askUserQuestionTimeout is set in {where}: a card could close and answer itself. "
                    "Remove the setting, then choose Re-check.")
            L.session, L.actor = sid, "main"
            L.transact(lambda s, text=text: machine.park(s, "answer_timeout", {"text": text})
                       if s["feature"] and s["park"] is None and s["stage"] not in machine.TERMINAL
                       else None)
            return Decision.deny(f"janus: the {gate} card is withheld: {text} Run `janus next`.")
        if hook(gate, "before_show"):
            L.session, L.actor = sid, "main"
            hook(gate, "before_show")(ctx.environ, home, L, ctx.remaining)
            st = L.view().state
            rec = st["cards"][gate]
        if hook(gate, "detail"):
            rec = dict(rec, detail=dict(rec.get("detail") or {},
                                        **hook(gate, "detail")(ctx.environ, home, st)))
        doc = build(rec, st)
        canon = render.canonical(doc)
        arts = artifacts(gate, ctx.environ, home, st)
        epoch = rec["epoch"]

        def guard(state, gate=gate, epoch=epoch, canon=canon, arts=arts, rec=rec):
            c = state["cards"].get(gate) or {}
            if c.get("status") != "issued" or c.get("epoch") != epoch:
                raise machine.Refused(f"the {gate} card changed while it was being shown")
            return machine.show_card(state, tid, hash=store.sha(canon), artifacts=arts, gate=gate,
                                     asked=[w["repo"] for w in (rec.get("detail") or {}).get("where") or []])
        L.session, L.actor = sid, "main"
        try:
            L.transact(guard)
        except machine.Refused as e:
            return Decision.deny(f"janus: {e}. Run `janus next`.")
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
                store.sha(stored) == rec.get("hash")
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
        arts_now = artifacts(gate, ctx.environ, home, st)
        try:
            evs = L.transact(lambda s, option=option, by_header=by_header, arts_now=arts_now:
                             machine.answer_card(s, tid, option, answers=by_header,
                                                 artifacts_now=arts_now))
        except machine.Refused as e:
            return Decision(status=_status(ctx, payload, f"janus: answer not recorded: {e}"))
        names = [e["ev"] for e in evs]
        if "card_answered" in names:
            opt = evs[0]["data"]["option"]
            if hook(gate, "on_answer"):
                said = hook(gate, "on_answer")(ctx.environ, home, lease, opt, by_header,
                                               payload.get("session_id"), rec)
                if said:
                    return Decision(status=_status(ctx, payload, f"janus: {gate} card: {opt}; {said}"))
            if hook(gate, "after_answer"):
                hook(gate, "after_answer")(ctx.environ, home, lease, st, opt, by_header)
        return Decision(status=_status(ctx, payload, "janus: {} card: {}".format(
            gate, evs[0]["data"].get("option") or names[0].replace("card_", ""))))
    return Decision()


def _status(ctx, payload, line):
    return render.status_message(render.surface(ctx.environ, payload.get("transcript_path")), line)


# --- re-ask on the operator's next prompt ---------------------------------------------

def reissue_on_prompt(environ, lease, session_id):
    """6.3: an unanswered, voided or dismissed card is issued again only when the
    operator sends a prompt. Returns the gate re-issued, or None."""
    home, lgs = ledgers(environ, lease)
    for _, L in lgs:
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
