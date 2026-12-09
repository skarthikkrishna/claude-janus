"""Registration, intake, feature creation and `set` staging (spec 5.1, 5.2, 6.1,
7.5, 16.1; P1-20).

Cards before any feature (register, intake) live in the workspace ledger. The
first `/janus` with no workspace scans and stages a registration draft; if a
repo's default branch is not in its local refs, `janus prepare` (a request verb,
so the `ls-remote` runs under the long Bash entry, 7.1) reads it, then the
register card is issued. `/janus <text>` stages the text on an intake card;
`Small fix` creates the feature and its synthesised S task.

`set <field>: <value>` lines are staged by UserPromptSubmit. No prompt is
operator-origin on terminal or desktop (7.4, probed), so a staged value is never
acted on by itself: it is shown back on the card that consumes it, re-issued at a
new epoch, and only the operator's click on that card commits it. That card is
the confirmation 7.5 asks for.
"""
import re

from janus import cards, checks, discovery, fetch, footprint, gitx, knowledge, ledger, machine, paths, \
    planning, provision, reading, recover, session, ship, store, verbs, workspace

REGISTER_LABELS = ("Register these", "Not now")
SIZE_LABELS = ("Small fix", "Feature")
SLUG_WORDS = 4


class IntakeRefused(Exception):
    pass


# --- next action outside a feature ---------------------------------------------------

def needs_resolve(draft):
    """Rows whose default branch the local refs could not give and `ls-remote` has
    not been tried for yet."""
    return [d["id"] for d in draft.get("detected", [])
            if d.get("remote_name") and not d.get("default_branch") and not d.get("resolved")]


def next_for(environ, lease):
    """The next action for a bound session (feature or workspace level)."""
    home = session.home_of(lease, environ)
    if lease.get("feature"):
        L = machine.feature_ledger(home, lease["feature"])
        st = L.view().state
        return machine.next_action(st, orphaned=recover.orphaned(environ, L, st))
    a = machine.next_action(machine.workspace_ledger(home).view().state)
    if a.who != "operator" or home.workspace_json.exists() or a.text.startswith("answer"):
        return a
    if needs_resolve(workspace.load_draft(home)):
        return machine.Action("main", "run `janus prepare` (reads default branches)",
                              "janus prepare")
    return machine.Action("operator", "type /janus to see the register card again")


# --- registration -------------------------------------------------------------------

def ensure_register_card(home, sid=None, note=None):
    """Issue the register card unless one is pending or a default branch still has
    to be read by `janus prepare`. Returns True if a card is pending afterwards."""
    if home.workspace_json.exists() or needs_resolve(workspace.load_draft(home)):
        return False
    W = machine.workspace_ledger(home, session=sid)
    st = W.view().state
    c = st["cards"].get("register") or {}
    if c.get("status") in ("issued", "shown"):
        if note is not None:
            W.transact(lambda s: machine.bump_card(s, "register", detail={"note": note}))
        return True
    W.transact(lambda s: machine.issue_card(s, "register", kind="register",
                                            labels=REGISTER_LABELS,
                                            detail={"note": note} if note else {}))
    return True


def register_detail(environ, home, state):
    """Filled at show time: the draft as it is now (5.1)."""
    rows = workspace.effective(workspace.load_draft(home))
    return {"rows": [{k: r.get(k) for k in ("id", "remote", "default_branch", "role",
                                            "set_fields", "needs")} for r in rows]}


def on_register(environ, home, lease, option, answers, sid):
    if option != "Register these":
        return "registration left for later; type /janus to see it again"
    try:
        workspace.commit(home)
    except workspace.SetRefused as e:
        ensure_register_card(home, sid, note=f"Not registered: {e}")
        return f"not registered: {e}"
    footprint.record_registered(home)  # spec 18: before janus first touches a repo
    text = lease.get("intake")
    if text:
        issue_intake(environ, home, text, sid)
        session.update_lease(environ, sid, lease, intake=None)
        return "registered; the intake card is next"
    return "registered; type /janus <what to change>"


# --- intake ---------------------------------------------------------------------------

