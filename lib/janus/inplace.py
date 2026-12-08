"""In-place mode helpers (spec 17.2, 11; P2-12).

Ownership in place is what the builder wrote: file-tool writes recorded by the
fence per feature, plus files a builder's shell created that its status note
names under `created:`. Operator edits elsewhere are never the builder's: they
never count toward caps, never appear in the diff, and are never staged.
"""
import json
import os
import re

from janus import gitx, store

DENY_WORDS = ("checkout", "restore", "reset", "stash", "clean", "switch", "rebase", "rm", "mv")
DENY = re.compile(r"(?<![A-Za-z0-9_-])(%s)(?![A-Za-z0-9_-])" % "|".join(DENY_WORDS))
CREATED = re.compile(r"created:\s*(.+)", re.I)


def owned_file(home, state):
    return home.local("owned") / ("%s-%s.json" % (state["slug"], state["repo"]))


def owned(home, state):
    try:
        return sorted(set(json.loads(owned_file(home, state).read_text())))
    except (OSError, ValueError):
        return []


def record(home, state, rels):
    """Add paths (relative, forward slashes) to the feature's in-place ownership."""
    from janus import hostos
    p = owned_file(home, state)
    p.parent.mkdir(parents=True, exist_ok=True)
    with hostos.lock(p.with_suffix(".lock"), timeout=5):
        cur = set(owned(home, state))
        new = cur | {r for r in rels if r and not r.startswith("../") and not os.path.isabs(r)}
        if new != cur:
            store.write_text(p, json.dumps(sorted(new)))


def created_from_note(note):
    """`created: a.txt, b/c.txt` lines in a builder's status note."""
    out = []
    for m in CREATED.finditer(note or ""):
        out += [x.strip() for x in re.split(r"[,\s]+", m.group(1)) if x.strip()]
    return out


def excluded(home, state):
    doc = store.read_json(home.feature(state["slug"]).dir / "feature.json", "feature") or {}
    return list(((doc.get("repos") or {}).get(state["repo"]) or {}).get("excluded") or [])


def mine(home, state):
    """Owned paths less the operator's declared ones."""
    ex = set(excluded(home, state))
    return [p for p in owned(home, state) if p not in ex]


def snapshot(home, state, ctx, base=None):
    """The evaluated tree in place: the base with the owned paths from the checkout."""
    base = base or (state["bases"].get(ctx["repo"]) or {}).get("commit")
    return gitx.owned_snapshot(ctx["worktree"], ctx["objdir"], ctx["index"], base,
                               mine(home, state))


def foreign(ctx, base_tree, now_tree, owned_paths, excluded_paths):
    """Paths changed between two whole-checkout snapshots that are neither owned
    nor excluded: someone else's, never handed to the builder."""
    keep = set(owned_paths) | set(excluded_paths)
    return sorted(p for _, p in gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"],
                                                base_tree, now_tree) if p not in keep)


def exclude(home, state, paths_):
    from janus import intake
    fp = home.feature(state["slug"]).dir / "feature.json"
    doc = store.read_json(fp, "feature") or {}
    rec = (doc.get("repos") or {}).get(state["repo"]) or {}
    intake.record_repo(home, state["slug"], state["repo"],
                       excluded=sorted(set(rec.get("excluded") or []) | set(paths_)))
