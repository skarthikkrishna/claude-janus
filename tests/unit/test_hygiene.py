"""Structure checks on janus's own code, with no tool beyond the standard library.

Two kinds. Rules hold outright: no undefined names, no unused imports, no name that
shadows an import, no top-level name nothing refers to. Ratchets hold a count at the
level the code has reached: each may go down, and going up fails the suite. Lower a
ratchet's number in the same commit that earns it.
"""
import ast
import builtins
import keyword
import os
import re
import symtable
import tokenize
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIB = os.path.join(ROOT, "lib", "janus")

# --- ratchets: today's numbers; they may only go down --------------------------------
MAX_FUNCTION_LEVEL_IMPORTS = 15
MAX_PRIVATE_REACHES = 0
MAX_CLONES = 18
CLONE_TOKENS = 50             # shorter runs are too often coincidence (a dict literal, a call)
# Per-module line caps. A module not named gets the default. The two named ones are
# the largest by far; their caps are their sizes on the day this test was written.
MAX_LINES = {"machine.py": 1630, "ship.py": 900}
DEFAULT_MAX_LINES = 700

# (module, name) pairs that are called from outside lib/, hooks/, bin/ and workflows/
ENTRY_POINTS = {
    ("lib/janus/profiles.py", "record_calibration"),  # tests/calibration/harness.py
}
# modules that are started, not imported
STARTED = {"__main__.py", "__init__.py", "cli.py", "fetch.py"}


def modules():
    out = []
    for d, _, fs in os.walk(LIB):
        for f in sorted(fs):
            if f.endswith(".py"):
                out.append(os.path.join(d, f))
    return sorted(out)


def rel(p):
    return os.path.relpath(p, ROOT)


def parse(p):
    with open(p, encoding="utf-8") as f:
        src = f.read()
    return src, ast.parse(src)


def top_imports(tree):
    names = {}
    for n in tree.body:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                names[(a.asname or a.name).split(".")[0]] = n.lineno
    return names


