"""Readers: an HCL subset for Terraform (module sources, required_providers), proto
files, and declared keys (P4-10, spec 13.2).

HCL: only `module` and `terraform` blocks are read; other blocks are skipped without
being parsed. Inside a `module` block only `source = "..."` and `version = "..."` are
facts; `for_each`, `count`, an expression or a heredoc *inside* those blocks is
outside the subset: one `unparsed` fact.

Proto: `package`, `import`, `service`, `rpc`, `message`. Provides
`proto:<path below the last proto/ directory>`; an import is a requirement, kept as
`proto-import:` and turned into a `requires` at join time only when no file of the
same repo provides it.

Declared keys are not a file reader: graph.declared_keys greps a commit for each
operator-declared name.
"""
import posixpath
import re

from janus.readers import fact, register, unparsed

BLOCK = re.compile(r'(?m)^\s*(module|terraform)\s*(?:"([^"]*)")?\s*\{')
ASSIGN = re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.*?)\s*$')
STRING = re.compile(r'^"([^"$]*)"$')


def _body(text, start):
    depth, j = 1, start
    while j < len(text) and depth:
        depth += {"{": 1, "}": -1}.get(text[j], 0)
        j += 1
    if depth:
        raise ValueError("unbalanced braces")
    return text[start:j - 1], j


def normalise_git_source(src):
    """`git::https://github.com/o/r.git//modules/x?ref=v1` -> `github.com/o/r//modules/x`."""
    s = src[5:] if src.startswith("git::") else src
    s = s.split("?", 1)[0]
    m = re.match(r"^(?:https?://|ssh://git@|git@)([^/:]+)[/:](.+?)(?:\.git)?(//.*)?$", s)
    if not m:
        return None
    return "%s/%s%s" % (m.group(1).lower(), m.group(2), m.group(3) or "")


@register("hcl", 1, ["*.tf"])
def read_hcl(path, text, ctx):
    src = re.sub(r"(?m)^\s*(#|//).*$", "", re.sub(r"/\*.*?\*/", "", text, flags=re.S))
    out = []
    remote = ctx.get("remote")
    d = posixpath.dirname(path)
    if remote and re.match(r"^(.*/)?modules/[^/]+$", d):
        out.append(fact("provides", "tf:%s//%s" % (remote, d[d.find("modules/"):] if d.startswith("modules/")
                                                   else d), None))
    for m in BLOCK.finditer(src):
        try:
            body, _ = _body(src, m.end())
        except ValueError as e:
            return unparsed(path, str(e))
        if m.group(1) == "module":
            name = m.group(2) or "?"
            attrs = {}
            for line in body.splitlines():
                if not line.strip():
                    continue
                if "<<" in line:
                    return unparsed(path, "a heredoc in module %s" % name)
                a = ASSIGN.match(line)
                if not a:
                    return unparsed(path, "module %s has a nested block or expression" % name)
                key, val = a.group(1), a.group(2)
                if key in ("for_each", "count", "depends_on", "providers"):
                    return unparsed(path, "module %s uses %s" % (name, key))
                sv = STRING.match(val)
                if key in ("source", "version"):
                    if not sv:
                        return unparsed(path, "module %s %s is an expression" % (name, key))
                    attrs[key] = sv.group(1)
            srcv = attrs.get("source")
            if srcv is None:
                return unparsed(path, "module %s has no source" % name)
            if srcv.startswith(("./", "../")):
                out.append(fact("module", "tf-local:" + srcv))
                continue
            key = normalise_git_source(srcv) if (srcv.startswith("git::") or "://" in srcv) else None
            if key:
                out.append(fact("requires", "tf:" + key, {"source": srcv}))
            else:  # a registry source: namespace/name/provider
                out.append(fact("requires", "tf-registry:" + srcv, {"version": attrs.get("version")}))
        else:  # terraform { required_providers { x = { source = "..." } } }
            for pm in re.finditer(r'source\s*=\s*"([^"]+)"', body):
                out.append(fact("requires", "tf-provider:" + pm.group(1)))
    return out


def proto_key(path):
    i = path.rfind("proto/")
    return "proto:" + (path[i + len("proto/"):] if i >= 0 and (i == 0 or path[i - 1] == "/") else path)


@register("proto", 1, ["*.proto"])
def read_proto(path, text, ctx):
    src = re.sub(r"(?m)//.*$", "", re.sub(r"/\*.*?\*/", "", text, flags=re.S))
    out = [fact("provides", proto_key(path))]
    pkg = re.search(r"(?m)^\s*package\s+([A-Za-z0-9_.]+)\s*;", src)
    if pkg:
        out.append(fact("module", "proto-package:" + pkg.group(1)))
    for m in re.finditer(r'(?m)^\s*import\s+(?:public\s+|weak\s+)?"([^"]+)"\s*;', src):
        out.append(fact("module", "proto-import:" + m.group(1)))
    for kind in ("service", "message"):
        for m in re.finditer(r"(?m)^\s*%s\s+([A-Za-z_][A-Za-z0-9_]*)" % kind, src):
            out.append(fact("contract", "proto-%s:%s" % (kind, m.group(1))))
    for m in re.finditer(r"(?m)^\s*rpc\s+([A-Za-z_][A-Za-z0-9_]*)", src):
        out.append(fact("contract", "proto-rpc:" + m.group(1)))
    return out
