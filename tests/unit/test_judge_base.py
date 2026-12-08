import unittest

from janus import machine
from janus.ledger import event


class TaskBaseTree(unittest.TestCase):
    """Live P5-09: a feature task's judge reads its own change, so the tree a finished
    task was approved on becomes the next task's judge base."""

    def test_finished_task_tree_is_next_base(self):
        s = machine.initial()
        s = machine.apply(s, event("task_started", {"id": "t01", "slice": 1}))
        s["evaluated"] = {"tree": "aaa", "base_tree": "base"}
        s = machine.apply(s, event("task_finished", {"id": "t01"}))
        self.assertEqual(s["task_base_tree"], "aaa")
        s = machine.apply(s, event("task_started", {"id": "t02", "slice": 1}))
        self.assertIsNone(s["evaluated"])
        self.assertEqual(s["task_base_tree"], "aaa")

    def test_finish_without_evaluation_keeps_base(self):
        s = machine.initial()
        s["task_base_tree"] = "aaa"
        s = machine.apply(s, event("task_finished", {"id": "t02"}))
        self.assertEqual(s["task_base_tree"], "aaa")


if __name__ == "__main__":
    unittest.main()
