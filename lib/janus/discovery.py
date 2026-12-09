"""Discovery adapters the operator supplies (plan 4.9; P4-11): facts the readers cannot
see (a service registry, a contract index), in the store's own row format.

Two adapters, listed under `discovery` in workspace.json (`set discovery: <file>`
adds a static one, spec 7.5); graph.all_facts() merges what they return:

  {"kind": "static", "path": "<file of JSON lines>"}
  {"kind": "command", "argv": ["prog", "arg", ...], "timeout_s": 30}

Each row: {"repo": <registered id>, "kind": provides|requires|module|contract|
declared_key, "key": <string>, "value": any, "path": optional}. `run()` returns
(facts by repo, problems). One malformed row voids the whole batch: an adapter's
output is all or nothing, and a voided batch is an `unparsed` fact for every repo it
named, so fan-out turns unknown instead of quietly missing an edge.
"""
import json
import os

from janus import hostos, store

ROW_KINDS = ("provides", "requires", "module", "contract", "declared_key")


def _rows(text):
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip():
            yield n, line


def parse(text, repo_ids, source):
    facts, problems, named = {}, [], set()
    for n, line in _rows(text):
        try:
            row = json.loads(line)
        except ValueError:
            problems.append("%s row %d is not JSON" % (source, n))
            continue
        if not isinstance(row, dict):
            problems.append("%s row %d is not an object" % (source, n))
            continue
        if isinstance(row.get("repo"), str):
            named.add(row["repo"])
        why = None
        if row.get("repo") not in repo_ids:
            why = "repo %r is not registered" % row.get("repo")
        elif row.get("kind") not in ROW_KINDS:
            why = "kind must be one of %s" % ", ".join(ROW_KINDS)
        elif not isinstance(row.get("key"), str) or not row["key"].strip():
            why = "key must be a non-empty string"
        elif set(row) - {"repo", "kind", "key", "value", "path"}:
            why = "unknown fields %s" % ", ".join(sorted(set(row) - {"repo", "kind", "key", "value", "path"}))
        if why:
            problems.append("%s row %d: %s" % (source, n, why))
            continue
        facts.setdefault(row["repo"], []).append({
            "repo": row["repo"], "path": row.get("path") or "(discovered: %s)" % source,
            "blob": None, "kind": row["kind"], "key": row["key"], "value": row.get("value"),
            "reliability": "declared"})
    if problems:  # all or nothing
        void = {}
        for r in sorted(named & set(repo_ids)) or sorted(repo_ids):
            void[r] = [{"repo": r, "path": "(discovered: %s)" % source, "blob": None,
                        "kind": "unparsed", "key": "(discovered: %s)" % source,
                        "value": problems[0], "reliability": "none"}]
        return void, problems
    return facts, []


def run(adapter, repo_ids):
    kind = adapter.get("kind")
    if kind == "static":
        source = adapter.get("path", "?")
        try:
            with open(source, encoding="utf-8") as f:
                text = f.read()
        except OSError as e:
            return parse('{"malformed": true}', repo_ids, "static %s (%s)" % (source, e.strerror))
        return parse(text, repo_ids, "static %s" % source)
    if kind == "command":
        argv = adapter.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            return parse("x", repo_ids, "command (argv must be a list of strings)")
        source = "command %s" % argv[0]
        try:  # the seam: processes start only through hostos (no shell, no terminal)
            r = hostos.spawn(argv, cwd=os.getcwd(), env=dict(os.environ),
                             timeout=float(adapter.get("timeout_s") or 30), grace=2.0)
        except OSError as e:
            return parse("x", repo_ids, "%s (%s)" % (source, type(e).__name__))
        if r.timed_out:
            return parse("x", repo_ids, "%s (timed out)" % source)
        if r.exit != 0:
            return parse("x", repo_ids, "%s (exit %d)" % (source, r.exit))
        return parse(r.stdout.decode("utf-8", "replace"), repo_ids, source)
    return parse("x", repo_ids, "adapter kind %r" % kind)


_RUN = {}  # adapter -> its result, once per process (a hook is one short process)


def adapters(home):
    return (store.read_json(home.workspace_json, "workspace") or {}).get("discovery") or []


def facts(home, repo_ids):
    """Facts by repo from every configured adapter, for the repos asked about."""
    out = {}
    ids = set(repo_ids)
    for a in adapters(home):
        key = json.dumps(a, sort_keys=True) + "|" + ",".join(sorted(ids))
        if key not in _RUN:
            _RUN[key] = run(a, ids)[0]
        for repo, rows in _RUN[key].items():
            out.setdefault(repo, []).extend(rows)
    return out


def add_static(home, path, repo_ids):
    """`set discovery: <file>`: check the file now (all or nothing), then list it.
    Returns the number of facts it gives; raises ValueError with the first problem."""
    path = os.path.abspath(os.path.expanduser(path.strip()))
    got, problems = run({"kind": "static", "path": path}, set(repo_ids))
    if problems:
        raise ValueError(problems[0])
    ws = store.read_json(home.workspace_json, "workspace")
    keep = [a for a in ws.get("discovery") or [] if a != {"kind": "static", "path": path}]
    ws["discovery"] = keep + [{"kind": "static", "path": path}]
    store.write_json(home.workspace_json, "workspace", ws)
    _RUN.clear()
    return sum(len(v) for v in got.values())
