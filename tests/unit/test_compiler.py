"""P2-03: the order compiler in full (spec 8.3). Unit: over-budget fails with a
reason (instruction part and inlined code separately, never truncated); golden
orders for a builder with pointers, rules and a previous attempt, and a judge."""
import os
import unittest
from pathlib import Path

from janus import compiler, gitx, slices
from support.replay import Workspace

GOLDEN = Path(__file__).resolve().parent.parent / "golden" / "orders"


def builder_spec(**kw):
    spec = {"role": "builder", "feature": "f3", "scope": "s1", "task": "t04", "attempt": 2,
            "worktree": "/w/wt/retry/app", "draft": "/w/local/drafts/f3.s1.t04.b2",
            "owns": ["src/app.py"], "new": ["tests/test_budget.py"],
            "do": "Add a retry budget. Acceptance: R3 holds.",
            "previous": "check unit failed: test_budget asserted 3 == 2",
            "rules": [{"text": "Tests live under tests/", "path": "pyproject.toml", "blob": "a" * 40},
                      {"text": "Old rule", "path": "setup.cfg", "blob": "b" * 40, "stale": True}],
            "code": [{"path": "src/app.py", "lines": [1, 2], "text": "def greet():\n    return 'hi'",
                      "late": False, "why": "exemplar"}],
            "checks": [{"id": "unit", "argv": ["python3", "-m", "pytest", "tests/test_budget.py"]}],
            "cpt": 3.5}
    spec.update(kw)
    return spec


class Golden(unittest.TestCase):
    def check(self, name, text):
        path = GOLDEN / (name + ".txt")
        if os.environ.get("UPDATE_GOLDEN") or not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.assertEqual(text, path.read_text())

    def test_builder(self):
        self.check("builder", compiler.compile_order(builder_spec()))

    def test_builder_with_the_owners_it_must_use(self):
        """23.3: signatures of the `uses` owners, never their bodies, inside a fifth of
        the code budget."""
        uses = ["Clock.now: def now() -> float  [src/clock.py:3]",
                "Policy.limit  [src/policy.py] (not written yet)"]
        text = compiler.compile_order(builder_spec(uses=uses))
        self.check("builder_uses", text)
        self.assertLess(text.index("USE, DO NOT RE-IMPLEMENT"), text.index("CONTEXT:"))
        with self.assertRaises(compiler.CompileError) as e:
            compiler.compile_order(builder_spec(uses=["x" * 60] * 40))
        self.assertIn("over the 1750 share", str(e.exception))

    def test_a_ratchet_says_only_what_the_change_adds_counts(self):
        """Live gates run: a builder read `lint` as "must exit 0" and asked to clear old findings."""
        text = compiler.compile_order(builder_spec(checks=[
            {"id": "unit", "argv": ["python3", "-m", "unittest"]},
            {"id": "lint", "argv": ["python3", "tools/lint.py"], "ratchet": True}]))
        self.assertIn("unit runs `python3 -m unittest`; lint runs `python3 tools/lint.py`"
                      + compiler.RATCHET_NOTE, text)

    def test_judge(self):
        spec = builder_spec(role="judge", attempt=1, previous=None, rules=[], code=[], checks=[],
                            do="Judge t04's diff against R3. Out of scope: src/other.py (t05).",
                            done_when="your verdict is in status.json",
                            finish="FINISH: write /w/local/drafts/f3.s1.t04.j1/status.json as "
                                   "{\"status\": \"approve | reject | concern\", \"evidence\": [...], "
                                   "\"note\": \"...\"}, then stop.")
        text = compiler.compile_order(spec)
        self.assertNotIn("cd '", text)
        self.assertIn("SHELL: only `janus` commands", text)
        self.check("judge", text)

    def test_small_path_scope_line(self):
        text = compiler.compile_order(builder_spec(owns=["."], new=[], attempt=1))
        self.assertIn("YOU MAY EDIT: . (this small change; at most 5 files, 150 changed lines)", text)
        self.assertNotIn("PREVIOUS ATTEMPT", text)


