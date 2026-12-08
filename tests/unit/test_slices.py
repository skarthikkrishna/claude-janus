"""P2-02: slices.json and tasks.jsonl validation and pointer stamping (spec 5.4).
Unit: a missing path, a glob in `owns`, a pointer into a dependency's file marked late."""
import json
import os
import unittest

from janus import gitx, slices
from support.replay import Workspace, git

SLICES = [{"n": 1, "repo": "app", "depends_on_release_of": []}]


def task(tid, **kw):
    t = {"id": tid, "slice": 1, "title": "do " + tid, "requirement_ids": ["R1"],
         "owns": ["src/app.py"], "new": [], "pointers": [], "checks": ["unit"],
         "check_args": [], "consumes_topics": [], "depends_on": []}
    t.update(kw)
    return t


class Pure(unittest.TestCase):
    def v(self, tasks, sl=SLICES, **kw):
        return slices.validate_tasks(tasks, sl, **kw)

    def test_good_set_passes(self):
        self.assertEqual(self.v([task("t01"), task("t02", depends_on=["t01"])]), [])

    def test_glob_in_owns_rejected(self):
        out = self.v([task("t01", owns=["src/*.py"])])
        self.assertTrue(any("glob" in p for p in out), out)

    def test_bad_paths_rejected(self):
        for bad in ("/etc/passwd", "../x", "src//a", "C:/x", "a\\b"):
            out = self.v([task("t01", owns=[bad])])
            self.assertTrue(out, bad)

    def test_unknown_key_dependency_and_cycle(self):
        out = self.v([task("t01", depends_on=["t02"]), task("t02", depends_on=["t01"]),
                      task("t03", depends_on=["t09"], extra=1)])
        self.assertTrue(any("depends on itself" in p for p in out))
        self.assertTrue(any("t09, which does not exist" in p for p in out))
        self.assertTrue(any("unknown key `extra`" in p for p in out))

    def test_pointer_lines_shape(self):
        out = self.v([task("t01", pointers=[{"path": "src/app.py", "lines": [9, 2], "why": "x"}])])
        self.assertTrue(any("lines" in p for p in out))

    def test_unapproved_check(self):
        out = self.v([task("t01", checks=["lint"])], check_ids=lambda n: {"unit"})
        self.assertTrue(any("not an approved check" in p for p in out))

    def test_slices(self):
        self.assertEqual(slices.validate_slices(SLICES, {"app"}), [])
        out = slices.validate_slices([{"n": 1, "repo": "app", "depends_on_release_of": [2]},
                                      {"n": 2, "repo": "lib"}], {"app"})
        self.assertTrue(any("does not come before" in p for p in out))
        self.assertTrue(any("not registered" in p for p in out))

    def test_reopened_tests(self):
        lines = slices.reopened_tests([task("t07", owns=["tests"])], {"tests/test_app.py"})
        self.assertEqual(lines, ["t07 reopens tests/test_app.py"])

    def test_design_reopens(self):
        """Live P5-09: later tasks owning the test file an earlier task writes reopen it."""
        is_test = lambda p: p.startswith("tests/")
        ts = [task("t01", owns=[], new=["app/k.py", "tests/test_k.py"]),
              task("t02", owns=["app/k.py", "tests/test_k.py"]),
              task("t03", owns=["app/k.py"], new=["tests/test_k3.py"]),
              task("t04", owns=["tests"])]
        self.assertEqual(slices.reopens(ts, {"tests/old.py"}, is_test), {
            "t02": ["tests/test_k.py"], "t04": ["tests/old.py", "tests/test_k.py", "tests/test_k3.py"]})

    def test_parse(self):
        ts, out = slices.parse_tasks('{"id": "t01"}\n\nnot json\n')
        self.assertEqual(len(ts), 1)
        self.assertEqual(out, ["tasks.jsonl line 3 is not JSON"])


class OnRepo(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.c = self.ws.repos["app"].checkout
        old = os.environ.get("GIT_CONFIG_GLOBAL")
        os.environ["GIT_CONFIG_GLOBAL"] = self.ws.env_git["GIT_CONFIG_GLOBAL"]
        self.addCleanup(lambda: os.environ.pop("GIT_CONFIG_GLOBAL") if old is None
                        else os.environ.__setitem__("GIT_CONFIG_GLOBAL", old))
        self.head = gitx.rev(self.c, "HEAD")
        self.exists, self.blob = slices.tree_reader(self.c, self.head)

    def test_missing_path(self):
        out = slices.validate_tasks(
            [task("t01", owns=["src/nope.py"]),
             task("t02", pointers=[{"path": "src/gone.py", "lines": [1, 2], "why": "x"}]),
             task("t03", owns=[], new=["src/app.py"])],
            SLICES, exists=lambda n, p: self.exists(p))
        self.assertTrue(any("owns 'src/nope.py', which does not exist" in p for p in out), out)
        self.assertTrue(any("names 'src/gone.py'" in p for p in out), out)
        self.assertTrue(any("already exists" in p for p in out), out)

    def test_directory_prefix_and_new_file_pointer(self):
        ts = [task("t01", owns=["src"], new=["src/budget.py"]),
              task("t02", depends_on=["t01"],
                   pointers=[{"path": "src/budget.py", "lines": [1, 5], "why": "uses"}])]
        self.assertEqual(slices.validate_tasks(ts, SLICES, exists=lambda n, p: self.exists(p)), [])

    def test_stamp_and_late(self):
        ts = [task("t01", owns=["src/app.py"]),
              task("t02", owns=["tests/test_app.py"], depends_on=["t01"],
                   pointers=[{"path": "src/app.py", "lines": [1, 2], "why": "exemplar"},
                             {"path": "README.md", "lines": [1, 1], "why": "doc"}])]
        out = slices.stamp(ts, lambda n, p: self.blob(p))
        p_late, p_now = out[1]["pointers"]
        self.assertTrue(p_late["late"])
        self.assertIsNone(p_late["blob"])
        self.assertFalse(p_now["late"])
        self.assertEqual(p_now["blob"], git(self.ws.env_git, self.c, "rev-parse", "HEAD:README.md").strip())
        # at release, the late pointer is stamped from the work tree as it is then
        (self.c / "src" / "app.py").write_text("def greet():\n    return 'hello'\n")
        rel = slices.stamp_late(out[1], self.c)
        want = git(self.ws.env_git, self.c, "hash-object", "src/app.py").strip()
        self.assertEqual(rel["pointers"][0]["blob"], want)
        self.assertEqual(rel["pointers"][1]["blob"], p_now["blob"])
        self.assertEqual(json.loads(json.dumps(rel)), rel)


if __name__ == "__main__":
    unittest.main()
