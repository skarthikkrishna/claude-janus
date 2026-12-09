"""The ownership map (spec 23.1): which concept owns which files.

A row is `{concept, paths, surface, does, not}`. `validate()` returns every problem
with a list of rows; `Tree` answers "who owns this file" by the longest path prefix,
at the cost of the path's depth. Pure: no I/O.
"""
import re

from janus import slices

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
