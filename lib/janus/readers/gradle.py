"""Reader: Gradle build and settings files (P4-08, spec 13.2), patterns over known
forms, reliability low: settings `rootProject.name` and `include`; `group`; string
notations `'g:a:v'` and catalog references `libs.x` in a `dependencies {}` block.
Anything else inside `dependencies {}` (a loop, a variable, a call that is not a known
configuration) is code: one `unparsed` fact.
"""
import re

from janus.readers import fact, register, unparsed


CONFIGS = ("implementation", "api", "compileOnly", "runtimeOnly", "testImplementation",
           "testRuntimeOnly", "testCompileOnly", "annotationProcessor", "kapt", "classpath")
STR = r"""(?:'([^'$]*)'|"([^"$]*)")"""
DEP_STR = re.compile(r"^({})\s*\(?\s*{}\s*\)?$".format("|".join(CONFIGS), STR))
DEP_CAT = re.compile(r"^({})\s*\(?\s*libs\.([A-Za-z0-9_.-]+)\s*\)?$".format("|".join(CONFIGS)))
DEP_PROJ = re.compile(r"^({})\s*\(?\s*project\s*\(\s*{}\s*\)\s*\)?$".format("|".join(CONFIGS), STR))


def _blocks(text, name):
    """Bodies of `name { ... }` blocks (balanced braces; strings with braces are rare
    enough in dependency blocks that a brace inside a string is refused below)."""
    out, i = [], 0
    rx = re.compile(rf"(^|[\s;]){re.escape(name)}\s*\{{")
    while True:
        m = rx.search(text, i)
        if not m:
            return out
        depth, j = 1, m.end()
        while j < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            j += 1
        if depth:
            raise ValueError(f"unbalanced braces after {name}")
        out.append(text[m.end():j - 1])
        i = j


def _strip_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)//.*$", "", text)


@register("gradle", 1, ["build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"])
def read_gradle(path, text, ctx):
    src = _strip_comments(text)
    base = path.rsplit("/", 1)[-1]
    out = []
    if base.startswith("settings"):
        m = re.search(rf"rootProject\.name\s*=\s*{STR}", src)
        if m:
            out.append(fact("module", "gradle-root:" + (m.group(1) or m.group(2)), None, "low"))
        for inc in re.finditer(r"(?m)^\s*include\s*\(?(.*?)\)?\s*$", src):
            for s in re.findall(STR, inc.group(1)):
                out.append(fact("module", "gradle-include:" + (s[0] or s[1]).lstrip(":"), None, "low"))
        return out
    try:
        deps = _blocks(src, "dependencies")
    except ValueError as e:
        return unparsed(path, str(e))
    for body in deps:
        for raw in body.splitlines():
            line = raw.strip().rstrip(";")
            if not line:
                continue
            m = DEP_STR.match(line)
            if m:
                coord = (m.group(2) or m.group(3)).split(":")
                if len(coord) < 2:
                    return unparsed(path, f"dependency notation {line[:60]!r}")
                out.append(fact("requires", f"maven:{coord[0]}:{coord[1]}",
                                {"version": coord[2] if len(coord) > 2 else None}, "low"))
                continue
            m = DEP_CAT.match(line)
            if m:
                alias = m.group(2).replace(".", "-")
                out.append(fact("requires", "catalog:" + alias, {"via": "catalog"}, "low"))
                continue
            if DEP_PROJ.match(line):
                continue  # a sibling project in the same build: not an edge between repos
            return unparsed(path, f"dependencies declared through code: {line[:60]!r}")
    g = re.search(rf"(?m)^\s*group\s*=\s*{STR}", src)
    if g:
        out.append(fact("module", "gradle-group:" + (g.group(1) or g.group(2)), None, "low"))
    return out
