"""Structure checks on janus's own code, with no tool beyond the standard library.

Two kinds. Rules hold outright: no undefined names, no unused imports, no name that
shadows an import, no top-level name or class member nothing refers to (dead code), no
code shape written twice inside function bodies (duplication), every broad except a
named fail-safe, and state paths, transcript rows and git processes each handled by
their one module. Ratchets hold a count
at the level the code has reached: each may go down, and going up fails the suite.
Lower a ratchet's number in the same commit that earns it; never raise one.
"""
import ast
import builtins
import keyword
import os
import re
import subprocess
import symtable
import tokenize
import unittest

from janus import definitions, owners

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIB = os.path.join(ROOT, "lib", "janus")

# --- ratchets: today's numbers; they may only go down --------------------------------
MAX_FUNCTION_LEVEL_IMPORTS = 11
MAX_PRIVATE_REACHES = 0
MAX_CLONES = 0
CLONE_TOKENS = 50             # shorter runs are too often coincidence (a dict literal, a call)
# Per-module line caps. A module not named gets the default. The two named ones are
# the largest by far; their caps are their sizes on the day this test was written.
MAX_LINES = {"machine.py": 1630, "ship.py": 900}
DEFAULT_MAX_LINES = 700
# Function length caps. A function not named gets the default; the named ones are the
# longest on 2026-12-09, capped at that length: split them, then lower or drop the entry.
DEFAULT_MAX_FUNCTION_LINES = 60
MAX_FUNCTION_LINES = {"fold.py:apply": 305, "ship.py:_commit": 138, "stop.py:run": 127,
                      "machine.py:_on_park": 120, "orders.py:request": 112, "stop.py:role_run": 93,
                      "slices.py:validate_tasks": 83, "mainguard.py:check": 83,
                      "session.py:bind": 82, "recover.py:park_option": 67,
                      "prepare.py:_prepare": 63, "intake.py:apply_set": 63}

# (module, name) pairs that are called from outside lib/, hooks/, bin/ and workflows/
ENTRY_POINTS = {
    ("lib/janus/profiles.py", "record_calibration"),  # tests/calibration/harness.py
    # the dogfood check below (Ownership) is their first caller; Phase G wires them into
    # the plugin stage by stage, and each entry goes when lib/ calls the name
    ("lib/janus/owners.py", "validate"), ("lib/janus/owners.py", "Tree"),
    ("lib/janus/owners.py", "owner_of"),
    ("lib/janus/definitions.py", "extract"), ("lib/janus/definitions.py", "added"),
}
# modules that are started, not imported
STARTED = {"__main__.py", "__init__.py", "cli.py", "fetch.py"}
# modules only this test imports so far (the same Phase G note); empty when G2 lands
NOT_YET_WIRED = {"owners.py", "definitions.py"}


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
                        bad.append(f"{rel(p)}: {n} (in {tab.get_name()})")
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
                                bad.append(f"{rel(p)}:{imp.lineno}: {name}")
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
                    bad.append(f"{rel(p)}:{n.lineno}: def {n.name}")
            for f in ast.walk(tree):
                if not isinstance(f, ast.FunctionDef):
                    continue
                stored = {n.id for n in ast.walk(f) if isinstance(n, ast.Name)
                          and isinstance(n.ctx, ast.Store)}
                loaded = {n.id for n in ast.walk(f) if isinstance(n, ast.Name)
                          and isinstance(n.ctx, ast.Load)}
                for name in sorted(stored & set(imported) & loaded):
                    bad.append(f"{rel(p)}:{f.lineno}: local {name} in {f.name}")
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
                    names = [t.id for t in n.targets if isinstance(t, ast.Name)] + \
                        [e.id for t in n.targets if isinstance(t, ast.Tuple)
                         for e in t.elts if isinstance(e, ast.Name)]
                if isinstance(n, ast.ClassDef):  # its methods, properties and class attributes
                    names += [m.name for m in n.body if isinstance(m, ast.FunctionDef)] + \
                        [t.id for m in n.body if isinstance(m, ast.Assign)
                         for t in m.targets if isinstance(t, ast.Name)]
                for name in names:
                    if name.startswith("__") or (rel(p), name) in ENTRY_POINTS:
                        continue
                    if len(re.findall(rf"\b{re.escape(name)}\b", everything)) < 2:
                        bad.append(f"{rel(p)}:{n.lineno}: {name}")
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
                        bad.append(f"{rel(p)}:{n.lineno}: {n.name} (also line {seen[n.name]})")
                    seen[n.name] = n.lineno
        self.assertEqual(bad, [])

    def test_every_module_is_imported_by_another(self):
        """A module nothing imports is not part of the plugin, whatever its tests say."""
        sources = {p: parse(p)[0].replace("\\\n", " ") for p in modules()}
        bad = []
        for p in sources:
            name = os.path.basename(p)[:-3]
            if os.path.basename(p) in STARTED | NOT_YET_WIRED:
                continue
            others = "\n".join(s for q, s in sources.items() if q != p)
            if not re.search(rf"\bimport [^\n]*\b{name}\b|\bfrom janus(\.\w+)*\.{name} import\b", others):
                bad.append(rel(p))
        self.assertEqual(bad, [])


