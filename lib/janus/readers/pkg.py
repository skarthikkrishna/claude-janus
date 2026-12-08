"""Readers: JSON (package.json, lockfiles, tsconfig) and requirements files (P4-05)."""
import json
import re

from janus.readers import Unparsed, fact, register, unparsed

NPM_DEPS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")


def pypi(name):
    """PEP 503 normalisation."""
    return "pypi:" + re.sub(r"[-_.]+", "-", name).lower()


@register("json", 1, ["package.json", "package-lock.json", "tsconfig.json", "tsconfig.*.json"])
def read_json(path, text, ctx):
    try:
        doc = json.loads(text)
    except ValueError as e:
        return unparsed(path, "not JSON: %s" % e)
    if not isinstance(doc, dict):
        return unparsed(path, "not a JSON object")
    base = path.rsplit("/", 1)[-1]
    out = []
    if base == "package.json":
        if isinstance(doc.get("name"), str):
            out.append(fact("provides", "npm:" + doc["name"], doc.get("version")))
        for sect in NPM_DEPS:
            deps = doc.get(sect) or {}
            if not isinstance(deps, dict):
                return unparsed(path, "%s is not an object" % sect)
            for name, spec in sorted(deps.items()):
                out.append(fact("requires", "npm:" + name, {"spec": spec, "section": sect}))
        ws = doc.get("workspaces")
        if isinstance(ws, dict):
            ws = ws.get("packages")
        for w in ws or []:
            out.append(fact("module", "npm-workspace:" + str(w)))
    elif base == "package-lock.json":
        for p, meta in sorted((doc.get("packages") or {}).items()):
            if p.startswith("node_modules/") and isinstance(meta, dict):
                out.append(fact("module", "npm-locked:" + p[len("node_modules/"):], meta.get("version")))
    else:  # tsconfig: path aliases are module facts, never edges
        for alias, targets in sorted(((doc.get("compilerOptions") or {}).get("paths") or {}).items()):
            out.append(fact("module", "ts-path:" + alias, targets))
    return out


REQ_LINE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(.*)$")
EGG = re.compile(r"#egg=([A-Za-z0-9._-]+)")


@register("requirements", 1, ["requirements*.txt", "requirements/*.txt", "*/requirements/*.txt"])
def read_requirements(path, text, ctx):
    out = []
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-r ", "--requirement ", "-c ", "--constraint ")):
            ref = line.split(None, 1)[1].strip()
            out.append(fact("module", "requirements-include:" + ref))
            continue
        if line.startswith("-e ") or "://" in line or line.startswith(("git+", ".", "/")):
            target = line[3:].strip() if line.startswith("-e ") else line
            m = EGG.search(target) or re.search(r"^([A-Za-z0-9._-]+)\s*@\s*\S+", target)
            if m:
                out.append(fact("requires", pypi(m.group(1)), {"ref": target}))
            else:
                out.append(fact("module", "requirements-ref:" + target))
            continue
        if line.startswith("-"):  # other pip options (--index-url, ...) carry no dependency
            continue
        m = REQ_LINE.match(line)
        if not m:
            return unparsed(path, "cannot read requirement %r" % line[:60])
        out.append(fact("requires", pypi(m.group(1)), {"spec": m.group(3).strip()}))
    return out
