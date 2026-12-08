"""Reader: TOML over tomllib (P4-06): pyproject (PEP 621 and Poetry) and Gradle version
catalogs. A file tomllib rejects is one `unparsed` fact."""
import re
import tomllib

from janus.readers import fact, register, unparsed
from janus.readers.pkg import pypi


def _pep508_name(spec):
    m = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)", spec)
    return m.group(1) if m else None


@register("toml", 1, ["pyproject.toml", "*.versions.toml"])
def read_toml(path, text, ctx):
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        return unparsed(path, "tomllib rejects it: %s" % e)
    if path.endswith(".versions.toml"):
        return _catalog(path, doc)
    out = []
    proj = doc.get("project") or {}
    poetry = ((doc.get("tool") or {}).get("poetry")) or {}
    name = proj.get("name") or poetry.get("name")
    if isinstance(name, str):
        out.append(fact("provides", pypi(name), proj.get("version") or poetry.get("version")))
    for spec in proj.get("dependencies") or []:
        n = _pep508_name(spec) if isinstance(spec, str) else None
        if n:
            out.append(fact("requires", pypi(n), {"spec": spec}))
    for group, specs in sorted((proj.get("optional-dependencies") or {}).items()):
        for spec in specs or []:
            n = _pep508_name(spec) if isinstance(spec, str) else None
            if n:
                out.append(fact("requires", pypi(n), {"spec": spec, "extra": group}))
    sections = [poetry.get("dependencies") or {}, poetry.get("dev-dependencies") or {}]
    for g in ((poetry.get("group") or {}).values()):
        sections.append((g or {}).get("dependencies") or {})
    for deps in sections:
        for n, spec in sorted(deps.items()):
            if n.lower() == "python":
                continue
            out.append(fact("requires", pypi(n), {"spec": spec}))
    return out


def _catalog(path, doc):
    """Gradle version catalog: libraries become module facts keyed by alias, which the
    Gradle reader turns into requires where a build file references `libs.<alias>`."""
    out = []
    for alias, lib in sorted((doc.get("libraries") or {}).items()):
        if isinstance(lib, str):
            parts = lib.split(":")
            if len(parts) < 2:
                return unparsed(path, "library %s is not group:name[:version]" % alias)
            g, a = parts[0], parts[1]
        elif isinstance(lib, dict) and isinstance(lib.get("module"), str) and ":" in lib["module"]:
            g, a = lib["module"].split(":", 1)
        elif isinstance(lib, dict) and lib.get("group") and lib.get("name"):
            g, a = lib["group"], lib["name"]
        else:
            return unparsed(path, "library %s has no module or group and name" % alias)
        out.append(fact("module", "gradle-catalog:" + alias, "maven:%s:%s" % (g, a), "medium"))
    return out
