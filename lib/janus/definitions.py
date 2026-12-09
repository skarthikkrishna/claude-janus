"""Definitions (spec 23.2): the top-level functions, classes and constants of a file.

`extract(path, text)` returns `(definitions, reliability)`. Each definition is
`{name, kind, line, end, signature}`; a class's methods follow it as `Class.method`
with kind `method`, so a map row can cite one. Python is read with the standard `ast`
module, which is exact. A file that does not parse, or a language nothing here reads,
yields `([], "unparsed")`: no definitions is never a guess. Pure: no I/O.
"""
import ast

EXACT, UNPARSED = "exact", "unparsed"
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


def extract(path, text):
    """(definitions, reliability) for one file's text."""
    if path.endswith((".py", ".pyi")):
        found = python(text)
        return (found, EXACT) if found is not None else ([], UNPARSED)
    return [], UNPARSED


def top_names(defs):
    """The names a conformance check compares: top-level functions and classes."""
    return {d["name"] for d in defs if d["kind"] in TOP_KINDS}


def added(before, after):
    """Top-level names `after` defines that `before` (the same file earlier, or None for
    a new file) did not, in file order."""
    had = top_names(before or ())
    return [d["name"] for d in after if d["kind"] in TOP_KINDS and d["name"] not in had]
