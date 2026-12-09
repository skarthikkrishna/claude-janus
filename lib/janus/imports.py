"""Import edges inside one repository (spec 23.2): which files a source file imports.

`edges(path, text, files, go_modules)` returns `(targets, unparsed)`: the repository
files the import lines of `path` name, and the reasons for anything it could not read.
`files` is a `Files` index of every path in the commit; a target that names no file
there is an outside dependency and is dropped. A form the reader does not know (a computed `require`, a
wildcard, an ambiguous module) is a reason in `unparsed`, never a guessed edge, as the
manifest readers do (13.2). Python is read with `ast`; the others by patterns over the
import lines, which is exact for static imports. Pure: no I/O.
"""
import ast
import posixpath
import re

JS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
JVM = (".java", ".kt", ".kts")
LANGUAGES = (".py",) + JS + JVM + (".go",)


class Files:
    """Every path of one commit, indexed once: by name (to find a module under any source
    root) and by directory."""

    def __init__(self, paths):
        self.all = frozenset(paths)
        self.by_name, self.by_dir = {}, {}
        for p in self.all:
            self.by_name.setdefault(posixpath.basename(p), []).append(p)
            self.by_dir.setdefault(posixpath.dirname(p), []).append(p)

    def __contains__(self, path):
        return path in self.all

    def ending(self, tail):
        """Files that are `tail` or end with `/tail`: a module path under any root."""
        return sorted(f for f in self.by_name.get(posixpath.basename(tail), ())
                      if f == tail or f.endswith("/" + tail))

    def has_dir(self, tail):
        return any(d == tail or d.endswith("/" + tail) for d in self.by_dir)


def _nearest(path, candidates):
    """Of several files with the same module path, the one sharing the longest directory
    prefix with the importer; None when two tie (ambiguous)."""
    if len(candidates) <= 1:
        return candidates[0] if candidates else None
    here = path.split("/")[:-1]

    def shared(c):
        n = 0
        for a, b in zip(here, c.split("/"), strict=False):
            if a != b:
                break
            n += 1
        return n
    ranked = sorted(candidates, key=shared, reverse=True)
    return ranked[0] if shared(ranked[0]) > shared(ranked[1]) else None


# --- Python --------------------------------------------------------------------------

def _py_module(path, files, dotted, unparsed):
    """The file of module `dotted` (a/b.py or a/b/__init__.py), or None when outside."""
    rel = dotted.replace(".", "/")
    found = files.ending(rel + ".py") + files.ending(rel + "/__init__.py")
    if len(found) > 1 and _nearest(path, found) is None:
        unparsed.append(f"ambiguous module {dotted}")
        return None
    return _nearest(path, found)


def _python(path, text, files):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return [], ["does not parse"]
    out, unparsed = set(), []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out.add(_py_module(path, files, a.name, unparsed))
        elif isinstance(n, ast.ImportFrom):
            if n.level:  # relative: resolved against the importer's own directory
                base = path.split("/")[:-1]
                base = base[:len(base) - (n.level - 1)] if n.level > 1 else base
                stem = base + (n.module.split(".") if n.module else [])
                for a in n.names:
                    tries = ["/".join(stem + [a.name]) + ".py", "/".join(stem + [a.name, "__init__.py"])]
                    if stem:
                        tries += ["/".join(stem) + ".py", "/".join(stem + ["__init__.py"])]
                    out.add(next((c for c in tries if c in files), None))
            else:
                for a in n.names:
                    out.add(_py_module(path, files, f"{n.module}.{a.name}", [])
                            or _py_module(path, files, n.module, unparsed))
        elif isinstance(n, ast.Call):
            name = ast.unparse(n.func)
            if name in ("__import__", "importlib.import_module", "import_module"):
                arg = n.args[0] if n.args else None
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    out.add(_py_module(path, files, arg.value, unparsed))
                else:
                    unparsed.append("computed import")
    return sorted(out - {None, path}), unparsed


# --- JavaScript and TypeScript ----------------------------------------------------------

_JS_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\"'`\\])//[^\n]*", re.S)
_JS_STATIC = re.compile(r"""(?:\bimport\b|\bexport\b)[^'"`;()]*?\bfrom\s*['"]([^'"\n]+)['"]"""
                        r"""|\bimport\s*['"]([^'"\n]+)['"]""")
_JS_CALL = re.compile(r"""\b(require|import)\s*\(\s*(?:['"]([^'"\n]+)['"]\s*\))?""")
_JS_TRY = ("", ".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mjs", ".cjs")


