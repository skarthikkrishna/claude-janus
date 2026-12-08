"""Knowledge cards (spec 13.4; P4-13).

`knowledge/<repo>/<kind>.md`, kinds commands, tests, style, rules, reuse; at most 40
lines; every line ends `[path@blob]`. `commands` and `tests` are derived here from
manifests at a commit; `style`, `rules` and `reuse` are the cartographer's, ingested
with the evidence rule (drafts.validate_knowledge). When an order is compiled, every
line is checked against the commit the order works from: a line whose cited blob no
longer matches is withheld and named in the order (compiler `RULES LEFT OUT`).
Re-derivation is a cartographer order the operator asks for; never automatic.
"""
import json
import re

from janus import gitx, store

KINDS = ("commands", "tests", "style", "rules", "reuse")
CARTOGRAPHER_KINDS = ("style", "rules", "reuse")
CITATION = re.compile(r"\[([^\]@\s]+)@([0-9a-f]{7,40})\]\s*$")
MAX_LINES = 40


def card_path(home, repo, kind):
    return home.knowledge(repo) / ("%s.md" % kind)


def has_cartographer_cards(home, repo):
    return any(card_path(home, repo, k).exists() for k in CARTOGRAPHER_KINDS)


def _tree(checkout, commit):
    from janus import graph
    return graph.tree(checkout, commit)


def derive(home, repo, checkout, commit):
    """Write the `commands` and `tests` cards from manifests at `commit` (13.4)."""
    t = _tree(checkout, commit)
    cmds, tests = [], []

    def cite(p):
        return "[%s@%s]" % (p, t[p][:12])
    if "package.json" in t:
        try:
            doc = json.loads(gitx.run(["cat-file", "blob", t["package.json"]], checkout))
        except (ValueError, gitx.GitError):
            doc = {}
        for name, script in sorted((doc.get("scripts") or {}).items())[:20]:
            cmds.append("- `npm run %s` runs `%s` %s" % (name, str(script)[:120], cite("package.json")))
    if "pom.xml" in t:
        cmds.append("- Maven build: `mvn -q -B verify` %s" % cite("pom.xml"))
    for s in ("settings.gradle", "settings.gradle.kts"):
        if s in t:
            cmds.append("- Gradle build: `gradle -q check` %s" % cite(s))
    if "pyproject.toml" in t:
        cmds.append("- Python tests: `python3 -m pytest` (or the repo's approved check) %s"
                    % cite("pyproject.toml"))
    from janus import workspace
    for root in workspace.test_roots(sorted(t)):
        first = next(p for p in sorted(t) if p.startswith(root))
        tests.append("- tests live under `%s` %s" % (root, cite(first)))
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
        t = _tree(checkout, commit)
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
            out.append(dict(c, path="%s.md %s" % (c["kind"], c["path"])))
        else:
            out.append(c)
    return out


def stale_count(home, repo, checkout, commit):
    return sum(1 for c in cards(home, repo, checkout, commit) if c["stale"])
