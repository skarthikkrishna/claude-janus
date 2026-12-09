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

from janus import checks, ledger, machine, paths, session, store, workspace

REGISTER_LABELS = ("Register these", "Not now")
SIZE_LABELS = ("Small fix", "Feature")
SLUG_WORDS = 4


class IntakeRefused(Exception):
    pass


def wledger(home, sid=None):
    return ledger.Ledger(home.workspace_ledger(), fold=machine.FOLD, session=sid, actor="main")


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
        from janus import recover
        L = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD)
        st = L.view().state
        return machine.next_action(st, orphaned=recover.orphaned(environ, L, st))
    a = machine.next_action(wledger(home).view().state)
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
    W = wledger(home, sid)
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
        ensure_register_card(home, sid, note="Not registered: %s" % e)
        return "not registered: %s" % e
    from janus import footprint
    footprint.record_registered(home)  # spec 18: before janus first touches a repo
    text = lease.get("intake")
    if text:
        issue_intake(environ, home, text, sid)
        _set_lease(environ, sid, lease, intake=None)
        return "registered; the intake card is next"
    return "registered; type /janus <what to change>"


# --- intake ---------------------------------------------------------------------------

def registered(home):
    return [r["id"] for r in (store.read_json(home.workspace_json, "workspace") or {}).get("repos", [])]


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
        from janus import provision
        branch, why = provision.in_place_eligible(home, repo)
        if branch:
            detail["in_place_branch"] = branch
        elif why == "uncommitted":
            detail["note"] = ((detail.get("note") or "") + " %s has uncommitted changes, so a "
                              "worktree will be used." % repo).strip()
    if repo is None:
        detail["note"] = ((note + " ") if note else "") + \
            "Name the repo: set repo: <id> (one of %s)." % ", ".join(registered(home))
    W = wledger(home, sid)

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
    fdir = home.path / "features"
    for d in (fdir, fdir / ".archive"):
        try:
            taken |= {p.name for p in d.iterdir()}
        except OSError:
            pass
    slug, n = base, 2
    while slug in taken:
        slug, n = "%s-%d" % (base, n), n + 1
    return paths.check_name("feature", slug)


def next_feature_id(home):
    n = 0
    fdir = home.path / "features"
    for d in (fdir, fdir / ".archive"):
        try:
            for p in d.iterdir():
                doc = store.read_json(p / "feature.json", "feature") if p.is_dir() else None
                m = re.match(r"^f(\d+)$", (doc or {}).get("id", ""))
                if m:
                    n = max(n, int(m.group(1)))
        except (OSError, store.StoreError, ValueError):
            continue
    return "f%d" % (n + 1)


def on_intake(environ, home, lease, option, answers, sid, rec):
    d = rec.get("detail") or {}
    text, repo = d.get("text", ""), d.get("repo")
    if repo is None or repo not in registered(home):
        issue_intake(environ, home, text, sid)
        return "no repo named; the intake card is re-issued"
    if workspace.repo_status(home).get(repo) != "ok":
        issue_intake(environ, home, text, sid, repo=repo,
                     note="%s is missing on this machine; set path: first." % repo)
        return "%s is missing" % repo
    if option == "Feature":
        return _start_feature(environ, home, lease, answers, sid, text, repo)
    from janus import provision
    slug = slug_for(home, text)
    branch, r = provision.branch_for(home, repo, slug)
    if branch == r.get("default_branch"):  # 17.1, belt and braces after `set` validation
        issue_intake(environ, home, text, sid, repo=repo,
                     note="the branch pattern gives the default branch's name")
        return "refused: the branch would be the default branch"
    fid = next_feature_id(home)
    preset = (answers.get("Preset") or "Standard").lower()
    if preset not in ("standard", "prototype", "strict"):
        preset = "standard"
    delegation = answers.get("Delegation") or "Ask me"
    approved = checks.approved(home, repo) if checks.has_approved(home, repo) else None
    fp = home.feature(slug)
    L = ledger.Ledger(fp, fold=machine.FOLD, session=sid, actor="main")
    here = d.get("in_place_branch") and (answers.get("Where") or "").startswith("Here")
    if here:
        branch_ok, _ = provision.in_place_eligible(home, repo)
        here = branch_ok == d.get("in_place_branch")  # still eligible at the answer
    mode = "in_place" if here else "worktree"
    L.transact(lambda s: machine.intake_small(
        s, feature_id=fid, slug=slug, repo=repo, checks_approved=approved is not None, text=text,
        preset=preset, delegation=delegation, mode=mode,
        in_place_branch=d.get("in_place_branch") if here else None,
        check_ids=[c["id"] for c in (approved or {}).get("checks", []) if c["id"] != "setup"]))
    store.write_json(fp.dir / "feature.json", "feature", {
        "id": fid, "slug": slug, "size": "S", "preset": preset, "repos": {},
        "delegation": {"standing": [] if delegation == "Ask me" else ["reversible"]}})
    L.transact(lambda s: ledger.event("bound", {"by": "intake"}))
    _set_lease(environ, sid, lease, feature=slug, intake=None)
    from janus import fetch
    fetch.start_all(home, lease.get("workspace"), [repo], environ=environ)
    return "feature %s created" % slug