class Rules(unittest.TestCase):
    def test_no_undefined_names(self):
        bad = []
        for p in modules():
            src, _ = parse(p)
            top = symtable.symtable(src, p, "exec")
            defined = {s.get_name() for s in top.get_symbols()
                       if s.is_assigned() or s.is_imported() or s.is_namespace()}

            def walk(tab):
                for s in tab.get_symbols():
                    n = s.get_name()
                    bound = s.is_assigned() or s.is_parameter() or s.is_imported() or s.is_namespace()
                    if s.is_referenced() and not bound and not s.is_free() and \
                            (s.is_global() or tab.get_type() == "module") and \
                            n not in defined and not hasattr(builtins, n) and n != "__file__":
                        bad.append("%s: %s (in %s)" % (rel(p), n, tab.get_name()))
                for ch in tab.get_children():
                    walk(ch)
            walk(top)
        self.assertEqual(bad, [])

    def test_no_unused_imports(self):
        bad = []
        for p in modules():
            src, tree = parse(p)
            lines = src.splitlines()
            scopes = [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
            owner = {}

            def assign(node, scope):
                for ch in ast.iter_child_nodes(node):
                    inner = ch if isinstance(ch, (ast.FunctionDef, ast.Lambda, ast.ClassDef)) else scope
                    if isinstance(ch, (ast.Import, ast.ImportFrom)):
                        owner[ch] = scope
                    assign(ch, inner)
            assign(tree, tree)
            for scope in scopes:
                used = {n.id for n in ast.walk(scope) if isinstance(n, ast.Name)}
                for imp, sc in owner.items():
                    if sc is scope and "noqa" not in lines[imp.lineno - 1]:
                        for a in imp.names:
                            name = (a.asname or a.name).split(".")[0]
                            if name not in used and not (os.path.basename(p) == "__init__.py"
                                                         and scope is tree):
                                bad.append("%s:%d: %s" % (rel(p), imp.lineno, name))
        self.assertEqual(bad, [])

    def test_nothing_shadows_an_import(self):
        """A function, class, parameter or local with an imported module's name makes the
        module unreachable there (the Stop handler once hid the stop module this way)."""
        bad = []
        for p in modules():
            _, tree = parse(p)
            imported = top_imports(tree)
            for n in tree.body:
                if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in imported:
                    bad.append("%s:%d: def %s" % (rel(p), n.lineno, n.name))
            for f in ast.walk(tree):
                if not isinstance(f, ast.FunctionDef):
                    continue
                stored = {n.id for n in ast.walk(f) if isinstance(n, ast.Name)
                          and isinstance(n.ctx, ast.Store)}
                loaded = {n.id for n in ast.walk(f) if isinstance(n, ast.Name)
                          and isinstance(n.ctx, ast.Load)}
                for name in sorted(stored & set(imported) & loaded):
                    bad.append("%s:%d: local %s in %s" % (rel(p), f.lineno, name, f.name))
        self.assertEqual(bad, [])

    def test_no_dead_top_level_names(self):
        """Every public top-level function, class and constant is referred to somewhere
        in lib/, hooks/, bin/ or workflows/ other than where it is defined. A name only a
        test uses belongs in the test."""
        texts = {}
        for base in ("lib", "hooks", "bin", "workflows"):
            for d, _, fs in os.walk(os.path.join(ROOT, base)):
                for f in fs:
                    if f.endswith((".py", ".sh", ".json", ".js")) or base == "bin":
                        with open(os.path.join(d, f), encoding="utf-8", errors="replace") as fh:
                            texts[os.path.join(d, f)] = fh.read()
        everything = "\n".join(texts.values())
        bad = []
        for p in modules():
            _, tree = parse(p)
            for n in tree.body:
                names = []
                if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                    if any(isinstance(d, (ast.Call, ast.Name, ast.Attribute)) for d in n.decorator_list):
                        continue  # registered by its decorator
                    names = [n.name]
                elif isinstance(n, ast.Assign):
                    names = [t.id for t in n.targets if isinstance(t, ast.Name)]
                for name in names:
                    if name.startswith("__") or (rel(p), name) in ENTRY_POINTS:
                        continue
                    if len(re.findall(r"\b%s\b" % re.escape(name), everything)) < 2:
                        bad.append("%s:%d: %s" % (rel(p), n.lineno, name))
        self.assertEqual(bad, [])


    def test_no_name_is_defined_twice_in_a_module(self):
        """A second top-level `def` with a name the module already has silently replaces
        the first."""
        bad = []
        for p in modules():
            _, tree = parse(p)
            seen = {}
            for n in tree.body:
                if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                    if n.name in seen:
                        bad.append("%s:%d: %s (also line %d)" % (rel(p), n.lineno, n.name, seen[n.name]))
                    seen[n.name] = n.lineno
        self.assertEqual(bad, [])

    def test_every_module_is_imported_by_another(self):
        """A module nothing imports is not part of the plugin, whatever its tests say."""
        sources = {p: parse(p)[0].replace("\\\n", " ") for p in modules()}
        bad = []
        for p in sources:
            name = os.path.basename(p)[:-3]
            if os.path.basename(p) in STARTED:
                continue
            others = "\n".join(s for q, s in sources.items() if q != p)
            if not re.search(r"\bimport [^\n]*\b%s\b|\bfrom janus(\.\w+)*\.%s import\b" % (name, name), others):
                bad.append(rel(p))
        self.assertEqual(bad, [])


class Ratchets(unittest.TestCase):
    def test_function_level_imports(self):
        found = []
        for p in modules():
            _, tree = parse(p)
            for f in ast.walk(tree):
                if isinstance(f, ast.FunctionDef):
                    for n in ast.walk(f):
                        if isinstance(n, (ast.Import, ast.ImportFrom)):
                            found.append("%s:%d" % (rel(p), n.lineno))
        self.assertLessEqual(len(found), MAX_FUNCTION_LEVEL_IMPORTS, "\n".join(found))

    def test_no_reach_into_another_modules_private_names(self):
        found = []
        for p in modules():
            _, tree = parse(p)
            imported = set(top_imports(tree))
            for n in ast.walk(tree):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and \
                        n.value.id in imported and n.attr.startswith("_") and \
                        not n.attr.startswith("__") and n.value.id not in ("os", "sys"):
                    found.append("%s:%d: %s.%s" % (rel(p), n.lineno, n.value.id, n.attr))
        self.assertLessEqual(len(found), MAX_PRIVATE_REACHES, "\n".join(found))

    def test_module_sizes(self):
        over = []
        for p in modules():
            with open(p, encoding="utf-8") as f:
                n = sum(1 for _ in f)
            cap = MAX_LINES.get(os.path.relpath(p, LIB), DEFAULT_MAX_LINES)
            if n > cap:
                over.append("%s: %d lines, cap %d" % (rel(p), n, cap))
        self.assertEqual(over, [])

    def test_structural_clones(self):
        """Runs of CLONE_TOKENS tokens that occur twice in lib/ once every name, string
        and number is replaced by a placeholder: the same code shape written out again
        with other names. A clone is a helper waiting to be written."""
        seen, hits = {}, []
        for p in modules():
            with open(p, encoding="utf-8") as f:
                toks = shape(f.readline)
            k = 0
            while k <= len(toks) - CLONE_TOKENS:
                win = tuple(t for t, _ in toks[k:k + CLONE_TOKENS])
                here = "%s:%d" % (rel(p), toks[k][1])
                if win in seen and seen[win] != here:
                    hits.append("%s ~ %s" % (here, seen[win]))
                    k += CLONE_TOKENS
                    continue
                seen.setdefault(win, here)
                k += 1
        self.assertLessEqual(len(hits), MAX_CLONES, "\n".join(hits))


SKIPPED = (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
           tokenize.ENDMARKER)


def shape(readline):
    """[(token shape, line)]: keywords and punctuation as they are, names as N, strings
    as S, numbers as 0."""
    out = []
    for t in tokenize.generate_tokens(readline):
        if t.type in SKIPPED:
            continue
        if t.type == tokenize.NAME:
            out.append((t.string if keyword.iskeyword(t.string) else "N", t.start[0]))
        elif t.type == tokenize.STRING:
            out.append(("S", t.start[0]))
        elif t.type == tokenize.NUMBER:
            out.append(("0", t.start[0]))
        else:
            out.append((t.string, t.start[0]))
    return out


if __name__ == "__main__":
    unittest.main()
