"""The ownership map (spec 23.1): which concept owns which files.

A row is `{concept, paths, surface, does, not}`. `validate()` returns every problem
with a list of rows; `Tree` answers "who owns this file" by the longest path prefix,
at the cost of the path's depth. Pure: no I/O.
"""
import re

from janus import slices

CONCEPT = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{1,39}$")
MAX_SURFACE, TEXT_CHARS = 12, 160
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
