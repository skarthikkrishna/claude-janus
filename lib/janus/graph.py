"""The workspace graph (spec 13.1; P4-04): facts per repo, a blob cache, edges on
demand, fan-out tri-state.

Facts live in `graph/facts/<repo>.jsonl`, one JSON object a line:
`{repo, path, blob, kind, key, value, reliability}`, kind one of provides, requires,
module, contract, declared_key, unparsed. `graph/index.json` records, per repo, the
commit the facts were taken at and the reader versions. Extraction reads only git
objects at a commit (`ls-tree`, `cat-file`), never a working tree, and is a pure
function of (path, blob content, the repo's remote), cached under `graph/blobs/` by
that triple. Edges are the join of one repo's `requires.key` to another repo's
`provides.key`, computed when asked.

Inside one repo the edges are import edges between source files (spec 23.2), read
lazily: `neighbourhood()` starts from a feature's anchor files and reads only the files
a few edges away, so its cost follows the feature, not the repository.
"""
import hashlib
import json
import re

from janus import definitions, discovery, gitx, imports, store
from janus.readers import match, reader_versions

KINDS = ("provides", "requires", "module", "contract", "declared_key", "unparsed")
UNKNOWN, KNOWN, NONE = "unknown", "known", "none"


def _facts_path(home, repo):
    return home.graph / "facts" / (f"{repo}.jsonl")


def _index_path(home):
    return home.graph / "index.json"


