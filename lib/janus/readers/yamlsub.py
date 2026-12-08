"""Reader: a YAML subset for OpenAPI and compose files (P4-09, spec 13.2).

The standard library has no YAML parser. This one reads block mappings and sequences,
plain and quoted scalars, comments, flat flow sequences of scalars (`[a, b]`) and block
scalars (`|`, `>`). Anchors, aliases, tags, flow mappings, nested flow style and more
than one document are outside the subset: one `unparsed` fact.

A YAML file is read only when a top-level key says what it is (`openapi:`/`swagger:`,
or `services:`), so an unrelated YAML file (CI, linters) is never an `unparsed`
manifest.
"""
import re

from janus.readers import Unparsed, fact, register, unparsed

SNIFF = re.compile(r"(?m)^(openapi|swagger|services)\s*:")


def _scalar(s):
    s = s.strip()
    if not s:
        return None
    if s[0] in "&*!":
        raise Unparsed("anchors, aliases and tags are outside the subset")
    if s[0] == "{":
        raise Unparsed("flow mappings are outside the subset")
    if s[0] == "[":
        if not s.endswith("]") or "[" in s[1:-1] or "{" in s[1:-1]:
            raise Unparsed("nested flow style is outside the subset")
        return [_scalar(x) for x in s[1:-1].split(",") if x.strip()]
    if s[0] in "'\"":
        q = s[0]
        if not s.endswith(q) or len(s) < 2:
            raise Unparsed("an unterminated quoted scalar")
        return s[1:-1].replace("''", "'") if q == "'" else s[1:-1]
    return s


def _strip_comment(line):
    out, q = [], None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in "'\"" and (i == 0 or line[i - 1] in " :-[,"):
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1] == " "):
            break
        out.append(ch)
    return "".join(out).rstrip()


def parse(text):
    lines = []
    raw = text.splitlines()
    i = 0
    while i < len(raw):
        line = raw[i]
        if line.strip() == "---":
            if lines:
                raise Unparsed("more than one document")
            i += 1
            continue
        if line.strip() == "..." or line.startswith("%"):
            raise Unparsed("directives and document ends are outside the subset")
        if "\t" in line[:len(line) - len(line.lstrip())]:
            raise Unparsed("tab indentation")
        s = _strip_comment(line)
        if s.strip():
            lines.append((len(s) - len(s.lstrip()), s.strip(), i))
        i += 1
    pos, value = _block(lines, 0, 0, raw)
    if pos != len(lines):
        raise Unparsed("unexpected indentation at line %d" % (lines[pos][2] + 1))
    return value


def _block(lines, pos, indent, raw):
    if pos >= len(lines):
        return pos, None
    if lines[pos][1].startswith("- ") or lines[pos][1] == "-":
        return _seq(lines, pos, lines[pos][0], raw)
    return _map(lines, pos, lines[pos][0], raw)


KEY = re.compile(r"""^('(?:[^']|'')*'|"[^"]*"|[^'"\s][^:]*?)\s*:(?:\s+(.*)|$)""")


def _value(lines, pos, ind, rest, raw):
    if rest is None or rest == "":
        if pos < len(lines) and lines[pos][0] > ind:
            return _block(lines, pos, lines[pos][0], raw)
        if pos < len(lines) and lines[pos][0] == ind and lines[pos][1].startswith("- "):
            return _seq(lines, pos, ind, raw)  # a sequence at the key's own indent
        return pos, None
    if rest in ("|", ">", "|-", ">-", "|+", ">+"):
        body = []
        while pos < len(lines) and lines[pos][0] > ind:
            body.append(lines[pos][1])
            pos += 1
        return pos, ("\n" if rest[0] == "|" else " ").join(body)
    return pos, _scalar(rest)


def _map(lines, pos, ind, raw):
    out = {}
    while pos < len(lines) and lines[pos][0] == ind:
        text = lines[pos][1]
        if text.startswith("- "):
            break
        m = KEY.match(text)
        if not m:
            raise Unparsed("line %d is not `key: value`" % (lines[pos][2] + 1))
        key = _scalar(m.group(1))
        if key in out:
            raise Unparsed("duplicate key %r" % key)
        pos, out[key] = _value(lines, pos + 1, ind, m.group(2), raw)
    return pos, out


