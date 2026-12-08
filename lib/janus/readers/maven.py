"""Reader: Maven `pom.xml` (P4-07, spec 13.2).

Coordinates (groupId inherited from <parent>), parent, modules, dependencies and
dependencyManagement, and the pom's own properties. `${prop}` placeholders the file
cannot fill stay in the key and are filled at join time from the in-workspace parent
chain (graph.resolve). Environment-activated profiles and BOM imports (scope import)
are outside the subset: one `unparsed` fact.
"""
import re
import xml.etree.ElementTree as ET

from janus.readers import fact, register, unparsed

NS = re.compile(r"^\{[^}]*\}")


def _strip(tag):
    return NS.sub("", tag)


def _child(el, name):
    for c in el:
        if _strip(c.tag) == name:
            return c
    return None


def _text(el, name):
    c = _child(el, name) if el is not None else None
    return c.text.strip() if c is not None and c.text else None


def _fill(value, props):
    def sub(m):
        return props.get(m.group(1), m.group(0))
    return re.sub(r"\$\{([^}]+)\}", sub, value) if value else value


@register("maven", 1, ["pom.xml"])
def read_pom(path, text, ctx):
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        return unparsed(path, "not XML: %s" % e)
    if _strip(root.tag) != "project":
        return unparsed(path, "root element is not <project>")
    profiles = _child(root, "profiles")
    if profiles is not None:
        for prof in profiles:
            act = _child(prof, "activation")
            if act is not None and any(_strip(c.tag) in ("property", "os", "jdk", "file")
                                       for c in act):
                return unparsed(path, "an environment-activated profile")
    props = {}
    pe = _child(root, "properties")
    if pe is not None:
        for c in pe:
            if c.text:
                props[_strip(c.tag)] = c.text.strip()
    parent = _child(root, "parent")
    pg, pa, pv = (_text(parent, "groupId"), _text(parent, "artifactId"),
                  _text(parent, "version")) if parent is not None else (None, None, None)
    g = _text(root, "groupId") or pg
    a = _text(root, "artifactId")
    v = _text(root, "version") or pv
    props.update({"project.groupId": g or "", "project.artifactId": a or "",
                  "project.version": v or ""})
    if not g or not a:
        return unparsed(path, "no groupId or artifactId")
    out = []
    g, a = _fill(g, props), _fill(a, props)
    out.append(fact("provides", "maven:%s:%s" % (g, a), {"version": _fill(v, props)}, "medium"))
    out.append(fact("module", "maven-props:%s:%s" % (g, a),
                    {"props": props, "parent": "maven:%s:%s" % (pg, pa) if pg else None}, "medium"))
    if pg and pa:
        out.append(fact("requires", "maven:%s:%s" % (pg, pa),
                        {"version": pv, "parent": True,
                         "relativePath": _text(parent, "relativePath")}, "medium"))
    mods = _child(root, "modules")
    for m in mods if mods is not None else []:
        if m.text:
            out.append(fact("module", "maven-module:" + m.text.strip(), None, "medium"))
    for section, managed in (("dependencies", False), ("dependencyManagement", True)):
        sec = _child(root, section)
        if sec is not None and managed:
            sec = _child(sec, "dependencies")
        for d in sec if sec is not None else []:
            if _strip(d.tag) != "dependency":
                continue
            dg, da = _text(d, "groupId"), _text(d, "artifactId")
            if not dg or not da:
                return unparsed(path, "a dependency without groupId or artifactId")
            if managed and (_text(d, "scope") == "import"):
                return unparsed(path, "a BOM import (scope import)")
            out.append(fact("requires", "maven:%s:%s" % (_fill(dg, props), _fill(da, props)),
                            {"version": _fill(_text(d, "version"), props),
                             "scope": _text(d, "scope"), "managed": managed}, "medium"))
    return out
