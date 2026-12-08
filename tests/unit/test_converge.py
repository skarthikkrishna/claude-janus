"""P5-05: converge findings: four classes, anchored, validated at ingest."""
import json
import os
import tempfile
import unittest

from janus import drafts


class Findings(unittest.TestCase):
    def check(self, items):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "findings.json"), "w") as f:
            f.write(items if isinstance(items, str) else json.dumps(items))
        return drafts.validate("converge", d, {"requirement_ids": ["R1", "R2"]})

    def test_classes_and_anchors(self):
        files, problems = self.check([{"class": "partial", "requirement": "R2", "what": "no punctuation"},
                                      {"class": "unrequested", "where": "src/x.py:3", "what": "debug print"}])
        self.assertEqual(problems, [])
        self.assertIn("findings.json", files)
        self.assertEqual(self.check([]), ({"findings.json": "[]"}, []))
        _, problems = self.check([{"class": "nit", "what": ""}, {"class": "missing", "requirement": "R9",
                                                                 "what": "x"}])
        self.assertEqual(len(problems), 4, problems)
        self.assertEqual(self.check("{")[1], ["findings.json is not JSON"])


if __name__ == "__main__":
    unittest.main()