def registered(home):
    return [r["id"] for r in workspace.read(home).get("repos", [])]


def resolve_repo(home, text):
    """16.1: the repo the intake text names. Exactly one registered id among its
    words; with a single registered repo, that one (nothing to choose)."""
    ids = registered(home)
    words = set(re.findall(r"[A-Za-z0-9._-]+", (text or "").lower()))
    named = [i for i in ids if i in words]
    if len(named) == 1:
        return named[0]
    if not named and len(ids) == 1:
        return ids[0]
    return None


def issue_intake(environ, home, text, sid=None, *, repo=None, note=None):
    """Stage `text` on an intake card (a pending one is re-issued at a new epoch)."""
    repo = repo or resolve_repo(home, text)
    detail = {"text": text, "repo": repo}
    if note:
        detail["note"] = note
    if repo is not None:
        branch, why = provision.in_place_eligible(home, repo)
        if branch:
            detail["in_place_branch"] = branch
        elif why == "uncommitted":
            detail["note"] = ((detail.get("note") or "") + f" {repo} has uncommitted changes, so a "
                              "worktree will be used.").strip()
    if repo is None:
        detail["note"] = ((note + " ") if note else "") + \
            "Name the repo: set repo: <id> (one of {}).".format(", ".join(registered(home)))
    W = machine.workspace_ledger(home, session=sid)

    def guard(s):
        c = s["cards"].get("intake") or {}
        if c.get("status") in ("issued", "shown", "unanswered", "voided"):
            return machine.bump_card(s, "intake", detail=detail)
        return machine.issue_card(s, "intake", kind="intake", labels=SIZE_LABELS, detail=detail)
    W.transact(guard)


def slug_for(home, text):
    words = re.findall(r"[a-z0-9]+", (text or "").lower())[:SLUG_WORDS] or ["change"]
    base = "-".join(words)[:40].strip("-") or "change"
    taken = set()
    fdir = home.features_dir
    for d in (fdir, fdir / ".archive"):
        try:
            taken |= {p.name for p in d.iterdir()}
        except OSError:
            pass
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return paths.check_name("feature", slug)


def next_feature_id(home):
    n = 0
    fdir = home.features_dir
    for d in (fdir, fdir / ".archive"):
        try:
            for p in d.iterdir():
                doc = store.read_json(p / "feature.json", "feature") if p.is_dir() else None
                m = re.match(r"^f(\d+)$", (doc or {}).get("id", ""))
                if m:
                    n = max(n, int(m.group(1)))
        except (OSError, store.StoreError, ValueError):
            continue
    return f"f{n + 1}"


def on_intake(environ, home, lease, option, answers, sid, rec):
    d = rec.get("detail") or {}
    text, repo = d.get("text", ""), d.get("repo")
    if repo is None or repo not in registered(home):
        issue_intake(environ, home, text, sid)
        return "no repo named; the intake card is re-issued"
    if workspace.repo_status(home).get(repo) != "ok":
        issue_intake(environ, home, text, sid, repo=repo,
                     note=f"{repo} is missing on this machine; set path: first.")
        return f"{repo} is missing"
    if option == "Feature":
        return _start_feature(environ, home, lease, answers, sid, text, repo)
    slug = slug_for(home, text)
    branch, r = provision.branch_for(home, repo, slug)
    if branch == r.get("default_branch"):  # 17.1, belt and braces after `set` validation
        issue_intake(environ, home, text, sid, repo=repo,
                     note="the branch pattern gives the default branch's name")
        return "refused: the branch would be the default branch"
    approved = checks.approved(home, repo) if checks.has_approved(home, repo) else None
    here = d.get("in_place_branch") and (answers.get("Where") or "").startswith("Here")
    if here:
        branch_ok, _ = provision.in_place_eligible(home, repo)
        here = branch_ok == d.get("in_place_branch")  # still eligible at the answer
    def small(s, **common):
        return machine.intake_small(
            s, checks_approved=approved is not None, mode="in_place" if here else "worktree",
            in_place_branch=d.get("in_place_branch") if here else None,
            check_ids=[c["id"] for c in checks.runnable(home, repo)] if approved else [],
            **common)
    _create(environ, home, lease, answers, sid, slug, repo, "S", small, text)
    return f"feature {slug} created"


