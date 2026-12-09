"""Definitions (spec 23.2): the top-level functions, classes and constants of a file.

`extract(path, text)` returns `(definitions, reliability)`. Each definition is
`{name, kind, line, end, signature}`; a class's methods follow it as `Class.method`
with kind `method`, so a map row can cite one. Python is read with the standard `ast`
module, which is exact. JavaScript, TypeScript, Java, Kotlin and Go are read by patterns
over lines that start in the first column, where a formatter puts a top-level
definition: `approximate`, and said so. `from_ctags()` reads universal-ctags' output
for the same languages where the tool is installed (checks.ctags runs it). A file that
does not parse, or a language nothing here reads, yields `([], "unparsed")`: no
definitions is never a guess. Pure.
"""
import ast
import json
import re

EXACT, APPROXIMATE, UNPARSED = "exact", "approximate", "unparsed"
TOP_KINDS = ("function", "class")  # what "a new top-level definition" means (23.4)
SIGNATURE_CHARS = 160


def _signature(node):
    if isinstance(node, ast.ClassDef):
        bases = ", ".join(ast.unparse(b) for b in node.bases)
        return f"class {node.name}({bases})" if bases else f"class {node.name}"
    head = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    ret = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{head} {node.name}({ast.unparse(node.args)}){ret}"[:SIGNATURE_CHARS]


def _row(node, kind, prefix=""):
    return {"name": prefix + node.name, "kind": kind, "line": node.lineno,
            "end": node.end_lineno, "signature": _signature(node)}


def _targets(node):
    """Names a module-level assignment binds: `A = 1`, `A, B = 1, 2`, `A: int = 1`."""
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    for t in targets:
        for e in (t.elts if isinstance(t, ast.Tuple) else [t]):
            if isinstance(e, ast.Name):
                yield e.id


def python(text):
    """Definitions of Python source, or None when it does not parse."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    out = []
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(_row(n, "function"))
        elif isinstance(n, ast.ClassDef):
            out.append(_row(n, "class"))
            out += [_row(m, "method", n.name + ".") for m in n.body
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            out += [{"name": name, "kind": "constant", "line": n.lineno, "end": n.end_lineno,
                     "signature": name} for name in _targets(n)]
    return out


_ID = r"([A-Za-z_$][\w$]*)"
_JS_RULES = (
    ("function", re.compile(rf"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*{_ID}")),
    ("class", re.compile(rf"^(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+{_ID}")),
    ("class", re.compile(rf"^(?:export\s+)?(?:declare\s+)?(?:interface|type|enum|namespace)\s+{_ID}")),
    ("function", re.compile(rf"^(?:export\s+)?(?:const|let|var)\s+{_ID}\s*(?::[^=]+)?=\s*(?:async\s+)?"
                            r"(?:function\b|\([^)]*\)\s*(?::[^=]+?)?=>|[A-Za-z_$][\w$]*\s*=>)")),
)
_JAVA_RULES = (("class", re.compile(
    r"^(?:(?:public|protected|private|abstract|final|sealed|non-sealed|static|strictfp)\s+)*"
    rf"(?:class|interface|enum|record|@interface)\s+{_ID}")),)
_KOTLIN_RULES = (
    ("class", re.compile(r"^(?:(?:public|internal|private|abstract|open|sealed|data|enum|annotation|"
                         rf"value|inline|final)\s+)*(?:class|interface|object|typealias)\s+{_ID}")),
    ("function", re.compile(r"^(?:(?:public|internal|private|inline|suspend|tailrec|operator|infix|"
                            rf"override)\s+)*fun\s+(?:<[^>]+>\s+)?(?:[\w.<>?]+\.)?{_ID}\s*\(")),
)
_GO_RULES = (
    ("function", re.compile(rf"^func\s+{_ID}\s*[(\[]")),
    ("method", re.compile(r"^func\s+\(\s*\w*\s*\*?(\w+)(?:\[[^\]]*\])?\s*\)\s+(\w+)\s*\(")),
    ("class", re.compile(rf"^type\s+{_ID}\b")),
)
_JAVA_MEMBER = re.compile(
    r"^\s+(?:(?:public|protected|private|static|final|abstract|synchronized|native|default)\s+)*"
    r"(?:<[^>]+>\s+)?(?:[\w.<>\[\],?]+\s+)?(\w+)\s*\([^;=]*$")
_KOTLIN_MEMBER = re.compile(r"^\s+(?:(?:public|internal|private|protected|open|override|suspend|"
                            r"inline|operator|infix|abstract)\s+)*fun\s+(?:<[^>]+>\s+)?(\w+)\s*\(")
_NOT_A_NAME = frozenset("if for while switch catch return new synchronized else try do".split())
PATTERNS = (  # (suffixes, top-level rules, member pattern or None)
    ((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"), _JS_RULES, None),
    ((".java",), _JAVA_RULES, _JAVA_MEMBER),
    ((".kt", ".kts"), _KOTLIN_RULES, _KOTLIN_MEMBER),
    ((".go",), _GO_RULES, None),
)


def _span_end(lines, i):
    """The last line of the definition that starts at lines[i] (0-based): everything up
    to the next line that opens something in the first column."""
    j = i + 1
    while j < len(lines) and (not lines[j].strip() or lines[j][0] in " \t})]"):
        j += 1
    while j - 1 > i and not lines[j - 1].strip():
        j -= 1
    return j - 1


def _members(lines, first, last, owner, pattern):
    body = [k for k in range(first + 1, last + 1) if lines[k].strip() and lines[k][0] in " \t"]
    if not body:
        return []
    indent = min(len(lines[k]) - len(lines[k].lstrip()) for k in body)
    out = []
    for k in body:
        m = pattern.match(lines[k]) if len(lines[k]) - len(lines[k].lstrip()) == indent else None
        if m and m.group(1) not in _NOT_A_NAME:
            out.append({"name": f"{owner}.{m.group(1)}", "kind": "method", "line": k + 1,
                        "end": k + 1, "signature": lines[k].strip().rstrip("{ ")[:SIGNATURE_CHARS]})
    return out


def by_pattern(text, rules, member=None):
    """Definitions by line patterns: top-level ones start in the first column."""
    lines, out = text.splitlines(), []
    for i, line in enumerate(lines):
        if not line or line[0] in " \t/*#})]":
            continue
        for kind, rx in rules:
            m = rx.match(line)
            if not m:
                continue
            name = ".".join(m.groups()) if kind == "method" else m.group(1)
            end = _span_end(lines, i)
            out.append({"name": name, "kind": kind, "line": i + 1, "end": end + 1,
                        "signature": line.strip().rstrip("{ ")[:SIGNATURE_CHARS]})
            if member is not None and kind == "class":
                out += _members(lines, i, end, name, member)
            break
    return out


def extract(path, text):
    """(definitions, reliability) for one file's text."""
    if path.endswith((".py", ".pyi")):
        found = python(text)
        return (found, EXACT) if found is not None else ([], UNPARSED)
    for suffixes, rules, member in PATTERNS:
        if path.endswith(suffixes):
            return by_pattern(text, rules, member), APPROXIMATE
    return [], UNPARSED


