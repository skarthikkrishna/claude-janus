"""A feature task as an order needs it (P5-01): the ingested `tasks.jsonl` row with its
stamped pointers, and the text of its requirements from the approved spec, so the
builder and the judge both see what the task must do."""
import json

from janus import drafts, knowledge, machine, owners, slices, store


def rows(home, state):
    p = home.feature(state["slug"]).tasks
    try:
        tasks, _ = slices.parse_tasks(p.read_text(encoding="utf-8"))
    except OSError:
        return []
    return tasks


def requirement_texts(home, state):
    try:
        text = home.feature(state["slug"]).spec.read_text(encoding="utf-8")
    except OSError:
        return {}
    return {r: body for r, _, body in drafts.requirements(text)}


def current(home, state):
    """The current task, full; the small path's synthesised task as it is."""
    t = state.get("task") or {}
    if not machine.is_feature(state) or not t.get("id"):
        return t
    row = next((x for x in rows(home, state) if x.get("id") == t["id"]), None)
    if row is None:
        return t
    texts = requirement_texts(home, state)
    return dict(row, requirement_texts={r: texts.get(r, "") for r in row.get("requirement_ids", [])})


def owned(task):
    """A task's owned paths (5.4). Only a task with neither `owns` nor `new` (the small
    path) owns the whole repo; a task that only creates files owns nothing else (live
    P5-09: an empty `owns` fell back to the repo and let t01 write t02's files)."""
    owns = [o for o in task.get("owns") or [] if isinstance(o, str)]
    return owns if owns or task.get("new") else ["."]


def plan(tasks):
    """{slice: [task ids in file order]} for the machine (plan_recorded)."""
    out = {}
    for t in tasks:
        out.setdefault(str(t.get("slice")), []).append(t["id"])
    return out


def delta(home, state):
    """The feature's ingested delta.json rows; [] when it has none."""
    try:
        rows = json.loads((home.feature(state["slug"]).dir / drafts.DELTA_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in rows if isinstance(d, dict)] if isinstance(rows, list) else []


def owner_rows(home, state, repo):
    """The ownership map a feature works under in `repo` (23.3): the repo's map with the
    feature's delta applied."""
    if not repo:
        return []
    return owners.apply_delta(knowledge.read_map(home, repo),
                              [d for d in delta(home, state) if d.get("repo") == repo])


def stamp_file(home, state, blob_of, rows_of):
    """Stamp the ingested design's pointers (5.4), give each task the `owns` its owner
    brings when the planner wrote none (23.3; `rows_of(slice)` is that slice's map), and
    write tasks.jsonl back."""
    p = home.feature(state["slug"]).tasks
    tasks = rows(home, state)
    if not tasks:
        return []
    stamped = [dict(t, owns=owners.derived_owns(t, rows_of(t.get("slice"))))
               for t in slices.stamp(tasks, blob_of)]
    store.write_text(p, "".join(json.dumps(t, sort_keys=True) + "\n" for t in stamped))
    return stamped
