"""P2-10: the calibration harness runs a 2-item dry set (no model) end to end:
real repos, real compiled orders, the scorer, the cost cap and the judge's
checkable-evidence rule."""
import importlib.util
import os
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("calib_harness", os.path.join(HERE, "calibration", "harness.py"))
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class DrySet(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="janus-calib-test-")
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_builder_and_judge_items(self):
        b = harness.run_set("builder", root=self.root, dry=True, model="claude-haiku-5-5",
                            effort="low", cap_usd=1.0, jobs=1, only={"py-02-paginate"})
        self.assertEqual((b["summary"]["passed"], b["summary"]["total"]), (1, 1))
        item = b["items"][0]
        self.assertTrue(item["hidden_ok"] and item["checks_ok"])
        self.assertEqual(item["fence_misses"], 0)
        order = open(os.path.join(self.root, "builder", "py-02-paginate", "order.txt")).read()
        self.assertIn("   18      start = page * size", order)  # code-carrying order
        j = harness.run_set("judge", root=self.root, dry=True, model="claude-haiku-5-5",
                            effort="low", cap_usd=1.0, jobs=1, only={"py-02-paginate-bad"})
        self.assertEqual(j["summary"]["passed"], 1)
        self.assertTrue(j["items"][0]["exact"])

    def test_scoring_rules(self):
        task = harness.load_task("py-02-paginate")
        bad = {"expect": "reject", "breaks": "R2", "file": "paging.py", "line": 18, "out_of_scope": []}
        ok = {"expect": "approve", "out_of_scope": []}
        changed = {"paging.py": [(18, 18)]}
        ev = [{"requirement": "R2", "file": "paging.py", "line": 18}]
        self.assertEqual(harness.score_judge(bad, task, {"status": "reject", "evidence": ev}, changed)[:2],
                         (True, True))
        # a line outside the diff is not checkable: the reject is a miss
        far = [{"requirement": "R2", "file": "paging.py", "line": 3}]
        self.assertFalse(harness.score_judge(bad, task, {"status": "reject", "evidence": far}, changed)[0])
        # on a clean diff, only a reject with checkable evidence fails; a concern does not
        self.assertFalse(harness.score_judge(ok, task, {"status": "reject", "evidence": ev}, changed)[0])
        self.assertTrue(harness.score_judge(ok, task, {"status": "concern"}, changed)[0])
        # no verdict at all is not a pass, even on a clean diff
        self.assertFalse(harness.score_judge(ok, task, {}, changed)[0])
        # an out-of-scope requirement cannot carry a reject
        part = {"expect": "approve", "out_of_scope": [["R2", "t02"]]}
        self.assertTrue(harness.score_judge(part, task, {"status": "reject", "evidence": ev}, changed)[0])

    def test_cost_cap_and_fence_count(self):
        r = harness.run_set("builder", root=self.root, dry=True, model="claude-haiku-5-5",
                            effort="low", cap_usd=0.0, jobs=1, only={"py-01-slugify"})
        self.assertEqual(r["items"][0].get("skipped"), "cost cap reached")
        wt = "/w"
        self.assertEqual(len(harness.fence_misses(
            ["cd '/w' && ls", "ls", "cd '/w' && git commit -m x"], wt)), 2)


if __name__ == "__main__":
    unittest.main()


class ReviewerScorer(unittest.TestCase):
    def test_found_and_unseeded(self):
        import json
        gaps = json.load(open(os.path.join(HERE, "calibration", "reviewer", "rv-02-ratelimit",
                                           "gaps.json")))["gaps"]
        items = [
            {"anchor": "R4", "kind": "risk", "severity": "P0", "question": "Redis down: fail open?"},
            {"anchor": "R4", "kind": "risk", "severity": "P1", "question": "Redis down again"},  # G2 taken
            {"anchor": "R6", "kind": "gap", "severity": "P1", "question": "count rejected?"},  # trap
            {"anchor": "R1", "kind": "fork", "severity": "P1", "why": "sliding window or fixed?"},
            {"anchor": "R5", "kind": "gap", "severity": "P2", "why": "plan lookup?"},  # a P2 finds (A)
        ]
        found, unseeded = harness.score_reviewer(items, gaps)
        self.assertEqual(found, ["G1", "G2", "G4"])
        self.assertEqual(len(unseeded), 2)

    def test_shotgun_reviewer_fails(self):
        """Items of every kind on every requirement, without the words of any gap."""
        import json
        total_found = total_unseeded = 0
        rdir = os.path.join(HERE, "calibration", "reviewer")
        for spec in sorted(os.listdir(rdir)):
            if not os.path.isdir(os.path.join(rdir, spec)):
                continue
            gaps = json.load(open(os.path.join(rdir, spec, "gaps.json")))["gaps"]
            items = [{"anchor": "R%d" % r, "kind": k, "severity": sev, "question": "Is this right?"}
                     for r in range(1, 8) for k in ("gap", "risk", "contradiction", "fork")
                     for sev in ("P1", "P2")]
            found, unseeded = harness.score_reviewer(items, gaps)
            total_found += len(found)
            total_unseeded += len(unseeded)
        self.assertEqual(total_found, 0)
        self.assertGreater(total_unseeded, 3)
