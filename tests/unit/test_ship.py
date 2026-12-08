"""P1-21: the commit message is drafted in the repo's convention, from the base's log."""
import unittest

from janus import ship


class DraftTest(unittest.TestCase):
    def test_plain_lowercase_log(self):
        rows = [("initial", ""), ("tidy readme", "")]
        self.assertEqual(ship.draft(rows, "make greet say hello"), "make greet say hello\n")

    def test_capitalised_with_period_and_bodies(self):
        rows = [("Fix the parser.", "Long story."), ("Add a flag.", "Because.")]
        self.assertEqual(ship.draft(rows, "make greet say hello", "changed greet"),
                         "Make greet say hello.\n\nchanged greet\n")

    def test_conventional_commits(self):
        rows = [("fix(api): handle nulls", ""), ("feat: add retries", ""), ("chore: bump", "")]
        self.assertEqual(ship.draft(rows, "add a name argument"), "feat: add a name argument\n")
        self.assertEqual(ship.draft(rows, "greet says hello"), "fix: greet says hello\n")

    def test_long_subject_is_cut_at_a_word_and_no_log_capitalises(self):
        text = "word " * 30
        subject = ship.draft([], text).strip()
        self.assertLessEqual(len(subject), ship.SUBJECT_MAX)
        self.assertTrue(subject.startswith("Word word"))
        self.assertNotIn("\n", subject)


class TimeBoxTest(unittest.TestCase):
    def test_the_bash_hook_entry_covers_the_commit_time_box(self):
        import json
        from pathlib import Path
        from janus import hook
        doc = json.loads((Path(__file__).resolve().parents[2] / "hooks" / "hooks.json").read_text())
        bash = doc["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"]
        self.assertEqual(bash, ship.COMMIT_TIMEOUT_MAX + 60)  # spec 7.1
        self.assertEqual(hook.TIMEOUTS["PreToolUse:Bash"], bash)
        self.assertGreater(hook.deadline_for("PreToolUse", "Bash"),
                           ship.COMMIT_TIMEOUT_MAX + ship.KILL_GRACE_S + ship.MARGIN_S)


if __name__ == "__main__":
    unittest.main()
