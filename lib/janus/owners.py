"""The ownership map (spec 23.1): which concept owns which files.

A row is `{concept, paths, surface, does, not}`. `validate()` returns every problem
with a list of rows; `Tree` answers "who owns this file" by the longest path prefix,
at the cost of the path's depth. The second half is gate 2 (23.3): a design's delta
against the map, and its tasks against both. Pure: no I/O.
"""
import re

from janus import definitions, slices

CONCEPT = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{1,39}$")
MAX_SURFACE, TEXT_CHARS = 12, 160
ROWS_PER_ORDER = 40  # what one cartographer order may add (G4: cost follows the feature)
_OWNER = "\0"     # a tree node's own concept, beside its children (no path part is NUL)


def validate(rows, *, where="row"):
    """Every problem with `rows`: shape, a concept listed twice, a path listed by two rows."""
    out, concepts, claimed = [], set(), {}
    if not isinstance(rows, list):
        return ["the map is not a list of rows"]
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict) or not isinstance(r.get("concept"), str) \
                or not CONCEPT.match(r["concept"]):
            out.append(f"{where} {i}: `concept` must be a short name (letters, digits, . _ -)")
            continue
        c = r["concept"]
        if c in concepts:
            out.append(f"concept {c} appears twice: one concept has one owner")
        concepts.add(c)
        paths = r.get("paths")
        if not isinstance(paths, list) or not paths:
            out.append(f"{c}: `paths` must list at least one file or directory")
            paths = []
        for p in paths:
            why = slices.path_problem(p)
            if why:
                out.append(f"{c}: path {p!r} {why}")
            elif slices.norm(p) in claimed:
                out.append(f"{c}: path {p} is already owned by {claimed[slices.norm(p)]}")
            else:
                claimed[slices.norm(p)] = c
        surface = r.get("surface", [])
        if not isinstance(surface, list) or len(surface) > MAX_SURFACE:
            out.append(f"{c}: `surface` must be a list of at most {MAX_SURFACE} names")
        for k in ("does", "not"):
            if not isinstance(r.get(k, ""), str) or len(r.get(k, "")) > TEXT_CHARS:
                out.append(f"{c}: `{k}` must be text of at most {TEXT_CHARS} characters")
    return out


class Tree:
    """Owner lookup by longest path prefix. Built once from rows; `owner_of` walks one
    node per path part."""

    def __init__(self, rows):
        self.root = {}
        for r in rows:
            for p in r.get("paths") or ():
                node = self.root
                for part in self._parts(p):
                    node = node.setdefault(part, {})
                node[_OWNER] = r["concept"]

    @staticmethod
    def _parts(path):
        p = slices.norm(path)
        return [] if p == "." else p.split("/")

    def owner_of(self, path):
        """The concept whose listed path is the longest prefix of `path`, or None."""
        node, found = self.root, self.root.get(_OWNER)
        for part in self._parts(path):
            node = node.get(part)
            if node is None:
                break
            found = node.get(_OWNER, found)
        return found


def defines(path, text, name):
    """Whether `path`'s text defines `name` (23.1's evidence rule). Where definitions are
    read by pattern, the name standing in the file is enough: a pattern may miss a
    definition, and a missed one must not block a row."""
    found, how = definitions.extract(path, text)
    if name in {d["name"] for d in found}:
        return True
    return how != definitions.EXACT and bool(re.search(rf"\b{re.escape(name.split('.')[-1])}\b", text))


def merge(existing, new):
    """The map after a cartographer's rows or a shipped delta land: a row replaces the
    row of the same concept, the rest are kept, new concepts follow in order."""
    fresh = {r["concept"]: r for r in new}
    out = [fresh.pop(r["concept"], r) for r in existing]
    return out + [r for r in new if r["concept"] in fresh]