def _seq(lines, pos, ind, raw):
    out = []
    while pos < len(lines) and lines[pos][0] == ind and (lines[pos][1].startswith("- ")
                                                         or lines[pos][1] == "-"):
        item = lines[pos][1][1:].strip()
        if not item:
            pos, v = _block(lines, pos + 1, ind + 1, raw)
            out.append(v)
            continue
        m = KEY.match(item)
        if m and not item.startswith(("'", '"')) or (m and item[0] in "'\"" and ":" in item):
            # `- key: value` opens a mapping whose further keys sit two columns in
            sub_ind = ind + 2
            first_key = _scalar(m.group(1))
            pos, first_val = _value(lines, pos + 1, sub_ind, m.group(2), raw)
            rest = {}
            if pos < len(lines) and lines[pos][0] == sub_ind and not lines[pos][1].startswith("- "):
                pos, rest = _map(lines, pos, sub_ind, raw)
            d = {first_key: first_val}
            d.update(rest)
            out.append(d)
            continue
        out.append(_scalar(item))
        pos += 1
    return pos, out


def _image(ref):
    """`ghcr.io/acme/x:1.4` -> `ghcr.io/acme/x` (a digest or tag dropped)."""
    ref = ref.split("@", 1)[0]
    last = ref.rsplit("/", 1)[-1]
    if ":" in last:
        ref = ref[: len(ref) - len(last)] + last.split(":", 1)[0]
    return ref


def openapi_key(url):
    """`https://github.com/o/r/blob/<ref>/p.yaml#/x` -> `openapi:github.com/o/r/p.yaml`;
    None for anything that is not a GitHub-style URL."""
    m = re.match(r"^https?://(?:www\.)?(github\.com|raw\.githubusercontent\.com)/([^/#]+)/([^/#]+)/"
                 r"(?:(?:blob|raw)/)?([^/#]+)/([^#]+)", url)
    if not m:
        return None
    host = "github.com"
    return "openapi:%s/%s/%s/%s" % (host, m.group(2), m.group(3), m.group(5))


def _refs(node, out):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "$ref" and isinstance(v, str):
                out.append(v)
            else:
                _refs(v, out)
    elif isinstance(node, list):
        for v in node:
            _refs(v, out)


@register("yaml", 1, ["*.yaml", "*.yml"])
def read_yaml(path, text, ctx):
    m = SNIFF.search(text)
    if not m:
        return []
    try:
        doc = parse(text)
    except Unparsed as e:
        return unparsed(path, str(e))
    if not isinstance(doc, dict):
        return unparsed(path, "the document is not a mapping")
    out = []
    if "openapi" in doc or "swagger" in doc:
        info = doc.get("info") or {}
        remote = ctx.get("remote")
        if remote:
            out.append(fact("provides", "openapi:%s/%s" % (remote, path),
                            {"title": info.get("title"), "version": info.get("version")}))
        for p in sorted((doc.get("paths") or {}).keys()):
            out.append(fact("contract", "openapi-path:" + str(p)))
        for s in doc.get("servers") or []:
            if isinstance(s, dict) and s.get("url"):
                out.append(fact("contract", "openapi-server:" + str(s["url"])))
        refs = []
        _refs(doc, refs)
        for r in sorted(set(refs)):
            if r.startswith("#"):
                continue
            key = openapi_key(r)
            if key:
                out.append(fact("requires", key, {"ref": r}))
            else:
                out.append(fact("module", "openapi-ref:" + r))
    elif "services" in doc:
        services = doc.get("services") or {}
        if not isinstance(services, dict):
            return unparsed(path, "services is not a mapping")
        for name, svc in sorted(services.items()):
            svc = svc or {}
            img = svc.get("image")
            if isinstance(img, str):
                kind = "provides" if svc.get("build") else "requires"
                out.append(fact(kind, "image:" + _image(img), {"service": name, "ref": img}))
            for d in (svc.get("depends_on") or []) if isinstance(svc.get("depends_on"), list) \
                    else sorted((svc.get("depends_on") or {}).keys()):
                out.append(fact("module", "compose-depends:%s->%s" % (name, d)))
            env = svc.get("environment") or {}
            keys = sorted(env.keys()) if isinstance(env, dict) else \
                sorted(str(e).split("=", 1)[0] for e in env)
            for k in keys:
                out.append(fact("contract", "env:" + k, {"service": name}))
    return out