def _unmapped(home, repo, text):
    """23.1: the request's anchor files are mostly outside the repo's ownership map, so
    the cartographer maps what is near them before the design."""
    try:
        checkout, commit = planning.base_commit(home, {}, repo)
        return knowledge.map_misses(home, repo, planning.anchor_files(checkout, commit, text))
    except (LookupError, gitx.GitError):
        return False


def _start_feature(environ, home, lease, answers, sid, text, repo):
    """`Feature` (6.2): the feature is created at `spec` and the planner's order is
    authorised. Its repos enter build only after the plan card (17.3), so nothing is
    prepared here; the base is read from the repo's base ref until then."""
    slug = slug_for(home, text)
    missing = not knowledge.has_cartographer_cards(home, repo) or _unmapped(home, repo, text)
    said = answers.get("Where") or ""
    where = "here" if said.startswith("Here") else "worktree" if said else None  # 9.1
    _create(environ, home, lease, answers, sid, slug, repo, "feature",
            lambda s, **common: machine.intake_feature(s, knowledge_missing=missing, where=where,
                                                       **common), text)
    return f"feature {slug} created; the planner writes the spec"


def _create(environ, home, lease, answers, sid, slug, repo, size, intake, text):
    """What both sizes share: the id, the preset and delegation answered on the intake
    card, the ledger's first events, feature.json, the lease, the first fetch."""
    fid = next_feature_id(home)
    preset = (answers.get("Preset") or "").lower()
    if preset not in reading.presets():
        preset = next(iter(reading.presets()))
    delegation = answers.get("Delegation") or "Ask me"
    L = machine.feature_ledger(home, slug, session=sid)
    L.transact(lambda s: intake(s, feature_id=fid, slug=slug, repo=repo, text=text, preset=preset,
                                delegation=delegation))
    store.write_json(home.feature(slug).feature_json, "feature", {
        "id": fid, "slug": slug, "size": size, "preset": preset, "repos": {},
        "delegation": {"standing": [] if delegation == "Ask me" else ["reversible"]}})
    L.transact(lambda s: ledger.event("bound", {"by": "intake"}))
    session.update_lease(environ, sid, lease, feature=slug, intake=None)
    fetch.start_all(home, lease.get("workspace"), [repo], environ=environ)


def record_repo(home, slug, repo, **fields):
    """feature.json's repo entry (5.2), written when the repo enters build."""
    fp = home.feature(slug)
    doc = store.read_json(fp.feature_json, "feature") or {
        "id": None, "slug": slug, "size": "S", "preset": "standard", "repos": {},
        "delegation": {"standing": []}}
    doc["repos"][repo] = dict(doc["repos"].get(repo) or {}, **fields)
    store.write_json(fp.feature_json, "feature", doc)


# --- `set` routing (7.5) -------------------------------------------------------------

def handle_set(environ, lease, sid, prompt):
    """A `set <field>: <value>` prompt in a bound session raises a confirm card (7.5:
    janus cannot tell a typed line from a scheduled one, so the operator commits it on a
    card, operator's decision 2026-12-08); `apply_set` stages it once confirmed.
    Returns the line to show, or None if the prompt is not a set line."""
    parsed = workspace.parse_set(prompt)
    if parsed is None:
        return None
    home = session.home_of(lease, environ)
    text = f"Stage this value?\n{prompt.strip()[:700]}"
    try:
        cards.issue_generic(home, verbs.CONFIRM_GATE, "confirm", verbs.CONFIRM_LABELS,
                            {"verb": "set", "arg": prompt.strip()[:2000], "text": text},
                            feature=lease.get("feature"), session=sid)
    except machine.Refused as e:
        return f"not staged: {e}"
    return f"`{prompt.strip()[:80]}` needs your confirmation on a card; the session will show it"


