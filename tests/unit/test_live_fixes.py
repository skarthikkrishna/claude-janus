import unittest

from janus import machine
from janus.ledger import event


class TaskBaseTree(unittest.TestCase):
    """Live P5-09: a feature task's judge reads its own change, so the tree a finished
    task was approved on becomes the next task's judge base."""

    def test_finished_task_tree_is_next_base(self):
        s = machine.FOLD.initial()
        s = machine.apply(s, event("task_started", {"id": "t01", "slice": 1}))
        s["evaluated"] = {"tree": "aaa", "base_tree": "base"}
        s["repo"] = "app"
        s = machine.apply(s, event("task_finished", {"id": "t01"}))
        self.assertEqual(s["task_base_tree"], {"repo": "app", "tree": "aaa"})
        s = machine.apply(s, event("task_started", {"id": "t02", "slice": 1}))
        self.assertIsNone(s["evaluated"])
        self.assertEqual(s["task_base_tree"]["tree"], "aaa")

    def test_finish_without_evaluation_keeps_base(self):
        s = machine.FOLD.initial()
        s["task_base_tree"] = {"repo": "app", "tree": "aaa"}
        s = machine.apply(s, event("task_finished", {"id": "t02"}))
        self.assertEqual(s["task_base_tree"]["tree"], "aaa")


class Reopens(unittest.TestCase):
    """5.4: a test path the approved plan reopens for a task is not locked for it."""

    def test_reopened_path_unlocked_for_its_task_only(self):
        from janus import stop
        s = machine.FOLD.initial()
        s = machine.apply(s, event("plan_recorded", {"plan": {"1": ["t01", "t02", "t03"]},
                                                     "reopens": {"t02": ["tests/test_k.py"]}}))
        s["test_lock"] = {"app": {"tests/test_k.py": {"task": "t01"}}}
        self.assertEqual(stop.locked_paths(s, "app", "t02"), [])
        self.assertEqual(stop.locked_paths(s, "app", "t03"), ["tests/test_k.py"])

    def test_an_unlock_on_a_park_card_holds_for_its_task_only(self):
        from janus import stop
        s = machine.FOLD.initial()
        s["test_lock"] = {"app": {"tests/test_k.py": {"task": "t01"}}}
        s = machine.apply(s, event("tests_unlocked", {"repo": "app", "task": "t02",
                                                      "paths": ["tests/test_k.py"]}))
        self.assertEqual(stop.locked_paths(s, "app", "t02"), [])
        self.assertEqual(stop.locked_paths(s, "app", "t03"), ["tests/test_k.py"])


class Tripwire(unittest.TestCase):
    """12: a test file with fewer assertions than test functions is named, per file."""

    def test_weak_tests(self):
        import tempfile
        from pathlib import Path
        from janus import judge
        with tempfile.TemporaryDirectory() as d:
            files = {"tests/test_a.py": "def test_x():\n    pass\n\ndef test_y():\n    assert 1\n",
                     "tests/test_b.py": "def test_x():\n    assert f() == 2\n",
                     "t/c.test.js": "it('x', () => {})\ntest('y', () => { expect(1).toBe(1) })\n",
                     "t/D.java": "@Test void a() { assertEquals(1, f()); }\n",
                     "tests/data.bin": "\x00"}
            for rel, text in files.items():
                (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / rel).write_text(text)
            self.assertEqual(judge.weak_tests(d, list(files) + ["tests/gone.py"]),
                             ["t/c.test.js", "tests/test_a.py"])


class Ownership(unittest.TestCase):
    """Live P5-09: a task that only creates files owns nothing else."""

    def test_owned(self):
        from janus import tasks
        self.assertEqual(tasks.owned({"owns": [], "new": ["a.py"]}), [])
        self.assertEqual(tasks.owned({"owns": ["b.py"], "new": ["a.py"]}), ["b.py"])
        self.assertEqual(tasks.owned({}), ["."])  # the small path's task
        self.assertEqual(tasks.owned({"owns": [], "new": []}), ["."])


class JudgeRulings(unittest.TestCase):
    """Live P5-09: the judge is told the operator's standing rulings."""

    def test_pack_carries_active_rulings(self):
        from janus import judge
        s = machine.FOLD.initial()
        s["rulings"] = [{"topic": "scope", "answer": "old", "superseded_by": "d2"},
                        {"topic": "scope", "answer": "defer four functions"},
                        {"topic": "x", "answer": "gone", "undone": True}]
        do, _ = judge.pack(s, {"id": "t01"}, "")
        self.assertIn("scope: defer four functions", do)
        self.assertNotIn("old", do)
        self.assertNotIn("gone", do)


class DesignCoverage(unittest.TestCase):
    """Live P5-09: a design must cover every requirement of the spec."""

    def test_uncovered_requirement_refused(self):
        import json, pathlib, tempfile
        from janus import drafts
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "design.md").write_text("design\n")
        (d / "slices.json").write_text(json.dumps([{"n": 1, "repo": "app", "depends_on_release_of": []}]))
        t = {"id": "t01", "slice": 1, "title": "a", "requirement_ids": ["R1"], "owns": [],
             "new": ["app/k.py"], "pointers": [], "checks": [], "check_args": [],
             "consumes_topics": [], "depends_on": []}
        (d / "tasks.jsonl").write_text(json.dumps(t) + "\n")
        _, probs = drafts.validate_design(d, {"repo_ids": ["app"], "requirement_ids": ["R1", "R2", "R10"]})
        self.assertTrue(any("no task covers R2, R10" in p for p in probs), probs)
        # 23.3: the design is written once, so a slice listed without tasks is refused too
        (d / "slices.json").write_text(json.dumps([{"n": 1, "repo": "app", "depends_on_release_of": []},
                                                   {"n": 2, "repo": "app", "depends_on_release_of": []}]))
        _, probs = drafts.validate_design(d, {"repo_ids": ["app"], "requirement_ids": ["R1", "R2", "R10"]})
        self.assertTrue(any("no task covers" in p for p in probs), probs)
        self.assertIn("slice 2 has no tasks: the design covers every slice, once", probs)
        # a requirement a slice gate meets (a release) needs no task
        (d / "slices.json").write_text(json.dumps([{"n": 1, "repo": "app", "depends_on_release_of": [],
                                                    "gate_requirements": ["R2", "R10"]}]))
        _, probs = drafts.validate_design(d, {"repo_ids": ["app"], "requirement_ids": ["R1", "R2", "R10"]})
        self.assertFalse(any("no task covers" in p for p in probs), probs)


class StatusVerbs(unittest.TestCase):
    """Live P6-07: `janus status` crashed in spec and design (no verbs entry)."""

    def test_every_stage_has_verbs(self):
        from janus import render
        for stage in ("setup", "prepare", "build", "diff_review", "ship_prep", "done", "abandoned",
                      "spec", "design", "slice_ready", "awaiting_external"):
            self.assertTrue(render.verbs_for({"feature": "f1", "stage": stage, "park": None}), stage)


class AcceptOverride(unittest.TestCase):
    """Live P6-07: accepting paths into a task keeps the task."""

    def test_override_keeps_task(self):
        s = machine.FOLD.initial()
        s = machine.apply(s, event("task_started", {"id": "t03", "slice": 3}))
        s = machine.apply(s, event("scope_changed", {"override": True, "accepted": ["a.py"]}))
        self.assertEqual(s["task"], {"id": "t03", "slice": 3})
        s = machine.apply(s, event("scope_changed", {"text": "new scope", "stage": "spec"}))
        self.assertIsNone(s["task"])


if __name__ == "__main__":
    unittest.main()
