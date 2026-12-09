"""What a planner's, reviewer's or cartographer's draft needs when it is ingested
(spec 8.4 step 3): the facts a draft is validated against, the challenge card composed
from a reviewer's items, and the plan a design's files amount to. Called by the stop
pipeline for non-builder roles.
"""
import json

import re

from janus import checks, compiler, definitions, drafts, gitx, judge, knowledge, machine, owners, \
    planning, pushback, slices, store, workspace
from janus import tasks as tasks_mod


def draft_context(home, state, order=None):
    """What a draft is validated against: registered repos; per repo, the tree at
    the feature's base for it (else the repo's base ref) and its approved checks;
    for knowledge cards, citations checked against the order's repo."""
    loc = workspace.repo_paths(home)
    recs = {r["id"]: r for r in workspace.read(home).get("repos", [])}
    readers, unreadable = {}, {}

    def reader(repo):
        if repo in readers or repo in unreadable:
            return readers.get(repo)
        try:
            checkout = loc[repo]
            base = (state.get("bases") or {}).get(repo, {}).get("commit") or \
                gitx.rev(checkout, workspace.base_ref(recs[repo]))
            if not base:
                raise KeyError("base")
            exists, blob = slices.tree_reader(checkout, base)
            readers[repo] = (exists, blob, checkout, base)
        except (KeyError, TypeError, gitx.GitError):
            unreadable[repo] = "no base tree to check paths against"
        return readers.get(repo)

    for repo in recs:
        reader(repo)

    def exists_in(repo, path):
        r = reader(repo)
        return bool(r) and r[0](path)

    def checks_of(repo):
        return {c["id"] for c in checks.approved(home, repo)["checks"]} if repo in recs else set()

    ctx = {"repo_ids": set(recs), "exists_in": exists_in, "checks_of": checks_of,
           "unreadable": unreadable}
    try:  # a design's tasks name requirements the approved spec has
        text = home.feature(state["slug"]).spec.read_text(encoding="utf-8")
        ctx["requirement_ids"] = drafts.requirement_ids(text)
    except (OSError, KeyError, TypeError):
        pass
    krepo = (order or {}).get("repo") or state.get("repo")
    kr = reader(krepo) if krepo in recs else None
    if kr:
        ctx["citation_ok"] = lambda path, blob: (kr[1](path) or "").startswith(blob)
    else:
        ctx["citation_ok"] = lambda path, blob: False

    # a reviewer's path:line anchor resolves at the base (10)
    ctx["line_count"] = lambda path: len((_text_at(kr, path) or "").splitlines()) or None
    if (order or {}).get("kind") == "knowledge" and krepo in recs:  # 23.1: rows checked at the base
        ctx.update(map_rows=knowledge.read_map(home, krepo), defines=lambda p, n: _defines(kr, p, n),
                   path_exists=lambda p: exists_in(krepo, p))
    if (order or {}).get("kind") in machine.DESIGN_KINDS:  # 23.3: the delta and the tasks' owners
        ctx.update(_ownership_context(home, reader))
    rec = recs.get(krepo) or {}
    ctx["security_paths"] = list(rec.get("security_paths") or [])
    ctx["external_consumers"] = bool(rec.get("external_consumers"))
    return ctx


def _ownership_context(home, reader):
    """What a design's delta and tasks are checked against (23.3): each repo's map at
    the base, which paths are tests, and whether a task's `uses` fit their share of
    an order."""
    def maps(repo):
        r = reader(repo)
        return knowledge.map_rows(home, repo, r[2], r[3]) if r else []

    def is_test(repo, path):
        return judge.is_test_path(path, workspace.declared_test_roots(home, repo))

    def uses_over(tasks, repo_of, applied):
        budget, out = compiler.uses_budget(compiler.chars_per_token("haiku")), []
        for t in tasks:
            repo = repo_of.get(t.get("slice"))
            rows = {r["concept"]: r for r in applied.get(repo) or []}
            size = sum(len(line) + 1 for u in t.get("uses") or [] for line in
                       owners.surface_lines(rows[u], lambda p, repo=repo: _text_at(reader(repo), p)))
            if size > budget:
                out.append(f"{t.get('id')}: the surfaces of its `uses` take {size} characters in "
                           f"its order, over {budget}: use fewer owners, or split the task")
        return out
    return {"maps": maps, "is_test": is_test, "uses_over": uses_over}


def _text_at(reader, path):
    """A file's text at the base a draft is checked against, or None."""
    sha = reader[1](path) if reader else None
    if not sha:
        return None
    try:
        return gitx.run(["cat-file", "blob", sha], reader[2])
    except gitx.GitError:
        return None


