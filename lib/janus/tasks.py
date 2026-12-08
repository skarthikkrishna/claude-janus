"""A feature task as an order needs it (P5-01): the ingested `tasks.jsonl` row with its
stamped pointers, and the text of its requirements from the approved spec, so the
builder and the judge both see what the task must do."""
import json

from janus import drafts, slices


def _rows(home, state):
    p = home.feature(state["slug"]).dir / "tasks.jsonl"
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
    out = {}
    for line in text.splitlines():
        m = drafts.REQ_LINE.match(line)
        if m:
            out[m.group(1)] = line[m.end():].strip(" :.)*")
    return out


def current(home, state):
    """The current task, full; the small path's synthesised task as it is."""
    t = state.get("task") or {}
    if state.get("size") not in ("M", "L") or not t.get("id"):
        return t
    row = next((x for x in _rows(home, state) if x.get("id") == t["id"]), None)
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


def stamp_file(home, state, blob_of):
    """Stamp the ingested design's pointers (5.4) and write tasks.jsonl back."""
    p = home.feature(state["slug"]).dir / "tasks.jsonl"
    tasks = _rows(home, state)
    if not tasks:
        return []
    stamped = slices.stamp(tasks, blob_of)
    from janus import store
    store.write_text(p, "".join(json.dumps(t, sort_keys=True) + "\n" for t in stamped))
    return stamped
