"""Exported surface per ecosystem, and its diff (spec 14; P6-02, P6-03).

`surface(path, text)` gives {name: signature} for what a file exports, or None when
the file carries no exported surface janus reads. `diff(old, new)` classifies
removed, changed and added names; removed and changed are breaking. Line-level
scans, pure functions of the text:

- JVM: public and protected types and methods (reliability low, 14).
- JS/TS: exported declarations and `export { ... }` lists.
- Python: `__all__` when present, else top-level public `def` and `class` of a public
  module (not under tests, not `_private`).
- OpenAPI: each path and method; each schema property, with `required` marked, so a
  new required field is a change.
- Proto: message fields (number and type), services' rpcs.
- Terraform: variables (required when without a default) and outputs; a new required
  variable is breaking.
- Declared keys: whether the key's name occurs.
"""
import posixpath
import re

JAVA_TYPE = re.compile(r"(?m)^\s*(?:@\w+\s+)*(public|protected)\s+(?:(?:static|final|abstract|sealed|"
                       r"non-sealed)\s+)*(class|interface|enum|record)\s+(\w+)")
JAVA_METHOD = re.compile(r"(?m)^\s*(?:@\w+(?:\([^)]*\))?\s+)*(public|protected)\s+((?:(?:static|final|"
                         r"abstract|synchronized|default|native)\s+)*)([\w<>\[\],.?\s]+?)\s+(\w+)\s*"
                         r"\(([^)]*)\)")
JS_DECL = re.compile(r"(?m)^\s*export\s+(?:default\s+)?(?:declare\s+)?(async\s+)?(function\*?|const|let|var|"
                     r"class|interface|type|enum)\s+(\w+)\s*(\([^)]*\)|[^;={]*)")
JS_LIST = re.compile(r"(?m)^\s*export\s*\{([^}]*)\}")
PY_ALL = re.compile(r"(?ms)^__all__\s*=\s*[\[(](.*?)[\])]")
PY_DEF = re.compile(r"(?m)^(async\s+def|def|class)\s+([A-Za-z]\w*)\s*(\([^)]*\))?")


def _norm(sig):
    return re.sub(r"\s+", " ", sig or "").strip()


def java(text):
    out = {}
    for m in JAVA_TYPE.finditer(text):
        out["type " + m.group(3)] = m.group(2)
    for m in JAVA_METHOD.finditer(text):
        name = m.group(4)
        if m.group(3).strip() in ("new", "return", "else"):
            continue
        params = ",".join(p.strip().rsplit(" ", 1)[0] for p in m.group(5).split(",") if p.strip())
        out["method %s(%s)" % (name, params)] = _norm("%s %s" % (m.group(3), m.group(1)))
    return out


def javascript(text):
    out = {}
    for m in JS_DECL.finditer(text):
        kind, name, rest = m.group(2), m.group(3), m.group(4)
        out[name] = _norm("%s %s" % (kind, rest if kind.startswith("function") else ""))
    for m in JS_LIST.finditer(text):
        for part in m.group(1).split(","):
            part = part.strip()
            if part:
                out[part.split(" as ")[-1].strip()] = "re-export"
    return out


def python(path, text):
    if "/tests/" in "/" + path or posixpath.basename(path).startswith(("test_", "_")) and \
            posixpath.basename(path) != "__init__.py":
        return None
    m = PY_ALL.search(text)
    allowed = set(re.findall(r"['\"](\w+)['\"]", m.group(1))) if m else None
    out = {}
    for d in PY_DEF.finditer(text):
        name = d.group(2)
        if name.startswith("_") or (allowed is not None and name not in allowed):
            continue
        out[name] = _norm(("class" if d.group(1) == "class" else "def") + (d.group(3) or ""))
    for name in allowed or ():
        out.setdefault(name, "exported")
    return out


