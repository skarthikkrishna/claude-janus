"""P0-04: the baseline fixture set is complete and loads."""

import unittest

from support import fixtures


class FixtureSetTest(unittest.TestCase):
    def test_newest_set_has_every_required_kind(self):
        payloads = fixtures.load()
        self.assertEqual(fixtures.missing(payloads), [])

    def test_every_payload_names_its_event(self):
        for name in fixtures.sets():
            for p in fixtures.load(name):
                with self.subTest(set=name, scenario=p.scenario, event=p.event, n=p.n):
                    self.assertEqual(p.data.get("hook_event_name"), p.event)
                    self.assertIn("session_id", p.data)

    def test_baseline_payloads_carry_meta(self):
        for p in fixtures.load():
            self.assertIsNotNone(p.meta, "%s/%s-%d" % (p.scenario, p.event, p.n))

    def test_labelled_set_is_secondary(self):
        names = fixtures.sets()
        self.assertIn(fixtures.newest(), names)
        self.assertNotIn("-", fixtures.newest())
        labelled = [n for n in names if "-" in n]
        self.assertTrue(labelled, "planning set present")
        self.assertTrue(all(fixtures.load(n) for n in labelled))

    def test_no_identity_leaks(self):
        import getpass, os
        home = os.path.realpath(os.path.expanduser("~"))
        for f in fixtures.ROOT.rglob("*"):
            if f.is_file():
                text = f.read_text(errors="replace")
                self.assertNotIn(home, text, str(f))
                self.assertNotIn("/%s/" % getpass.getuser(), text, str(f))


if __name__ == "__main__":
    unittest.main()