def mark_stale(rows, blob_of):
    """Rows with `stale` set: True when a cited surface blob is not what `blob_of(path)`
    gives now (13.4's rule: a stale row is withheld, never trusted)."""
    out = []
    for r in rows:
        cited = [s for s in r.get("surface") or () if isinstance(s, dict) and s.get("blob")]
        stale = any(not (blob_of(s["path"]) or "").startswith(s["blob"]) for s in cited)
        out.append(dict(r, stale=stale))
    return out


def near(rows, anchors, edges, *, hops=2, cap=20):
    """The planner's slice of the map (23.2): the owners of the anchor files, then the
    owners at most `hops` file edges away, at most `cap` rows, nearest first. `edges` is
    [(file, file, reliability)]. Returns (rows, anchors no row owns)."""
    tree, by = Tree(rows), {r["concept"]: r for r in rows}
    link = {}
    for a, b, *_ in edges:
        oa, ob = tree.owner_of(a), tree.owner_of(b)
        if oa and ob and oa != ob:
            link.setdefault(oa, set()).add(ob)
            link.setdefault(ob, set()).add(oa)
    order, unowned = [], []
    for f in anchors:
        o = tree.owner_of(f)
        if o is None:
            unowned.append(f)
        elif o not in order:
            order.append(o)
    frontier = list(order)
    for _ in range(hops):
        nxt = [n for o in frontier for n in sorted(link.get(o, ())) if n not in order]
        nxt = list(dict.fromkeys(nxt))
        order += nxt
        frontier = nxt
    return [by[c] for c in order[:cap]], unowned


def stamped(rows, defines, exists):
    """A cartographer's rows with each surface entry cited: `defines(path, name)` gives
    the blob of `path` when it defines `name` at the base, else None; `exists(path)`
    says whether a path is in the base tree. Returns (rows, problems)."""
    out, problems = [], []
    if not isinstance(rows, list):
        return [], ["owners.json is not a list of rows"]
    if len(rows) > ROWS_PER_ORDER:
        problems.append(f"owners.json has {len(rows)} rows, over {ROWS_PER_ORDER}: map only what "
                        f"is near this feature")
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            problems.append(f"owners.json row {i} is not an object")
            continue
        c, surface = r.get("concept"), []
        for p in r.get("paths") if isinstance(r.get("paths"), list) else []:
            if isinstance(p, str) and not slices.path_problem(p) and not exists(slices.norm(p)):
                problems.append(f"{c}: path {p} is not in the repository")
        for s in r.get("surface") if isinstance(r.get("surface"), list) else []:
            if not (isinstance(s, dict) and isinstance(s.get("name"), str)
                    and isinstance(s.get("path"), str)):
                problems.append(f'{c}: a surface entry must be {{"name": ..., "path": ...}}')
                continue
            blob = defines(s["path"], s["name"])
            if blob is None:
                problems.append(f"{c}: {s['path']} does not define {s['name']}")
            else:
                surface.append({"name": s["name"], "path": s["path"], "blob": blob})
        out.append({"concept": c, "paths": r.get("paths"), "surface": surface,
                    "does": r.get("does", ""), "not": r.get("not", "")})
    return out, problems


# --- gate 3a: what a task added, against its owner (23.4) ----------------------------------

WHOLE_REPO = "."  # the small path's owner: it owns the repository


def conformance(tree, owner, added, *, is_test=lambda path: False):
    """`added` is {path: [top-level names the task added]}. One finding per file whose
    owner is not the task's: [{file, names, owner}], `owner` None for a file no row
    covers. Test files are exempt; the whole-repo owner always conforms."""
    if owner == WHOLE_REPO:
        return []
    out = []
    for path in sorted(added):
        whose = tree.owner_of(path)
        if added[path] and not is_test(path) and whose != owner:
            out.append({"file": path, "names": list(added[path]), "owner": whose})
    return out


