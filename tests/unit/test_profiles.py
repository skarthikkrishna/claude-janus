"""P2-09: profiles captured at first spawn; an unknown model gives a stub and a
doctor warning; presets wired into the tables (prototype skips challenge and
judge; strict adds the judge on the S path)."""
import tempfile
import unittest
from pathlib import Path

from janus import doctor, machine, paths, profiles, store


class Profiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = paths.StateHome(self.root / "default")
        store.write_json(self.home.workspace_json, "workspace", {"schema": 1, "repos": []})

    def test_role_profile_captured_once(self):
        prof, effort = profiles.capture_role(self.home, "builder")
        self.assertEqual((prof["model"], effort), ("claude-haiku-5-5", "low"))
        self.assertFalse(prof["unpriced"])
        self.assertEqual(prof["step"]["above_prompt_tokens"], 100000)
        prof2 = profiles.capture(self.home, "haiku")
        self.assertEqual(prof2["captured_at"], prof["captured_at"])
        self.assertFalse(profiles.calibrated(prof, "builder", "low"))
        profiles.record_calibration(self.home, "haiku", "builder", "low", {"passed": True, "score": "9/10"})
        self.assertTrue(profiles.calibrated(profiles.capture(self.home, "haiku"), "builder", "low"))

    def test_unknown_model_stub_and_doctor_warning(self):
        prof = profiles.capture(self.home, "acme-model-1")
        self.assertTrue(prof["unpriced"])
        self.assertEqual(prof["calibration"], {})
        status, text = doctor.check_profiles({"JANUS_HOME": str(self.root)})
        self.assertEqual(status, doctor.WARN)
        self.assertIn("acme-model-1", text)


class Presets(unittest.TestCase):
    def test_rows(self):
        self.assertEqual(machine.preset({"preset": "prototype"}),
                         {"s_judge": False, "judge": False, "challenge": False, "unrequested": False})
        self.assertTrue(machine.preset({"preset": "strict"})["s_judge"])
        self.assertFalse(machine.preset({"preset": "standard"})["s_judge"])
        self.assertTrue(machine.preset({"preset": "standard"})["challenge"])

    def test_prototype_and_standard_skip_the_judge_strict_adds_it(self):
        for name, judge in (("prototype", False), ("standard", False), ("strict", True)):
            st = machine.FOLD.initial()
            for e in machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                          checks_approved=True, preset=name):
                st = machine.apply(st, e)
            for e in machine.prepared(st, repo="app", ok=True):
                st = machine.apply(st, e)
            for e in machine.release_order(st, st["authorised"], "ag"):
                st = machine.apply(st, e)
            for e in machine.order_done(st, "f1.s0.t01.b1", status="done", checks_green=True,
                                        reconciled=True, files=1, lines=2):
                st = machine.apply(st, e)
            self.assertEqual(st["stage"], "build" if judge else "diff_review", name)


if __name__ == "__main__":
    unittest.main()