def apply_set(environ, lease, sid, prompt):
    """Stage a confirmed `set <field>: <value>` (7.5). Returns the line to show."""
    parsed = workspace.parse_set(prompt)
    if parsed is None:
        return None
    field, repo, value = parsed
    home = session.home_of(lease, environ)
    try:
        if not home.workspace_json.exists():
            if field not in workspace.FIELDS:
                raise IntakeRefused("the register card takes: {}".format(", ".join(workspace.FIELDS)))
            workspace.stage_set(home, field, value, repo, network=False)
            if needs_resolve(workspace.load_draft(home)):
                return f"staged {field}; run `janus prepare` to read its default branch"
            ensure_register_card(home, sid, note="")
            return f"staged {field} on the register card"
        if field == "discovery":  # 7.5, plan 4.9: facts the readers cannot see
            try:
                n = discovery.add_static(home, value, registered(home))
            except ValueError as e:
                raise IntakeRefused(f"discovery file refused: {e}") from None
            return f"listed the discovery file ({n} facts); the graph uses it from now on"
        if not lease.get("feature"):
            W = machine.workspace_ledger(home, session=sid)
            c = W.view().state["cards"].get("intake") or {}
            if field != "repo" or c.get("status") in (None, "passed", "answered"):
                raise IntakeRefused(f"nothing pending takes `set {field}:` now")
            rid = value.strip()
            if rid not in registered(home):
                raise IntakeRefused("no registered repo {!r} (one of {})".format(
                        rid, ", ".join(registered(home))))
            issue_intake(environ, home, (c.get("detail") or {}).get("text", ""), sid, repo=rid)
            return f"staged repo {rid} on the intake card"
        L = machine.feature_ledger(home, lease["feature"], session=sid,
                          actor="main")
        st = L.view().state
        if field == "message" and st["stage"] == "diff_review" and st["park"] is None:
            line = ship.set_message(home, L, value)
            return f"staged the commit message on the diff card: {line}"
        if field == "note" and (st["park"] or {}).get("reason") == "obligation_armed":
            L.transact(lambda s: ledger.event("value_set", {"field": "migration_note",
                                                            "value": value[:1500]}))
            return "staged the migration note; it is recorded when you acknowledge the change"
        if field == "note" and st["stage"] == "design" and st["park"] is None:  # 14: migration note
            L.transact(lambda s: [ledger.event("value_set", {"field": "migration_note",
                                                             "value": value[:1500]})] +
                       (machine.bump_card(s, "plan") if (s["cards"].get("plan") or {}).get("status")
                        in ("issued", "shown", "unanswered") else []))
            return "staged the migration note on the plan card"
        if field == "check" and st["stage"] == "setup" and st["park"] is None:
            checks.ensure_staged(home, st["repo"], workspace.repo_paths(home).get(st["repo"]))
            checks.stage_set(home, st["repo"], value if repo is None else f"{repo} {value}")
            L.transact(lambda s: machine.bump_card(s, "setup"))
            return "staged the check on the setup card"
        if field == "recipe" and st["stage"] == "setup" and st["park"] is None:
            path = workspace.repo_paths(home).get(st["repo"])
            checks.ensure_staged(home, st["repo"], path)
            checks.stage_recipe(home, st["repo"], path, value)
            L.transact(lambda s: machine.bump_card(s, "setup"))
            return "staged the recipe files on the setup card"
        raise IntakeRefused("nothing pending takes `set {}:` now (stage {})".format(field, st["stage"]))
    except (IntakeRefused, workspace.SetRefused, checks.CheckError, machine.Refused) as e:
        return f"not staged: {e}"


def handle_note(environ, lease, sid, prompt):
    """After a `Request changes` click, the next operator prompt is the change text."""
    home, L, st = session.bound_feature(environ, lease, sid)
    if st is None:
        return None
    if not st.get("awaiting_note") or st["park"]:
        return None
    try:
        evs = L.transact(lambda s: machine.stage_note(s, prompt))
    except machine.Refused as e:
        return f"change text not staged: {e}"
    return "change text staged for {}".format(evs[-1]["data"]["token"])

