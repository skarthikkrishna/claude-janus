"""In-place mode helpers (spec 17.2, 11; P2-12).

Ownership in place is what the builder wrote: file-tool writes recorded by the
fence per feature, plus files a builder's shell created that its status note
names under `created:`. Operator edits elsewhere are never the builder's: they
never count toward caps, never appear in the diff, and are never staged.
"""
import json
import os
import re

from janus import gitx, hostos, intake, machine, store, tokens, workspace

DENY_WORDS = ("checkout", "restore", "reset", "stash", "clean", "switch", "rebase", "rm", "mv",
              # more ways to undo or overwrite the operator's files (P2-12 review)
              "revert", "merge", "cherry-pick", "apply", "am", "update-index", "update-ref",
              "symbolic-ref", "branch", "worktree", "checkout-index", "read-tree", "pull", "cp",
              "tee", "truncate", "dd", "unlink", "install", "ln", "rsync", "patch")
DENY = re.compile(r"(?<![A-Za-z0-9_-])(%s)(?![A-Za-z0-9_-])" % "|".join(DENY_WORDS))
# in-place editors and output redirection to anything but /dev/null or a descriptor
DENY_FORMS = re.compile(r"(\bsed\s+(-[A-Za-z]*\s+)*-[A-Za-z]*i|\bperl\s+(-[A-Za-z]*\s+)*-[A-Za-z]*i|"
                        r"-delete\b|>>?\s*(?!/dev/null\b|&\d))")
LITERAL = {"GIT_LITERAL_PATHSPECS": "1"}
CREATED = re.compile(r"created:\s*(.+)", re.I)


def editing_note(home, state):
    """17.2: while a builder order is authorised or live in the operator's checkout, the
    status line says so (the only prevention; a switch parks in_place_moved later)."""
    if state.get("mode") != "in_place" or not state.get("repo"):
        return None
    toks = machine.live_orders(state) + ([state["authorised"]] if state.get("authorised") else [])
    if not any(tokens.role_of(t) == "builder" for t in toks):
        return None
    path = workspace.repo_paths(home).get(state["repo"]) or state["repo"]
    return "builder editing %s on %s, don't switch branch here" % (
        path, state.get("in_place_branch") or "its branch")


def owned_file(home, state):
    return home.local("owned") / ("%s-%s.json" % (state["slug"], state["repo"]))


def owned(home, state):
    try:
        return sorted(set(json.loads(owned_file(home, state).read_text())))
    except (OSError, ValueError):
        return []


def record(home, state, rels):
    """Add paths (relative, forward slashes) to the feature's in-place ownership."""
    p = owned_file(home, state)
    p.parent.mkdir(parents=True, exist_ok=True)
    with hostos.lock(p.with_suffix(".lock"), timeout=5):
        cur = set(owned(home, state))
        new = cur | {r for r in rels if r and not r.startswith("../") and not os.path.isabs(r)}
        if new != cur:
            store.write_text(p, json.dumps(sorted(new)))


def created_from_note(note):
    """`created: a.txt, b/c.txt` lines in a builder's status note (unchecked)."""
    out = []
    for m in CREATED.finditer(note or ""):
        out += [x.strip() for x in re.split(r"[,\s]+", m.group(1)) if x.strip()]
    return out


def valid_created(home, state, ctx, names):
    """Only normalized relative paths of regular files that are new against the base
    (absent from the base tree) and not excluded: a note cannot claim `.`, a
    directory, an operator's tracked file or pathspec magic."""
    base = (state["bases"].get(ctx["repo"]) or {}).get("commit")
    ex = set(excluded(home, state))
    out = []
    for n in names:
        if n != os.path.normpath(n).replace(os.sep, "/") or n.startswith(("/", ".", ":")) or \
                "\\" in n or n in ex:
            continue
        p = os.path.join(os.fspath(ctx["worktree"]), n)
        if not os.path.isfile(p) or os.path.islink(p):
            continue
        if base and gitx.blob_at(ctx["worktree"], base, n) is not None:
            continue
        out.append(n)
    return out


def operator_edited(home, state, worktree, rel):
    """True when `rel` differs from the base commit in the checkout and the builder
    does not own it yet: its first write would take the operator's edits as its own."""
    if rel in owned(home, state):
        return False
    base = (state["bases"].get(state["repo"]) or {}).get("commit")
    now = gitx.hash_file(worktree, rel)
    then = gitx.blob_at(worktree, base, rel) if base else None
    return now is not None and now != then or (now is None and then is not None and
                                               os.path.lexists(os.path.join(os.fspath(worktree), rel)))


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
    if not base:
        raise gitx.GitError(["owned_snapshot"], 1, "no base commit recorded for %s" % ctx["repo"])
    return gitx.owned_snapshot(ctx["worktree"], ctx["objdir"], ctx["index"], base,
                               mine(home, state))


def foreign(ctx, base_tree, now_tree, owned_paths, excluded_paths):
    """Paths changed between two whole-checkout snapshots that are neither owned
    nor excluded: someone else's, never handed to the builder."""
    keep = set(owned_paths) | set(excluded_paths)
    return sorted(p for _, p in gitx.diff_names(ctx["worktree"], ctx["objdir"], ctx["index"],
                                                base_tree, now_tree) if p not in keep)


def exclude(home, state, paths_):
    fp = home.feature(state["slug"]).dir / "feature.json"
    doc = store.read_json(fp, "feature") or {}
    rec = (doc.get("repos") or {}).get(state["repo"]) or {}
    intake.record_repo(home, state["slug"], state["repo"],
                       excluded=sorted(set(rec.get("excluded") or []) | set(paths_)))