def _start_feature(environ, home, lease, answers, sid, text, repo):
    """`Feature` (6.2): the feature is created at `spec` and the planner's order is
    authorised. Its repos enter build only after the plan card (17.3), so nothing is
    prepared here; the base is read from the repo's base ref until then."""
    slug = slug_for(home, text)
    fid = next_feature_id(home)
    preset = (answers.get("Preset") or "Standard").lower()
    if preset not in ("standard", "prototype", "strict"):
        preset = "standard"
    delegation = answers.get("Delegation") or "Ask me"
    fp = home.feature(slug)
    L = ledger.Ledger(fp, fold=machine.FOLD, session=sid, actor="main")
    from janus import knowledge
    missing = not knowledge.has_cartographer_cards(home, repo)
    L.transact(lambda s: machine.intake_feature(s, feature_id=fid, slug=slug, repo=repo,
                                                text=text, preset=preset, delegation=delegation,
                                                knowledge_missing=missing))
    store.write_json(fp.dir / "feature.json", "feature", {
        "id": fid, "slug": slug, "size": "feature", "preset": preset, "repos": {},
        "delegation": {"standing": [] if delegation == "Ask me" else ["reversible"]}})
    L.transact(lambda s: ledger.event("bound", {"by": "intake"}))
    _set_lease(environ, sid, lease, feature=slug, intake=None)
    from janus import fetch
    fetch.start_all(home, lease.get("workspace"), [repo], environ=environ)
    return "feature %s created; the planner writes the spec" % slug


def record_repo(home, slug, repo, **fields):
    """feature.json's repo entry (5.2), written when the repo enters build."""
    fp = home.feature(slug)
    doc = store.read_json(fp.dir / "feature.json", "feature") or {
        "id": None, "slug": slug, "size": "S", "preset": "standard", "repos": {},
        "delegation": {"standing": []}}
    doc["repos"][repo] = dict(doc["repos"].get(repo) or {}, **fields)
    store.write_json(fp.dir / "feature.json", "feature", doc)


def _set_lease(environ, sid, lease, **fields):
    pd = paths.plugin_data(environ)
    with session.lease_lock(pd):
        cur = session.read_lease(pd, sid) or lease
        session.write_lease(pd, sid, **dict(cur, **fields))


# --- `set` routing (7.5) -------------------------------------------------------------

def handle_set(environ, lease, sid, prompt):
    """A `set <field>: <value>` prompt in a bound session raises a confirm card (7.5:
    janus cannot tell a typed line from a scheduled one, so the operator commits it on a
    card, operator's decision 2026-12-08); `apply_set` stages it once confirmed.
    Returns the line to show, or None if the prompt is not a set line."""
    parsed = workspace.parse_set(prompt)
    if parsed is None:
        return None
    from janus import cards, verbs
    home = session.home_of(lease, environ)
    text = "Stage this value?\n%s" % prompt.strip()[:700]
    try:
        cards.issue_generic(home, verbs.CONFIRM_GATE, "confirm", verbs.CONFIRM_LABELS,
                            {"verb": "set", "arg": prompt.strip()[:2000], "text": text},
                            feature=lease.get("feature"), session=sid)
    except machine.Refused as e:
        return "not staged: %s" % e
    return "`%s` needs your confirmation on a card; the session will show it" % prompt.strip()[:80]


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
                raise IntakeRefused("the register card takes: %s" % ", ".join(workspace.FIELDS))
            workspace.stage_set(home, field, value, repo, network=False)
            if needs_resolve(workspace.load_draft(home)):
                return "staged %s; run `janus prepare` to read its default branch" % field
            ensure_register_card(home, sid, note="")
            return "staged %s on the register card" % field
        if not lease.get("feature"):
            W = wledger(home, sid)
            c = W.view().state["cards"].get("intake") or {}
            if field != "repo" or c.get("status") in (None, "passed", "answered"):
                raise IntakeRefused("nothing pending takes `set %s:` now" % field)
            rid = value.strip()
            if rid not in registered(home):
                raise IntakeRefused("no registered repo %r (one of %s)"
                                    % (rid, ", ".join(registered(home))))
            issue_intake(environ, home, (c.get("detail") or {}).get("text", ""), sid, repo=rid)
            return "staged repo %s on the intake card" % rid
        L = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD, session=sid,
                          actor="main")
        st = L.view().state
        if field == "message" and st["stage"] == "diff_review" and st["park"] is None:
            from janus import ship
            line = ship.set_message(home, L, value)
            return "staged the commit message on the diff card: %s" % line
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
            from janus import cards
            checks.ensure_staged(home, st["repo"], cards._repo_path(home, st["repo"]))
            checks.stage_set(home, st["repo"], value if repo is None else "%s %s" % (repo, value))
            L.transact(lambda s: machine.bump_card(s, "setup"))
            return "staged the check on the setup card"
        raise IntakeRefused("nothing pending takes `set %s:` now (stage %s)" % (field, st["stage"]))
    except (IntakeRefused, workspace.SetRefused, checks.CheckError, machine.Refused) as e:
        return "not staged: %s" % e


def handle_note(environ, lease, sid, prompt):
    """After a `Request changes` click, the next operator prompt is the change text."""
    if not lease.get("feature"):
        return None
    home = session.home_of(lease, environ)
    L = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD, session=sid, actor="main")
    st = L.view().state
    if not st.get("awaiting_note") or st["park"]:
        return None
    try:
        evs = L.transact(lambda s: machine.stage_note(s, prompt))
    except machine.Refused as e:
        return "change text not staged: %s" % e
    return "change text staged for %s" % evs[-1]["data"]["token"]

