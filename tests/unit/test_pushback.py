"""P3-03: the reviewer item shape, admission and irreversible forcing (spec 10)."""
import json
import unittest

from janus import pushback


def item(**kw):
    it = {"topic": "retry-semantics", "severity": "P1", "kind": "fork", "anchor": "R3",
          "outcomes": ["retries forever", "gives up after 3"], "question": "Cap retries?",
          "why": "unbounded retries hammer the provider",
          "options": [{"label": "Cap at 3", "pros": "", "cons": ""},
                      {"label": "No cap", "pros": "", "cons": ""}],
          "recommend": 0, "reversible": True}
    it.update(kw)
    return it


CTX = {"requirement_ids": ["R1", "R2", "R3"], "line_count": lambda p: {"src/a.py": 40}.get(p),
       "security_paths": ["src/auth/"], "external_consumers": False}


class Shape(unittest.TestCase):
    def test_four_options_rejected(self):
        opts = [{"label": "o%d" % i} for i in range(4)]
        items, problems = pushback.validate(json.dumps([item(options=opts)]))
        self.assertEqual(items, [])
        self.assertTrue(any("4 options" in p for p in problems), problems)

    def test_every_problem_reported_and_you_decide_refused(self):
        bad = item(severity="P9", kind="nit", recommend=5, topic="Not A Slug",
                   options=[{"label": "You decide"}])
        _, problems = pushback.validate(json.dumps([bad, "x"]))
        self.assertGreaterEqual(len(problems), 5, problems)

    def test_empty_list_is_fine(self):
        self.assertEqual(pushback.validate("[]"), ([], []))


class Admission(unittest.TestCase):
    def test_p1_without_anchor_demoted(self):
        [a] = pushback.admit([item(anchor="R9")], CTX)
        self.assertEqual((a["severity"], a["demoted_from"]), ("P2", "P1"))
        [b] = pushback.admit([item(anchor="the retry part")], CTX)
        self.assertEqual(b["severity"], "P2")

    def test_p0_needs_two_distinct_outcomes(self):
        [a] = pushback.admit([item(severity="P0", outcomes=["breaks", "Breaks "])], CTX)
        self.assertEqual(a["severity"], "P2")

    def test_path_anchor_resolves_at_the_base(self):
        [ok] = pushback.admit([item(anchor="src/a.py:12")], CTX)
        self.assertEqual(ok["severity"], "P1")
        [past] = pushback.admit([item(anchor="src/a.py:99")], CTX)
        self.assertEqual(past["severity"], "P2")

    def test_p2_untouched(self):
        [a] = pushback.admit([item(severity="P2", anchor="nowhere")], CTX)
        self.assertNotIn("demoted_from", a)


class Forcing(unittest.TestCase):
    def test_security_path_loses_you_decide(self):
        it = item(anchor="src/auth/token.py:3", why="tokens in src/auth/token.py leak")
        self.assertIn("You decide", pushback.card_options(it))
        [a] = pushback.admit([it], CTX)
        self.assertEqual((a["reversible"], a["irreversible"]), (False, "security"))
        self.assertNotIn("You decide", pushback.card_options(a))

    def test_migration_and_deletion_classes(self):
        [m] = pushback.admit([item(why="needs db/migrations/0004_add.sql")], CTX)
        self.assertEqual(m["irreversible"], "migration")
        [d] = pushback.admit([item(question="Delete the old rows?")], CTX)
        self.assertEqual(d["irreversible"], "deletion")
        [plain] = pushback.admit([item()], CTX)
        self.assertTrue(plain["reversible"])

    def test_exported_surface_needs_consumers(self):
        it = item(question="Rename the API field?")
        [a] = pushback.admit([it], CTX)
        self.assertTrue(a["reversible"])
        [b] = pushback.admit([it], dict(CTX, external_consumers=True))
        self.assertEqual(b["irreversible"], "exported_surface")


if __name__ == "__main__":
    unittest.main()