def outside(owner, pattern):
    """Lines of lib/ outside `owner` (a module path under lib/janus) matching `pattern`."""
    rx, hits = re.compile(pattern), []
    for p in modules():
        if os.path.relpath(p, LIB) == owner:
            continue
        with open(p, encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                if rx.search(line.split("#")[0]):
                    hits.append(f"{rel(p)}:{i}: {line.rstrip()}")
    return hits


class Owners(unittest.TestCase):
    """One module per job, where a grep can check it."""

    def test_state_paths_only_in_paths(self):
        self.assertEqual(outside("paths.py", r'\.local\(|\.path / "|\.dir / "|\bhome\.path\b.*/'), [])

    def test_transcripts_only_in_transcript(self):
        self.assertEqual(outside("transcript.py", r'"assistant"|isSidechain|stop_reason'), [])

    def test_every_broad_except_says_why_it_is_a_fail_safe(self):
        """`except Exception` hides bugs unless it is a deliberate fail-safe; each one
        says so, with its reason, on the line itself."""
        self.assertEqual([h for h in outside("", r"except (Exception|BaseException)\b|except\s*:")
                          if "noqa: BLE001 - fail-safe:" not in h], [])

    def test_git_processes_only_in_gitx(self):
        self.assertEqual(outside("gitx.py", r'\["git"|\("git"|"git",'), [])



# --- janus's own ownership map (spec 23.1, docs/v2/modules.md) ---------------------------

MAP = os.path.join(ROOT, "docs", "v2", "modules.md")
MAPPED = ("lib", "hooks", "bin", "workflows", "agents", "skills")
# the rows the map had on the day it became machine-readable; any other row says why
ORIGINAL = frozenset("""state-paths platform durable-files git transcripts order-tokens ledger
fold machine parks cards render workspace session request-verbs typed-verbs intake provision
in-place fences orders stop-pipeline reconcile checks recover ship prepare fetch graph fresh
knowledge-cards compat pushback planning judge spend conductor footprint doctor hygiene-scan
hooks cli roles data-tables""".split())


def ticks(cell):
    return re.findall(r"`([^`]+)`", cell)


def read_map():
    """(rows, base commit, owners a change in progress may add definitions to)."""
    rows, base, allowed = [], None, set()
    with open(MAP, encoding="utf-8") as f:
        for line in f:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if line.startswith("Base:"):
                base = ticks(line)[0]
            elif line.startswith("| `") and len(cells) == 5:
                rows.append({"concept": ticks(cells[0])[0], "paths": ticks(cells[1]),
                             "does": cells[2], "surface": ticks(cells[3]), "reason": cells[4]})
            elif line.startswith("| ") and base and len(cells) == 2:
                allowed |= set(ticks(cells[1]))
    return rows, base, allowed


def mapped_files():
    out = []
    for top in MAPPED:
        for d, dirs, fs in os.walk(os.path.join(ROOT, top)):
            dirs[:] = [x for x in dirs if x != "__pycache__"]
            out += [rel(os.path.join(d, f)) for f in fs]
    return sorted(out)


def git(*args):
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    return r.stdout if r.returncode == 0 else None


class Ownership(unittest.TestCase):
    """Janus held to its own map: the rule Phase G introduces, applied to Phase G."""

    def test_the_map_is_valid(self):
        rows, base, _ = read_map()
        self.assertGreater(len(rows), 40)
        self.assertEqual(owners.validate(rows), [])
        self.assertTrue(base, "modules.md names no base commit")

    def test_every_file_has_an_owner(self):
        tree = owners.Tree(read_map()[0])
        self.assertEqual([p for p in mapped_files() if tree.owner_of(p) is None], [])

    def test_surface_names_are_defined_in_their_owner(self):
        rows, bad = read_map()[0], []
        tree = owners.Tree(rows)
        defined = {}
        for p in mapped_files():
            if p.endswith(".py"):
                with open(os.path.join(ROOT, p), encoding="utf-8") as f:
                    found, _ = definitions.extract(p, f.read())
                defined.setdefault(tree.owner_of(p), set()).update(d["name"] for d in found)
        for r in rows:
            bad += [f"{r['concept']}: {n}" for n in r["surface"]
                    if n not in defined.get(r["concept"], ())]
        self.assertEqual(bad, [])

    def test_a_new_owner_says_why(self):
        self.assertEqual([r["concept"] for r in read_map()[0]
                          if r["concept"] not in ORIGINAL and not r["reason"]], [])

    def test_new_definitions_land_only_in_the_owners_a_change_named(self):
        """Since the base commit, a top-level function or class may be added only to an
        owner the "Changes in progress" table names. Skipped where the base commit is
        not in reach (an export, a shallow clone)."""
        rows, base, allowed = read_map()
        if git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}") is None:
            self.skipTest(f"base commit {base} is not in this repository")
        self.assertEqual(allowed - {r["concept"] for r in rows}, set())
        tree, bad = owners.Tree(rows), []
        changed = (git("diff", "--name-only", base, "--", "lib") or "").split() + \
            (git("ls-files", "--others", "--exclude-standard", "lib") or "").split()
        for p in sorted(set(changed)):
            if not p.endswith(".py") or not os.path.exists(os.path.join(ROOT, p)):
                continue
            with open(os.path.join(ROOT, p), encoding="utf-8") as f:
                now, _ = definitions.extract(p, f.read())
            old = git("show", f"{base}:{p}")
            before = definitions.extract(p, old)[0] if old is not None else None
            names = definitions.added(before, now)
            if names and tree.owner_of(p) not in allowed:
                bad.append("{} ({}): {}".format(p, tree.owner_of(p), ", ".join(names)))
        self.assertEqual(bad, [], "name the owner in modules.md, Changes in progress, first")


