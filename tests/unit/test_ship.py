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


class SubjectPerRepoTest(unittest.TestCase):
    """Live P6-07 attempt 3: each consumer's commit reused the feature's first line,
    which described the provider's change. In a multi-repo feature each repo's subject
    comes from its own slices' titles in slices.json."""

    def home(self, slices):
        import json
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d, True)
        if slices is not None:
            (d / "slices.json").write_text(json.dumps(slices), encoding="utf-8")
        return SimpleNamespace(feature=lambda slug: SimpleNamespace(dir=d, slices=d / "slices.json"))

    SLICES = [{"n": 1, "repo": "lib", "title": "Rename greet to greeting in acme-lib"},
              {"n": 2, "repo": "app1", "title": "Call greeting in app1"},
              {"n": 3, "repo": "app2", "title": "Call greeting in app2"}]
    TEXT = "rename greet to greeting(name, punctuation) in lib, lib ships first"

    def st(self, repo):
        return {"slug": "f", "repo": repo, "text": self.TEXT,
                "slice_repo": {"1": "lib", "2": "app1", "3": "app2"}}

    def test_each_repo_gets_its_own_slice_titles(self):
        h = self.home(self.SLICES)
        self.assertEqual(ship.subject_text(h, self.st("app1")), "Call greeting in app1")
        self.assertEqual(ship.subject_text(h, self.st("app2")), "Call greeting in app2")
        self.assertEqual(ship.subject_text(h, self.st("lib")), "Rename greet to greeting in acme-lib")

    def test_two_slices_in_one_repo_are_joined(self):
        sl = self.SLICES + [{"n": 4, "repo": "app1", "title": "Update app1 docs"}]
        self.assertEqual(ship.subject_text(self.home(sl), self.st("app1")),
                         "Call greeting in app1; update app1 docs")

    def test_single_repo_and_fallbacks_keep_the_intake_text(self):
        st = dict(self.st("lib"), slice_repo={"1": "lib", "2": "lib"})
        self.assertEqual(ship.subject_text(self.home(self.SLICES), st), self.TEXT)  # one repo
        self.assertEqual(ship.subject_text(self.home(None), self.st("app1")), self.TEXT)  # no file
        untitled = [{"n": 1, "repo": "lib"}, {"n": 2, "repo": "app1"}]
        self.assertEqual(ship.subject_text(self.home(untitled), self.st("app1")), self.TEXT)
        self.assertEqual(ship.subject_text(self.home(self.SLICES), {"text": self.TEXT}), self.TEXT)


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