def _defines(reader, path, name):
    """The blob of `path` at the base when it defines `name` (23.1's evidence rule), else
    None. Where definitions are read by pattern, the name standing in the file is
    enough: a pattern may miss a definition, and a missed one must not block a row."""
    text = _text_at(reader, path)
    if text is None:
        return None
    found, how = definitions.extract(path, text)
    loose = how != definitions.EXACT and re.search(rf"\b{re.escape(name.split('.')[-1])}\b", text)
    return reader[1](path) if loose or name in {d["name"] for d in found} else None


def challenge_card(home, st, decision=None):
    """Compose this round's card from the ingested items (pushback.compose). Topics
    already ruled are closed; a second round in the same scope keeps only items
    whose requirement text changed; standing delegation rules reversible items."""
    fdir = home.feature(st["slug"]).dir
    try:
        items = json.loads((fdir / "items.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    try:
        spec = (fdir / "spec.md").read_text(encoding="utf-8")
    except OSError:
        spec = ""  # the small path has no spec
    texts = {r: line for r, line, _ in drafts.requirements(spec)}
    scope = "s0" if st["stage"] in ("spec", "build") else "s%d" % st.get("slice", 1)
    rounds = store.read_json(fdir / "rounds.json", "rounds") or {"rounds": {}}
    previous = None if decision else rounds["rounds"].get(scope)
    card, record = pushback.compose(
        items, closed={r["topic"] for r in st.get("rulings") or []
                       if not r.get("undone") and not r.get("superseded_by")},
        delegation_reversible=(st.get("delegation") or "").startswith("Decide"),
        previous_anchors=previous, anchor_text=lambda a: texts.get(a, object()))
    if not decision:  # a builder's question is not a round of the spec's challenge
        rounds["rounds"][scope] = {it["anchor"]: texts.get(it["anchor"]) for it in items}
        store.write_json(fdir / "rounds.json", "rounds", rounds)
    store.write_json(fdir / (f"challenge-{decision or scope}.json"), "challenge", record)
    return card, record


def stamp_design(home, st):
    """5.4: pointers stamped with blobs from the slice repo's base; returns the plan."""
    readers = {}

    slice_repo, _ = slice_map(home, st)

    def blob_of(n, path):
        # each slice's pointers are stamped from its own repo (live P6-07: app1's
        # pointers were looked up in lib and never stamped)
        repo = slice_repo.get(str(n)) or st.get("repo")
        if repo not in readers:
            try:
                checkout, commit = planning.base_commit(home, st, repo)
                readers[repo] = slices.tree_reader(checkout, commit)
            except (LookupError, gitx.GitError):
                readers[repo] = None
        r = readers[repo]
        return r[1](path) if r else None
    stamped = tasks_mod.stamp_file(home, st, blob_of,
                                   lambda n: tasks_mod.owner_rows(home, st, slice_repo.get(str(n))))
    return tasks_mod.plan(stamped), {t["id"]: list(t.get("consumes_topics") or [])
                                     for t in stamped if t.get("consumes_topics")}


def design_reopens(home, st):
    """5.4: locked test paths the design's tasks reopen, for the plan card."""
    rows = tasks_mod.rows(home, st)
    repo = st.get("repo")
    locked = set((st.get("test_lock") or {}).get(repo) or {})
    roots = workspace.declared_test_roots(home, repo)
    return slices.reopens(rows, locked, lambda p: judge.is_test_path(p, roots))


def slice_map(home, st):
    """P6-01, P6-05: each slice's repo and the slices it waits for, from slices.json."""
    try:
        sl = json.loads(home.feature(st["slug"]).slices.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    sr = {str(x["n"]): x.get("repo") for x in sl if isinstance(x, dict) and "n" in x}
    deps = {str(x["n"]): list(x.get("depends_on_release_of") or []) for x in sl
            if isinstance(x, dict) and x.get("depends_on_release_of")}
    return sr, deps


def stale_tasks(home, state, before):
    """After a spec delta (7.5): the tasks whose requirements changed or went away.
    `before` is {requirement id: text} as the spec stood; returns the event data, or
    None when no planned task is touched."""
    after = tasks_mod.requirement_texts(home, state)
    changed = sorted(r for r, text in before.items() if after.get(r) != text)
    stale = sorted(t["id"] for t in tasks_mod.rows(home, state)
                   if set(t.get("requirement_ids") or []) & set(changed))
    return {"stale": stale, "requirements": changed} if stale else None