def _js(path, text, files):
    text = _JS_COMMENT.sub("", text)
    specs, unparsed = set(), []
    for m in _JS_STATIC.finditer(text):
        specs.add(m.group(1) or m.group(2))
    for m in _JS_CALL.finditer(text):
        if m.group(2):
            specs.add(m.group(2))
        elif m.group(1) == "require" or text[m.end():m.end() + 1] not in ("", ")"):
            unparsed.append(f"computed {m.group(1)}()")
    out = set()
    for s in sorted(specs):
        if s.startswith(("@/", "~/", "#")):
            unparsed.append(f"path alias {s}")
        if not s.startswith("."):
            continue  # a package, or an alias named above
        base = posixpath.normpath(posixpath.join(posixpath.dirname(path), s))
        stems = [base] + ([base[:-len(e)] for e in (".js", ".jsx", ".mjs") if base.endswith(e)])
        out.add(next((c for stem in stems for c in
                      [stem + e for e in _JS_TRY] + [f"{stem}/index{e}" for e in _JS_TRY[1:]]
                      if c in files), None))
    return sorted(out - {None, path}), unparsed


# --- Java and Kotlin ----------------------------------------------------------------------

_JVM_IMPORT = re.compile(r"^\s*import\s+(static\s+)?([A-Za-z_][\w.]*?)(\.\*)?\s*(?:as\s+\w+\s*)?;?\s*$",
                         re.M)


def _jvm(path, text, files):
    out, unparsed = set(), []
    for m in _JVM_IMPORT.finditer(text):
        static, name, star = m.group(1), m.group(2), m.group(3)
        parts = name.split(".")
        if star and not static:
            if files.has_dir("/".join(parts)):
                unparsed.append(f"wildcard import {name}.*")
            continue
        # a.b.C, a.b.C.Inner, a.b.C.member: the longest prefix that is a file wins
        hit = None
        for k in range(len(parts), 0, -1):
            found = [f for ext in (".java", ".kt") for f in files.ending("/".join(parts[:k]) + ext)]
            if found:
                hit = _nearest(path, found)
                if hit is None:
                    unparsed.append(f"ambiguous class {'.'.join(parts[:k])}")
                break
        if hit is None and path.endswith((".kt", ".kts")) and len(parts) > 1:
            if files.has_dir("/".join(parts[:-1])):
                unparsed.append(f"import {name} names a declaration, not a file")
        out.add(hit)
    return sorted(out - {None, path}), unparsed


# --- Go ----------------------------------------------------------------------------------

_GO_BLOCK = re.compile(r"^import\s*\((.*?)^\)", re.S | re.M)
_GO_SINGLE = re.compile(r'^import\s+(?:[\w.]+\s+)?"([^"\n]+)"', re.M)
_GO_LINE = re.compile(r'^\s*(?:[\w.]+\s+)?"([^"\n]+)"', re.M)


def _go(path, text, files, go_modules):
    specs = set(_GO_SINGLE.findall(text))
    for block in _GO_BLOCK.findall(text):
        specs |= set(_GO_LINE.findall(block))
    # the nearest go.mod above the importer says what "this module" is called
    here = posixpath.dirname(path)
    root = max((d for d in go_modules if d in ("", ".") or here == d or here.startswith(d + "/")),
               key=len, default=None)
    if root is None:
        return [], (["no go.mod above this file"] if specs else [])
    module, prefix = go_modules[root], ("" if root in ("", ".") else root + "/")
    out = set()
    for s in specs:
        if s == module or s.startswith(module + "/"):
            d = (prefix + s[len(module):].lstrip("/")).rstrip("/")
            out |= {f for f in files.by_dir.get(d, ()) if f.endswith(".go")
                    and not f.endswith("_test.go")}
    return sorted(out - {path}), []


def edges(path, text, files, go_modules=None):
    """(repository files `path` imports, reasons for what could not be read)."""
    if path.endswith(".py"):
        return _python(path, text, files)
    if path.endswith(JS):
        return _js(path, text, files)
    if path.endswith(JVM):
        return _jvm(path, text, files)
    if path.endswith(".go"):
        return _go(path, text, files, go_modules or {})
    return [], ["no import reader for this language"]


def needle(path):
    """The word a file that imports `path` must contain: what `git grep -w` looks for to
    find importers (the reverse direction). A Go file is found by its package directory."""
    stem = posixpath.basename(path).split(".")[0]
    if path.endswith(".go") or stem in ("index", "__init__", "mod"):
        return posixpath.basename(posixpath.dirname(path)) or stem
    return stem