def openapi(text):
    from janus.readers.yamlsub import parse
    from janus.readers import Unparsed
    try:
        doc = parse(text)
    except Unparsed:
        return None
    if not isinstance(doc, dict) or "openapi" not in doc:
        return None
    out = {}
    for p, ops in (doc.get("paths") or {}).items():
        for method in (ops or {}):
            if method.lower() in ("get", "put", "post", "delete", "patch", "head", "options"):
                out["%s %s" % (method.upper(), p)] = "operation"
    for name, sch in ((doc.get("components") or {}).get("schemas") or {}).items():
        req = set((sch or {}).get("required") or [])
        for prop, spec in ((sch or {}).get("properties") or {}).items():
            out["schema %s.%s" % (name, prop)] = _norm("%s%s" % ((spec or {}).get("type", "any"),
                                                                 " required" if prop in req else ""))
    return out


def proto(text):
    out = {}
    for m in re.finditer(r"(?ms)^\s*message\s+(\w+)\s*\{(.*?)^\s*\}", text):
        for f in re.finditer(r"(?m)^\s*(repeated\s+|optional\s+)?([\w.]+)\s+(\w+)\s*=\s*(\d+)", m.group(2)):
            out["field %s.%s" % (m.group(1), f.group(3))] = _norm("%s%s = %s" % (
                f.group(1) or "", f.group(2), f.group(4)))
    for m in re.finditer(r"(?m)^\s*rpc\s+(\w+)\s*\(\s*(stream\s+)?([\w.]+)\s*\)\s*returns\s*\(\s*(stream\s+)?"
                         r"([\w.]+)\s*\)", text):
        out["rpc " + m.group(1)] = _norm("%s%s -> %s%s" % (m.group(2) or "", m.group(3), m.group(4) or "",
                                                           m.group(5)))
    return out


def terraform(text):
    out = {}
    for m in re.finditer(r'(?m)^\s*(variable|output)\s+"([^"]+)"\s*\{', text):
        depth, j = 1, m.end()
        while j < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            j += 1
        body = text[m.end():j - 1]
        if m.group(1) == "variable":
            typ = re.search(r"(?m)^\s*type\s*=\s*(.+)$", body)
            req = not re.search(r"(?m)^\s*default\s*=", body)
            out["variable " + m.group(2)] = _norm("%s%s" % (typ.group(1) if typ else "any",
                                                            " required" if req else ""))
        else:
            out["output " + m.group(2)] = "output"
    return out


def surface(path, text):
    """{name: signature} or None when this file exports nothing janus reads."""
    base = posixpath.basename(path)
    if path.endswith(".java"):
        return java(text)
    if path.endswith((".ts", ".tsx", ".js", ".mjs", ".cjs")) and not path.endswith(".d.ts") \
            and "/test" not in "/" + path and ".test." not in base and ".spec." not in base:
        return javascript(text)
    if path.endswith(".py"):
        return python(path, text)
    if path.endswith((".yaml", ".yml")) and re.search(r"(?m)^openapi\s*:", text):
        return openapi(text)
    if path.endswith(".proto"):
        return proto(text)
    if path.endswith(".tf"):
        return terraform(text)
    return None


def declared(text, keys):
    return {"key " + k: "present" for k in keys or () if k in text}


def diff(old, new):
    """{removed, changed, added}: sorted names. A name whose signature changed is
    `changed`; for a required-marked signature, becoming required is a change and a new
    name that is required is breaking too (`added_required`)."""
    old, new = old or {}, new or {}
    removed = sorted(set(old) - set(new))
    changed = sorted(n for n in set(old) & set(new) if old[n] != new[n])
    added = sorted(set(new) - set(old))
    added_required = sorted(n for n in added if new[n].endswith(" required"))
    return {"removed": removed, "changed": changed, "added": added, "added_required": added_required}


def breaking(d):
    return sorted(set(d["removed"]) | set(d["changed"]) | set(d.get("added_required") or ()))