def conformance_text(findings, owner, limit=4):
    """One line for a block or a park card."""
    parts = ["{} in {} ({})".format(", ".join(f["names"][:4]), f["file"],
                                    f"owned by {f['owner']}" if f["owner"] else "no owner")
             for f in findings[:limit]]
    more = f" +{len(findings) - limit} more" if len(findings) > limit else ""
    return f"new definitions outside this task's owner {owner}: {'; '.join(parts)}{more}"


# --- gate 2: the delta a design brings, and the tasks bound to owners (23.3) ---------------

DELTA_KINDS = ("new", "changed", "mapped")
DELTA_ROWS, TASK_PATHS, DIGEST_LINES = 12, 8, 8


def apply_delta(rows, delta):
    """The map a feature works under: `rows` with one repo's delta rows applied. A
    `changed` row updates the concept's row (its paths only when the delta gives some);
    `new` and `mapped` rows are added."""
    out, by = [dict(r) for r in rows], {}
    for r in out:
        by[r["concept"]] = r
    for d in delta:
        row = {k: d[k] for k in ("concept", "paths", "surface", "does", "not") if d.get(k)}
        if d.get("change") == "changed" and d.get("concept") in by:
            by[d["concept"]].update(row)
        else:
            out.append(dict({"paths": [], "surface": []}, **row))
    return out


def validate_delta(delta, maps, *, exists=lambda repo, path: True):
    """Every problem with a design's delta.json. `maps` is {repo: map rows}: a delta row
    names one of those repos. Returns (problems, {repo: the map with the delta applied})."""
    if not isinstance(delta, list):
        return ["delta.json is not a list (write [] when every owner is in the map)"], dict(maps)
    out = []
    if len(delta) > DELTA_ROWS:
        out.append(f"delta.json has {len(delta)} rows, over {DELTA_ROWS}: a feature this wide "
                   f"is more than one feature")
    per_repo = {r: [] for r in maps}
    for i, d in enumerate(delta, 1):
        if not isinstance(d, dict) or d.get("repo") not in maps:
            out.append(f"delta row {i}: `repo` must be one of {', '.join(sorted(maps))}")
            continue
        c, kind, known = d.get("concept"), d.get("change"), {r["concept"] for r in maps[d["repo"]]}
        if kind not in DELTA_KINDS:
            out.append(f"delta row {i} ({c}): `change` must be one of {', '.join(DELTA_KINDS)}")
        elif kind == "changed" and c not in known:
            out.append(f"{c}: `changed`, but the map has no such concept in {d['repo']}; "
                       f"use `new`, or `mapped` for code that exists")
        elif kind != "changed" and c in known:
            out.append(f"{c} is already in the map of {d['repo']}: one concept has one owner "
                       f"(use `changed`)")
        if kind == "new" and not (isinstance(d.get("reason"), str) and d["reason"].strip()):
            out.append(f"{c}: a new owner needs a `reason`: why no existing owner takes this")
        if kind in ("new", "mapped") and not d.get("paths"):
            out.append(f"{c}: `paths` must list the files or directory this owner has")
        if kind == "mapped":
            out += [f"{c}: `mapped` path {p} is not in {d['repo']}" for p in d.get("paths") or []
                    if isinstance(p, str) and not exists(d["repo"], slices.norm(p))]
        per_repo[d["repo"]].append(d)
    applied = {r: apply_delta(maps[r], per_repo[r]) for r in maps}
    for r in sorted(applied):
        out += validate(applied[r])
    return out, applied


