"""Knowledge cards (spec 13.4; P4-13).

`knowledge/<repo>/<kind>.md`, kinds commands, tests, style, rules; at most 40 lines;
every line ends `[path@blob]`. `commands` and `tests` are derived here from manifests
at a commit; `style` and `rules` are the cartographer's, ingested with the evidence
rule (drafts.validate_knowledge). The cartographer's third file is the ownership map,
`knowledge/<repo>/owners.json` (23.1): its rows cite surface names by blob and go
stale the same way. When an order is compiled, every
line is checked against the commit the order works from: a line whose cited blob no
longer matches is withheld and named in the order (compiler `RULES LEFT OUT`).
Re-derivation is a cartographer order the operator asks for; never automatic.
"""
import json
import re

from janus import gitx, graph, owners, store, workspace

KINDS = ("commands", "tests", "style", "rules")
CARTOGRAPHER_KINDS = ("style", "rules")
MAP_FILE = "owners.json"
CITATION = re.compile(r"\[([^\]@\s]+)@([0-9a-f]{7,40})\]\s*$")
MAX_LINES = 40


def card_path(home, repo, kind):
    return home.knowledge(repo) / (f"{kind}.md")


def has_cartographer_cards(home, repo):
    return any(card_path(home, repo, k).exists() for k in CARTOGRAPHER_KINDS) or \
        map_path(home, repo).exists()


def map_path(home, repo):
    return home.knowledge(repo) / MAP_FILE


def read_map(home, repo):
    """The repo's ownership rows as written; [] before the first cartographer order."""
    try:
        doc = store.read_json(map_path(home, repo), "owners") or {}
    except (ValueError, store.StoreError):
        return []
    return [r for r in doc.get("rows") or [] if isinstance(r, dict)]


def write_map(home, repo, rows):
    store.write_json(map_path(home, repo), "owners", {"rows": rows})


def map_rows(home, repo, checkout, commit):
    """The map as an order may use it at `commit`: every row with `stale` set (a cited
    blob no longer matches, or the tree cannot be read)."""
    rows = read_map(home, repo)
    try:
        t = graph.tree(checkout, commit) if rows else {}
    except gitx.GitError:
        return [dict(r, stale=True) for r in rows]
    return owners.mark_stale(rows, t.get)


def map_misses(home, repo, anchors):
    """True when the map does not cover a feature's anchor files well enough to plan
    with: fewer than half of them have an owner. The cartographer then maps what is
    near them before the design (23.1: the map grows one feature at a time)."""
    tree = owners.Tree(read_map(home, repo))
    owned = sum(1 for a in anchors if tree.owner_of(a))
    return bool(anchors) and owned * 2 < len(anchors)


def derive(home, repo, checkout, commit):
    """Write the `commands` and `tests` cards from manifests at `commit` (13.4)."""
    t = graph.tree(checkout, commit)
    cmds, tests = [], []

    def cite(p):
        return f"[{p}@{t[p][:12]}]"
    if "package.json" in t:
        try:
            doc = json.loads(gitx.run(["cat-file", "blob", t["package.json"]], checkout))
        except (ValueError, gitx.GitError):
            doc = {}
        for name, script in sorted((doc.get("scripts") or {}).items())[:20]:
            cmds.append("- `npm run {}` runs `{}` {}".format(name, str(script)[:120], cite("package.json")))
    if "pom.xml" in t:
        cmds.append("- Maven build: `mvn -q -B verify` {}".format(cite("pom.xml")))
    for s in ("settings.gradle", "settings.gradle.kts"):
        if s in t:
            cmds.append(f"- Gradle build: `gradle -q check` {cite(s)}")
    if "pyproject.toml" in t:
        cmds.append("- Python tests: `python3 -m pytest` (or the repo's approved check) {}".format(
                cite("pyproject.toml")))
    for root in workspace.test_roots(sorted(t)):
        first = next(p for p in sorted(t) if p.startswith(root))
        tests.append(f"- tests live under `{root}` {cite(first)}")
    written = {}
    for kind, lines in (("commands", cmds), ("tests", tests)):
        if lines:
            store.write_text(card_path(home, repo, kind), "\n".join(lines[:MAX_LINES]) + "\n")
            written[kind] = len(lines[:MAX_LINES])
    return written


def cards(home, repo, checkout, commit):
    """Every card line as {kind, text, path, blob, stale}: stale when the cited path is
    not in the commit's tree or its blob no longer starts with the cited one."""
    try:
        t = graph.tree(checkout, commit)
    except gitx.GitError:
        t = None
    out = []
    for kind in KINDS:
        p = card_path(home, repo, kind)
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            m = CITATION.search(line)
            if not line.strip() or not m:
                continue
            text = line[:m.start()].strip().lstrip("-* ").strip()
            stale = t is None or not (t.get(m.group(1)) or "").startswith(m.group(2))
            out.append({"kind": kind, "text": text, "path": m.group(1), "blob": m.group(2),
                        "stale": stale})
    return out


def rules_for_order(home, repo, checkout, commit):
    """The compiler's `rules`: current lines first by kind; stale lines kept so the
    compiler leaves them out by name (`<kind>.md` + path@blob)."""
    out = []
    for c in cards(home, repo, checkout, commit):
        if c["stale"]:
            out.append(dict(c, path="{}.md {}".format(c["kind"], c["path"])))
        else:
            out.append(c)
    return out