class Ratchets(unittest.TestCase):
    def test_function_level_imports(self):
        found = []
        for p in modules():
            _, tree = parse(p)
            for f in ast.walk(tree):
                if isinstance(f, ast.FunctionDef):
                    for n in ast.walk(f):
                        if isinstance(n, (ast.Import, ast.ImportFrom)):
                            found.append(f"{rel(p)}:{n.lineno}")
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
                    found.append(f"{rel(p)}:{n.lineno}: {n.value.id}.{n.attr}")
        self.assertLessEqual(len(found), MAX_PRIVATE_REACHES, "\n".join(found))

    def test_module_sizes(self):
        over = []
        for p in modules():
            with open(p, encoding="utf-8") as f:
                n = sum(1 for _ in f)
            cap = MAX_LINES.get(os.path.relpath(p, LIB), DEFAULT_MAX_LINES)
            if n > cap:
                over.append(f"{rel(p)}: {n} lines, cap {cap}")
        self.assertEqual(over, [])

    def test_function_sizes(self):
        over = []
        for p in modules():
            _, tree = parse(p)
            for n in ast.walk(tree):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    key = f"{os.path.relpath(p, LIB)}:{n.name}"
                    size = n.end_lineno - n.lineno + 1
                    if size > MAX_FUNCTION_LINES.get(key, DEFAULT_MAX_FUNCTION_LINES):
                        over.append(f"{key}: {size} lines")
        self.assertEqual(over, [])

    def test_structural_clones(self):
        """Runs of CLONE_TOKENS tokens inside one function body that occur twice in lib/
        once every name, string and number is replaced by a placeholder: the same code
        shape written out again with other names. A clone is a helper waiting to be
        written. Runs that cross from one function into the next (a row of one-line
        accessors) and module-level imports are not code written twice."""
        seen, hits = {}, []
        for p in modules():
            with open(p, encoding="utf-8") as f:
                toks = shape(f.readline)
            owner = function_of_line(parse(p)[1])
            k = 0
            while k <= len(toks) - CLONE_TOKENS:
                first, last = owner.get(toks[k][1]), owner.get(toks[k + CLONE_TOKENS - 1][1])
                if first is None or first != last:
                    k += 1
                    continue
                win = tuple(t for t, _ in toks[k:k + CLONE_TOKENS])
                if periodic(win):  # rows of a table: data, not code written twice
                    k += 1
                    continue
                here = f"{rel(p)}:{toks[k][1]}"
                if win in seen and seen[win] != here:
                    hits.append(f"{here} ~ {seen[win]}")
                    k += CLONE_TOKENS
                    continue
                seen.setdefault(win, here)
                k += 1
        self.assertLessEqual(len(hits), MAX_CLONES, "\n".join(hits))


def periodic(win, longest=12):
    """True when the window is one short shape repeated (a table's rows)."""
    return any(all(win[i] == win[i + p] for i in range(len(win) - p)) for p in range(1, longest + 1))


def function_of_line(tree):
    """{line: the innermost function containing it}, for function bodies only."""
    out = {}
    for n in sorted((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))),
                    key=lambda n: n.lineno):
        for line in range(n.body[0].lineno, n.end_lineno + 1):
            out[line] = n  # nested functions come later and win
    return out


SKIPPED = (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
           tokenize.ENDMARKER)


def shape(readline):
    """[(token shape, line)]: keywords and punctuation as they are, names as N, strings
    as S, numbers as 0."""
    out, depth = [], 0
    fstart, fend = getattr(tokenize, "FSTRING_START", None), getattr(tokenize, "FSTRING_END", None)
    for t in tokenize.generate_tokens(readline):
        if t.type in SKIPPED:
            continue
        if fstart is not None and t.type in (fstart, fend):  # 3.12+ splits an f-string up;
            depth += 1 if t.type == fstart else -1         # 3.11 sees one string: so do we
            if depth == 0:
                out.append(("S", t.start[0]))
            continue
        if depth:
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