class Budgets(unittest.TestCase):
    def test_instruction_over_budget(self):
        with self.assertRaises(compiler.CompileError) as cm:
            compiler.compile_order(builder_spec(do="x" * 6000))
        self.assertIn("nothing is truncated", str(cm.exception))

    def test_code_over_budget(self):
        big = "\n".join(f"line {i}" for i in range(2000))
        with self.assertRaises(compiler.CompileError) as cm:
            compiler.compile_order(builder_spec(code=[{"path": "a.py", "lines": [1, 2000],
                                                        "text": big}]))
        self.assertIn("inlined code", str(cm.exception))

    def test_factor_changes_budget(self):
        spec = builder_spec(do="x" * 4000)
        compiler.compile_order(dict(spec, cpt=4.0))  # 6,000 characters: fits
        with self.assertRaises(compiler.CompileError):
            compiler.compile_order(dict(spec, cpt=2.5))  # 3,750: does not

    def test_rules_capped_and_stale_named(self):
        rules = [{"text": f"r{i}", "path": "p", "blob": "c" * 40} for i in range(20)]
        rules.append({"text": "s", "path": "q.md", "blob": "d" * 40, "stale": True})
        text = compiler.compile_order(builder_spec(rules=rules))
        self.assertEqual(text.count("[p@"), compiler.MAX_RULES)
        self.assertIn("RULES LEFT OUT (stale): q.md@dddddddddddd", text)

    def test_long_previous_note_fails(self):
        with self.assertRaises(compiler.CompileError):
            compiler.compile_order(builder_spec(previous="y" * 1300))

    def test_family_factor(self):
        self.assertEqual(compiler.family_of("claude-haiku-5-5"), "haiku")
        self.assertEqual(compiler.chars_per_token("claude-opus-5-5"), 3.5)
        self.assertEqual(compiler.chars_per_token("mystery"), 3.0)
        self.assertEqual(compiler.chars_per_token("haiku", {"chars_per_token": 3.9}), 3.9)


class Inline(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.c = self.ws.repos["app"].checkout
        old = os.environ.get("GIT_CONFIG_GLOBAL")
        os.environ["GIT_CONFIG_GLOBAL"] = self.ws.env_git["GIT_CONFIG_GLOBAL"]
        self.addCleanup(lambda: os.environ.pop("GIT_CONFIG_GLOBAL") if old is None
                        else os.environ.__setitem__("GIT_CONFIG_GLOBAL", old))

    def test_blob_and_late(self):
        head = gitx.rev(self.c, "HEAD")
        _, blob = slices.tree_reader(self.c, head)
        ts = [{"id": "t01", "slice": 1, "owns": ["src/app.py"]},
              {"id": "t02", "slice": 1, "owns": ["tests"], "depends_on": ["t01"],
               "pointers": [{"path": "src/app.py", "lines": [2, 2], "why": "x"},
                            {"path": "README.md", "lines": [1, 1], "why": "y"}]}]
        t2 = slices.stamp(ts, lambda n, p: blob(p))[1]
        (self.c / "src" / "app.py").write_text("def greet():\n    return 'late'\n")
        (self.c / "README.md").write_text("changed in the work tree\n")
        blocks = compiler.inline(t2, repo_dir=self.c, worktree=self.c)
        self.assertEqual(blocks[0]["text"], "    return 'late'")
        self.assertTrue(blocks[0]["late"])
        self.assertEqual(blocks[1]["text"], "# app")  # the stamped blob, not the edited file
        text = compiler.compile_order(builder_spec(code=blocks))
        self.assertIn("    2      return 'late'", text)
        self.assertIn("(late: as left by the tasks this one depends on)", text)

    def test_past_the_end(self):
        t = {"pointers": [{"path": "README.md", "lines": [5, 9], "late": True}]}
        with self.assertRaises(compiler.CompileError):
            compiler.inline(t, repo_dir=self.c, worktree=self.c)


if __name__ == "__main__":
    unittest.main()


class JudgeDiffNumbering(unittest.TestCase):
    def test_numbers_are_new_file_lines(self):
        from janus import judge
        diff = ("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -10,2 +10,3 @@ def f():\n"
                "     a = 1\n-    b = 2\n+    b = 3\n+++ c\n@@ -40 +40,2 @@\n-x\n+y\n+z\n")
        do, block = judge.pack({"text": "t"}, {"id": "t01"}, diff)
        lines = block["text"].splitlines()
        self.assertIn("   10       a = 1", lines)
        self.assertIn("   11  +    b = 3", lines)
        self.assertIn("   12  +++ c", lines)  # an added line that looks like a header
        self.assertIn("   41  +z", lines)
        self.assertIn("       -    b = 2", lines)
        order = compiler.compile_order({"role": "judge", "feature": "f", "scope": "s0", "task": "t",
                                        "attempt": 1, "worktree": "/w", "draft": "/d", "do": do,
                                        "code": [block]})
        self.assertIn("\n   11  +    b = 3\n", order)  # not renumbered by the compiler