def task_problems(tasks, repo_of, applied, *, is_test=lambda repo, path: False):
    """23.3: every task has one owner in the map plus the delta, its `uses` are owners
    too, and its paths fall inside the owner's paths (test files aside). `repo_of` maps
    a slice number to its repo; `applied` is validate_delta's second result."""
    out = []
    for t in tasks:
        tid, repo = t.get("id"), repo_of.get(t.get("slice"))
        rows = {r["concept"]: r for r in applied.get(repo) or []}
        owner = t.get("owner")
        if not isinstance(owner, str) or owner not in rows:
            out.append(f"{tid}: owner {owner!r} is not in the map or the delta of {repo}: "
                       f"name the one concept this task changes")
            continue
        for u in t.get("uses") or []:
            if u not in rows:
                out.append(f"{tid}: uses {u!r}, which is not in the map or the delta of {repo}")
            elif u == owner:
                out.append(f"{tid}: uses its own owner {u}")
        paths = [p for k in ("owns", "new") for p in t.get(k) or [] if isinstance(p, str)]
        if len(paths) > TASK_PATHS:
            out.append(f"{tid}: {len(paths)} paths, over {TASK_PATHS}: split the task")
        inside = rows[owner].get("paths") or []
        out += [f"{tid}: path {p} is outside its owner {owner} ({', '.join(inside)})"
                for p in paths if not is_test(repo, p)
                and not any(slices.covers(q, p) for q in inside)]
    return out


def derived_owns(task, rows):
    """A task's `owns` when the planner wrote none: its owner's paths (23.3)."""
    row = next((r for r in rows if r["concept"] == task.get("owner")), None)
    return list(task.get("owns") or (row or {}).get("paths") or [])


def surface_lines(row, text_of, files_in=lambda directory: ()):
    """One line per surface name of `row`: its signature and where it is, for an order's
    `USE` block. `text_of(path)` gives a file's text as the builder will find it, or
    None; `files_in(directory)` lists the files under an owner's directory. A name not
    written yet says so."""
    files = [f for p in row.get("paths") or [] for f in ([p] if not p.endswith("/") else files_in(p))]
    out = []
    for s in row.get("surface") or []:
        name, hint = (s.get("name"), s.get("path")) if isinstance(s, dict) else (s, None)
        found = None
        for path in ([hint] if hint else files):
            text = text_of(path)
            hit = next((d for d in definitions.extract(path, text)[0] if d["name"] == name), None) \
                if text is not None else None
            if hit:
                found = "{}.{}: {}  [{}:{}]".format(row["concept"], name, hit["signature"], path,
                                                    hit["line"])
                break
        out.append(found or "{}.{}  [{}] (not written yet)".format(
            row["concept"], name, hint or ", ".join(row.get("paths") or [])))
    return out


def row_text(row):
    """A map row as one line for a planner, a reviewer or a judge."""
    names = ", ".join(s.get("name") if isinstance(s, dict) else str(s) for s in row.get("surface") or [])
    return "{} [{}]: {}{}{}".format(
        row["concept"], ", ".join(row.get("paths") or []), row.get("does") or "(no description)",
        f"; not: {row['not']}" if row.get("not") else "", f"; surface: {names}" if names else "")


def digest(delta, tasks):
    """The plan card's ownership lines, at most DIGEST_LINES (G4)."""
    lines = []
    for d in delta:
        if d.get("change") == "changed":
            lines.append("Changed     {}   {}".format(d["concept"], d.get("does") or ""))
        else:
            lines.append("{}   {}   {}   {}".format(
                "New owner" if d.get("change") == "new" else "Mapped   ", d["concept"],
                (d.get("paths") or ["?"])[0], d.get("does") or ""))
    mine = {t.get("owner") for t in tasks}
    used = sorted({u for t in tasks for u in t.get("uses") or []} - {d["concept"] for d in delta})
    kept = sorted(mine - {d["concept"] for d in delta} - {None})
    if kept:
        lines.append("Tasks in    {}".format(", ".join(kept)))
    if used:
        lines.append("Uses        {} (no second copy)".format(", ".join(used)))
    if len(lines) > DIGEST_LINES:
        lines = lines[:DIGEST_LINES - 1] + [f"+{len(lines) - DIGEST_LINES + 1} more in delta.json"]
    return [l.rstrip()[:150] for l in lines]