_CTAGS_KINDS = {"function": "function", "func": "function", "method": "method", "class": "class",
                "interface": "class", "struct": "class", "enum": "class", "typedef": "class",
                "type": "class", "alias": "class", "namespace": "class", "module": "class"}
_CTAGS_SCOPES = ("class", "interface", "struct", "enum", "object")


def from_ctags(output):
    """{path: definitions} from universal-ctags' JSON lines (`--output-format=json
    --fields=+ne`). A tag inside a type is `Type.name`, kind method; anything nested
    deeper is left out, as it is for Python."""
    out = {}
    for line in output.splitlines():
        try:
            t = json.loads(line)
        except ValueError:
            continue
        kind = _CTAGS_KINDS.get(t.get("kind")) if isinstance(t, dict) and t.get("_type") == "tag" else None
        if not kind or not t.get("name") or not t.get("path"):
            continue
        scope = t.get("scope")
        if scope and (t.get("scopeKind") not in _CTAGS_SCOPES or "." in scope or "::" in scope):
            continue
        sig = str(t.get("pattern") or t["name"]).strip("/^$").strip().rstrip("{ ")
        out.setdefault(t["path"].removeprefix("./"), []).append(
            {"name": f"{scope}.{t['name']}" if scope else t["name"],
             "kind": "method" if scope else ("function" if kind == "method" else kind),
             "line": t.get("line", 1), "end": t.get("end", t.get("line", 1)),
             "signature": sig[:SIGNATURE_CHARS]})
    return out


def top_names(defs):
    """The names a conformance check compares: top-level functions and classes."""
    return {d["name"] for d in defs if d["kind"] in TOP_KINDS}


def added(before, after):
    """Top-level names `after` defines that `before` (the same file earlier, or None for
    a new file) did not, in file order."""
    had = top_names(before or ())
    return [d["name"] for d in after if d["kind"] in TOP_KINDS and d["name"] not in had]
