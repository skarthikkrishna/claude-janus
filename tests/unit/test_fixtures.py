"""P0-04: the baseline fixture set is complete and loads."""

import unittest

from support import fixtures


class FixtureSetTest(unittest.TestCase):
    def test_newest_set_has_every_headless_kind(self):
        self.assertEqual(fixtures.missing(fixtures.load(), fixtures.HEADLESS), [])

    def test_every_unlabelled_set_has_every_headless_kind(self):
        for name in fixtures.sets():
            if "-" not in name:
                with self.subTest(set=name):
                    self.assertEqual(fixtures.missing(fixtures.load(name), fixtures.HEADLESS), [])

    def test_current_has_every_required_kind(self):
        # interactive kinds come from the newest set that has them (P0-06)
        self.assertEqual(fixtures.missing(fixtures.current()), [])

    def test_current_prefers_the_newest_set_per_kind(self):
        cur, newest = fixtures.current(), fixtures.newest()
        new_kinds = {fixtures.kind(p) for p in fixtures.load()}
        for p in cur:
            if fixtures.kind(p) in new_kinds:
                self.assertEqual(p.set, newest, (p.scenario, p.event, p.n))
        self.assertTrue(any(p.set != newest for p in cur), "an interactive kind is filled in")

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

    def test_drift_between_sets_is_recorded(self):
        from support.replay import shape_diff
        names = sorted((n for n in fixtures.sets() if "-" not in n), key=fixtures.version_key)
        for old, new in zip(names, names[1:]):
            a, b = fixtures.load(old), fixtures.load(new)
            found = set()
            for p in b:
                refs = [q for q in a if fixtures.kind(q) == fixtures.kind(p)]
                if refs and not any(not shape_diff(q.data, p.data) for q in refs):
                    found |= set(min((shape_diff(q.data, p.data) for q in refs), key=len))
            with self.subTest(old=old, new=new):
                self.assertEqual(sorted(found), fixtures.KNOWN_DRIFT.get((old, new), []),
                                 "unrecorded payload drift: review it, then record it in "
                                 "fixtures.KNOWN_DRIFT")

    def test_filled_kinds_take_the_newest_envelope(self):
        newest = fixtures.newest()
        events = {(p.event, p.is_agent) for p in fixtures.load()}
        filled = [p for p in fixtures.current() if p.set != newest]
        self.assertTrue(any(p.data.get("tool_name") == "AskUserQuestion" for p in filled))
        for p in filled:
            if (p.event, p.is_agent) in events:  # an event the newest set has at all
                self.assertNotIn("scratchpad_dir", p.data, (p.set, p.scenario, p.event))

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