def read_index(home):
    try:
        with open(_index_path(home), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write_index(home, index):
    store.write_text(_index_path(home), json.dumps(index, indent=1, sort_keys=True) + "\n")


def read_facts(home, repo):
    out = []
    try:
        with open(_facts_path(home, repo), encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    out.append(json.loads(line))
    except OSError:
        pass
    return out


def write_facts(home, repo, facts):
    facts = sorted(facts, key=lambda x: (x["path"], x["kind"], x["key"], json.dumps(x.get("value"))))
    store.write_text(_facts_path(home, repo),
                     "".join(json.dumps(x, sort_keys=True) + "\n" for x in facts))


# --- extraction -------------------------------------------------------------------------

def tree(checkout, commit, env=None):
    """{path: blob sha} of a commit's (or tree's) tree, regular files only."""
    out = {}
    for line in gitx.run(["ls-tree", "-r", "-z", commit], checkout, extra_env=env).split("\0"):
        if not line:
            continue
        meta, path = line.split("\t", 1)
        mode, typ, sha = meta.split()
        if typ == "blob" and not mode.startswith("12"):  # no symlinks
            out[path] = sha
    return out


def _cache_file(home, path, blob, remote):
    h = hashlib.sha256(("{}\0{}\0{}".format(path, blob, remote or "")).encode()).hexdigest()
    return home.graph / "blobs" / h[:2] / (f"{h}.json")


def extract_file(home, checkout, path, blob, remote, env=None):
    """Facts of one file, from the cache or by reading the blob. Reader errors are not
    silent: they become one `unparsed` fact."""
    cf = _cache_file(home, path, blob, remote)
    try:
        with open(cf, encoding="utf-8") as f:
            doc = json.load(f)
        if doc.get("versions") == reader_versions():
            return doc["facts"]
    except (OSError, ValueError):
        pass
    reader = match(path)
    if reader is None:
        return []
    try:
        text = gitx.run(["cat-file", "blob", blob], checkout, extra_env=env)
    except gitx.GitError as e:
        return [{"kind": "unparsed", "key": path, "value": f"unreadable: {e}",
                 "reliability": "none"}]
    try:
        facts = reader.read(path, text, {"remote": remote})
    except Exception as e:  # noqa: BLE001 - fail-safe: a reader bug must not become a silent "no facts"
        facts = [{"kind": "unparsed", "key": path,
                  "value": f"{reader.name} reader failed: {type(e).__name__}",
                  "reliability": "none"}]
    store.write_text(cf, json.dumps({"versions": reader_versions(), "facts": facts}))
    return facts


def extract(home, repo, checkout, commit, *, paths=None, previous=None, remote=None,
            declared=None, env=None):
    """Facts for `repo` at `commit`. With `paths` and `previous` (facts at the old
    commit), only those paths are re-read and the rest kept (13.3's targeted update)."""
    t = tree(checkout, commit, env)
    keep = [] if previous is None else [f for f in previous if f["path"] not in set(paths or ())]
    todo = sorted(t) if paths is None else sorted(p for p in paths if p in t)
    facts = [f for f in keep if f.get("reliability") != "declared"]
    for p in todo:
        if match(p) is None:
            continue
        for f in extract_file(home, checkout, p, t[p], remote, env):
            facts.append(dict(f, repo=repo, path=p, blob=t[p]))
    return facts + declared_keys(repo, checkout, commit, declared, env)


def relevant(path):
    """Is the path graph-relevant (some reader reads it)?"""
    return match(path) is not None


def index_repo(home, rec, checkout, commit, *, facts):
    write_facts(home, rec["id"], facts)
    index = read_index(home)
    index[rec["id"]] = {"commit": commit, "extractor_versions": reader_versions()}
    _write_index(home, index)


# --- declared keys (13.2: operator-declared strings, by git grep at the commit) -----------

def declared_keys(repo, checkout, commit, declared, env=None):
    """`declared` is [{key, provider}]: the provider repo provides `key:<name>`; any
    other repo where `git grep -F` finds the name requires it."""
    out = []
    for d in declared or ():
        name = d["key"]
        if d.get("provider") == repo:
            out.append({"repo": repo, "path": "(declared)", "blob": None, "kind": "provides",
                        "key": "key:" + name, "value": None, "reliability": "declared"})
            continue
        hits = gitx.run(["grep", "-l", "-F", "-e", name, commit, "--"], checkout, check=False,
                        extra_env=env)
        files = sorted({h.split(":", 1)[1] for h in hits.splitlines() if ":" in h})
        if files:
            out.append({"repo": repo, "path": files[0], "blob": None, "kind": "requires",
                        "key": "key:" + name, "value": {"files": files[:10]},
                        "reliability": "declared"})
    return out


# --- resolution: what one file cannot know ---------------------------------------------------

def resolve(facts_by_repo):
    """Fill what needs another file: Gradle root coordinates (settings + root build
    file), version-catalog references, Maven `${...}` from the in-workspace parent
    chain, and proto imports no file of the repo provides. Pure; returns new lists."""
    props_of = {}  # maven coordinate -> (props, parent coordinate)
    for facts in facts_by_repo.values():
        for f in facts:
            if f["kind"] == "module" and f["key"].startswith("maven-props:"):
                props_of["maven:" + f["key"][len("maven-props:"):]] = (
                    f["value"].get("props") or {}, f["value"].get("parent"))

    def chain_props(coord, seen=()):
        if coord not in props_of or coord in seen:
            return {}
        own, parent = props_of[coord]
        merged = dict(chain_props(parent, seen + (coord,))) if parent else {}
        merged.update({k: v for k, v in own.items() if v})
        return merged

    def fill(key, props):
        return re.sub(r"\$\{([^}]+)\}", lambda m: props.get(m.group(1), m.group(0)), key)

    out = {}
    for repo, facts in facts_by_repo.items():
        res = []
        catalog = {f["key"][len("gradle-catalog:"):]: f["value"] for f in facts
                   if f["kind"] == "module" and f["key"].startswith("gradle-catalog:")}
        roots = [f["key"][len("gradle-root:"):] for f in facts
                 if f["kind"] == "module" and f["key"].startswith("gradle-root:")
                 and "/" not in f["path"]]
        groups = [f["key"][len("gradle-group:"):] for f in facts
                  if f["kind"] == "module" and f["key"].startswith("gradle-group:")
                  and "/" not in f["path"]]
        proto_have = {f["key"] for f in facts if f["kind"] == "provides" and f["key"].startswith("proto:")}
        pom_coord = {f["path"]: "maven:" + f["key"][len("maven-props:"):] for f in facts
                     if f["kind"] == "module" and f["key"].startswith("maven-props:")}
        for f in facts:
            f = dict(f)
            if f["kind"] == "requires" and f["key"].startswith("catalog:"):
                alias = f["key"][len("catalog:"):]
                if alias not in catalog:
                    res.append(dict(f, kind="unparsed", key=f["path"],
                                    value=f"libs.{alias} is not in the version catalog"))
                    continue
                f["key"] = catalog[alias]
            if "${" in f["key"] and f["path"] in pom_coord:
                f["key"] = fill(f["key"], chain_props(pom_coord[f["path"]]))
            if f["kind"] == "module" and f["key"].startswith("proto-import:"):
                k = "proto:" + f["key"][len("proto-import:"):]
                if k not in proto_have:
                    res.append(dict(f, kind="requires", key=k))
                continue
            res.append(f)
        if roots and groups:
            res.append({"repo": repo, "path": "settings", "blob": None, "kind": "provides",
                        "key": f"maven:{groups[0]}:{roots[0]}", "value": None,
                        "reliability": "low"})
        out[repo] = res
    return out


# --- the joins -----------------------------------------------------------------------------

def all_facts(home, repos):
    """Facts per repo: the readers' (on disk) plus the operator's discovery adapters."""
    found = discovery.facts(home, repos)
    return {r: read_facts(home, r) + found.get(r, []) for r in repos}


def edges(facts_by_repo):
    """[(consumer, provider, key)] across repos, sorted, without duplicates."""
    facts_by_repo = resolve(facts_by_repo)
    providers = {}
    for repo, facts in facts_by_repo.items():
        for f in facts:
            if f["kind"] == "provides":
                providers.setdefault(f["key"], set()).add(repo)
    out = set()
    for repo, facts in facts_by_repo.items():
        for f in facts:
            if f["kind"] == "requires":
                for p in providers.get(f["key"], ()):
                    if p != repo:
                        out.add((repo, p, f["key"]))
    return sorted(out)


def unparsed(facts_by_repo):
    facts_by_repo = resolve(facts_by_repo)
    return sorted({(r, f["path"]) for r, fs in facts_by_repo.items() for f in fs
                   if f["kind"] == "unparsed"})


def fanout(facts_by_repo, repo):
    """(state, count): unknown when the repo has an unparsed manifest; known with the
    number of consumer repos when above zero; unknown when any repo's manifest is
    unparsed (it might consume this one); else verified none (4.9, 13.2)."""
    bad = {r for r, _ in unparsed(facts_by_repo)}
    if repo in bad:
        return UNKNOWN, None
    consumers = {c for c, p, _ in edges(facts_by_repo) if p == repo}
    if consumers:
        return KNOWN, len(consumers)
    if bad:
        return UNKNOWN, None
    return NONE, 0


def neighbours(facts_by_repo, repos):
    """Repos one edge away from any of `repos`, either direction (13.3's scope)."""
    want = set(repos)
    out = set()
    for c, p, _ in edges(facts_by_repo):
        if c in want:
            out.add(p)
        if p in want:
            out.add(c)
    return sorted(out - want)


# --- inside one repo: source files, their definitions and import edges (23.2) ----------------

NEAR_FILES, IMPORTER_CANDIDATES, NEAR_KEPT = 40, 10, 8


def _blob_text(checkout, sha):
    try:
        return gitx.run(["cat-file", "blob", sha], checkout)
    except gitx.GitError:
        return None


def go_modules(checkout, t):
    """{directory: module path} for every go.mod in the tree."""
    out = {}
    for p in t:
        if p == "go.mod" or p.endswith("/go.mod"):
            m = re.search(r"^module\s+(\S+)", _blob_text(checkout, t[p]) or "", re.M)
            if m:
                out[p[:-len("go.mod")].rstrip("/")] = m.group(1)
    return out


def _importers(checkout, commit, path, files, mods, t):
    """Edges into `path`: files that contain its name (`git grep -w`), kept when their
    own import lines name it (exact); a JVM file of the same package that only mentions
    the class needs no import, so that edge is approximate."""
    word = imports.needle(path)
    hits = gitx.run(["grep", "-l", "-w", "-F", "-e", word, commit, "--"], checkout, check=False)
    found = [h.split(":", 1)[1] for h in hits.splitlines() if ":" in h]
    out = []
    for cand in [f for f in found if f != path and f.endswith(imports.LANGUAGES)][:IMPORTER_CANDIDATES]:
        text = _blob_text(checkout, t[cand]) if cand in t else None
        if text is None:
            continue
        if path in imports.edges(cand, text, files, mods)[0]:
            out.append((cand, path, "exact"))
        elif path.endswith(imports.JVM) and cand.endswith(imports.JVM) and \
                cand.rsplit("/", 1)[0] == path.rsplit("/", 1)[0]:
            out.append((cand, path, "approximate"))
    return out


def neighbourhood(home, repo, checkout, commit, anchors, *, hops=2, cap=NEAR_FILES):
    """The files within `hops` import edges of `anchors` at `commit`, at most `cap`:
    {"files": {path: {blob, definitions, reliability, unparsed}}, "edges": [[from, to,
    reliability]]}. Importers are looked for around the anchors only (one grep each).
    The last few answers are kept by (commit, anchors), like other facts."""
    key = hashlib.sha256(json.dumps([commit, sorted(anchors), hops, cap]).encode()).hexdigest()[:16]
    kept_path = home.graph / "near" / f"{repo}.json"
    kept = store.read_json(kept_path, default={}) or {}
    if key in kept:
        return kept[key]
    t = tree(checkout, commit)
    files, mods = imports.Files(t), go_modules(checkout, t)
    seen, edges_, frontier = {}, set(), [a for a in anchors if a in t]
    for hop in range(hops + 1):
        nxt = []
        for path in frontier:
            if path in seen or len(seen) >= cap:
                continue
            text = _blob_text(checkout, t[path]) or ""
            defs, how = definitions.extract(path, text)
            out, unparsed = imports.edges(path, text, files, mods)
            seen[path] = {"blob": t[path], "reliability": how, "unparsed": unparsed,
                          "definitions": [{k: d[k] for k in ("name", "kind", "line")} for d in defs
                                          if d["kind"] != "constant"]}
            found = [(path, o, "exact") for o in out]
            if hop == 0:
                found += _importers(checkout, commit, path, files, mods, t)
            edges_ |= set(found)
            nxt += [x for e in found for x in e[:2] if x not in seen]
        frontier = list(dict.fromkeys(nxt))
    result = {"files": seen, "edges": sorted([list(e) for e in edges_
                                              if e[0] in seen and e[1] in seen])}
    kept = dict(list(kept.items())[-(NEAR_KEPT - 1):], **{key: result})
    store.write_text(kept_path, json.dumps(kept, sort_keys=True))
    return result
