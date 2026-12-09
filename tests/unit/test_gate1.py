"""Spec 23.5: a spec's acceptance examples, their translation into checks, and the
runner (an expectation, and a running instance beside the check)."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

from janus import checks, drafts, paths

SPEC = """# Export

Why.

R1: exporting writes a header row.
  Observe: `tool export two.json` prints `id,name` first.
  Observe: the settings page shows the export button.
R2: errors read plainly.
- By eye: the message for a missing file.

## Out of scope
- R9: not a requirement, and this line is no example
  Observe: nothing here counts.
"""
PY = sys.executable


class Examples(unittest.TestCase):
    def test_examples_are_read_per_requirement_and_a_heading_ends_them(self):
        self.assertEqual([(r, n, k) for r, n, k, _ in drafts.examples(SPEC)],
                         [("R1", 1, "observe"), ("R1", 2, "observe"), ("R2", 1, "eye")])

    def design(self, acceptance):
        d = Path(tempfile.mkdtemp(prefix="janus-accept-"))
        self.addCleanup(shutil.rmtree, d, True)
        (d / "design.md").write_text("d\n")
        (d / "slices.json").write_text(json.dumps([{"n": 1, "repo": "app"}]))
        (d / "tasks.jsonl").write_text(json.dumps({"id": "t01", "slice": 1, "title": "x",
                                                   "requirement_ids": ["R1", "R2"]}) + "\n")
        if acceptance is not None:
            (d / "acceptance.json").write_text(json.dumps(acceptance))
        ctx = {"repo_ids": ["app"], "requirement_ids": ["R1", "R2"], "examples": drafts.examples(SPEC)}
        return drafts.validate_design(d, ctx)

    def test_every_observe_example_needs_one_entry(self):
        ok = [{"requirement": "R1", "example": 1, "repo": "app", "argv": ["tool", "export", "two.json"],
               "expect": {"exit": 0, "stdout_contains": "id,name"}},
              {"requirement": "R1", "example": 2, "prose": "a person looks at the page"}]
        files, problems = self.design(ok)
        self.assertEqual(problems, [])
        self.assertIn("acceptance.json", files)
        self.assertIn("acceptance.json is missing", self.design(None)[1][0])
        self.assertEqual(self.design(ok[:1])[1], [
            "R1 example 2 has no entry in acceptance.json: translate it into a check, or say in "
            "`prose` why no command can show it"])
        got = self.design(ok + [dict(ok[0]), {"requirement": "R2", "example": 1, "prose": "x"},
                                dict(ok[0], example=2, argv="tool export")])
        self.assertEqual(got[1], [
            "R1 example 1 is translated twice",
            "acceptance.json entry 4: no `Observe:` or `Keep:` example ('R2', 1) in the spec",   # R2's is By eye
            "R1 example 2 is translated twice"])

    def test_a_spec_without_observe_lines_needs_no_file(self):
        d = Path(tempfile.mkdtemp(prefix="janus-accept-"))
        self.addCleanup(shutil.rmtree, d, True)
        self.assertEqual(drafts._acceptance(d, {}, {"app"}, {"examples": [("R1", 1, "eye", "x")]}), [])


class Runner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="janus-run-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = paths.state_home("default", {"JANUS_HOME": os.path.join(self.tmp, "janus")})
        self.wt = os.path.join(self.tmp, "wt")
        os.mkdir(self.wt)

    def run_one(self, **e):
        entry = dict({"requirement": "R1", "example": 1, "repo": "app", "expect": {"exit": 0}}, **e)
        return checks.run_acceptance(self.home, entry, self.wt, environ=dict(os.environ))

    def test_the_expectation_is_an_exit_code_and_text(self):
        hello = [PY, "-c", "print('id,name')"]
        self.assertTrue(self.run_one(argv=hello)["met"])
        self.assertTrue(self.run_one(argv=hello, expect={"exit": 0, "stdout_contains": "id,name"})["met"])
        self.assertFalse(self.run_one(argv=hello, expect={"exit": 0, "stdout_contains": "id;name"})["met"])
        r = self.run_one(argv=[PY, "-c", "import sys; sys.exit(3)"])
        self.assertEqual((r["met"], r["exit"], r["id"]), (False, 3, "R1.1"))
        self.assertTrue(self.run_one(argv=[PY, "-c", "import sys; sys.exit(3)"], expect={"exit": 3})["met"])
        r = self.run_one(argv=["no-such-program-janus"])
        self.assertEqual((r["met"], r["exit"]), (False, 127))
        self.assertTrue(os.path.exists(r["log"]))

    def test_a_running_instance_is_waited_for_and_then_stopped(self):
        serve = [PY, "-c", "import time, pathlib\ntime.sleep(1.2)\npathlib.Path('up').write_text('1')\n"
                           "pathlib.Path('pid').write_text(str(__import__('os').getpid()))\ntime.sleep(60)"]
        probe = [PY, "-c", "import os, sys; sys.exit(0 if os.path.exists('up') else 1)"]
        started = time.time()
        r = self.run_one(argv=probe, start=serve, ready_s=10)
        self.assertTrue(r["met"])
        self.assertLess(time.time() - started, 9)                        # as soon as it is up
        pid = int(Path(self.wt, "pid").read_text())
        time.sleep(0.2)
        with self.assertRaises(ProcessLookupError):                      # the instance is gone
            os.kill(pid, 0)

    def test_an_instance_that_never_comes_up_is_not_met_within_ready_s(self):
        r = self.run_one(argv=[PY, "-c", "import sys; sys.exit(1)"],
                         start=[PY, "-c", "import time; time.sleep(60)"], ready_s=2)
        self.assertFalse(r["met"])


if __name__ == "__main__":
    unittest.main()
