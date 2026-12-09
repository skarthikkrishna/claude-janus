"""P1-14: checks. A slot with a shell metacharacter is rejected; a hung child is
killed and reported; a changed check does not run."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from janus import checks, ledger, machine, paths
from janus.checks import CheckError
from support.replay import PayloadBuilder, Replay, Workspace, register, use_git_env


class Tmp(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.tmp = Path(self._d.name)
        self.home = paths.StateHome(self.tmp / "home").ensure()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()

    def tearDown(self):
        self._d.cleanup()

    def approve(self, *cs):
        checks.stage(self.home, "app", list(cs))
        return checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))


class ProposeTest(Tmp):
    def test_package_json(self):
        (self.repo / "package.json").write_text(json.dumps(
            {"scripts": {"test": "jest", "lint": "eslint .", "build": "tsc"}}))
        got = {c["id"]: c["argv"] for c in checks.propose("app", self.repo)}
        self.assertEqual(got, {"test": ["npm", "test", "{slot}"], "lint": ["npm", "run", "lint"]})

    def test_jvm_and_python(self):
        (self.repo / "mvnw").write_text("")
        self.assertEqual(checks.propose("app", self.repo)[0]["argv"][0], "./mvnw")
        (self.repo / "mvnw").unlink()
        (self.repo / "pom.xml").write_text("<project/>")
        self.assertEqual(checks.propose("app", self.repo)[0]["argv"][0], "mvn")
        (self.repo / "pom.xml").unlink()
        (self.repo / "gradlew").write_text("")
        self.assertEqual(checks.propose("app", self.repo)[0]["argv"][0], "./gradlew")
        (self.repo / "gradlew").unlink()
        (self.repo / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = '-q'\n")
        self.assertEqual(checks.propose("app", self.repo)[0]["argv"][:3], ["python3", "-m", "pytest"])
        (self.repo / "pyproject.toml").write_text("[project]\nname = 'x'\n")
        self.assertEqual(checks.propose("app", self.repo), [])

    def test_nothing_found(self):
        self.assertEqual(checks.propose("app", self.repo), [])

    def ids(self):
        return {c["id"]: c["argv"] for c in checks.propose("app", self.repo)}

    def test_a_repos_own_quality_tools_are_proposed(self):
        """Only what the build files show is configured; nothing is installed."""
        (self.repo / "pom.xml").write_text(
            "<project><build><plugins><plugin><artifactId>maven-pmd-plugin</artifactId></plugin>"
            "<plugin><artifactId>maven-checkstyle-plugin</artifactId></plugin></plugins></build></project>")
        self.assertEqual(self.ids(), {
            "test": ["mvn", "-q", "test", "{slot}"], "duplication": ["mvn", "-q", "pmd:cpd-check"],
            "pmd": ["mvn", "-q", "pmd:check"], "checkstyle": ["mvn", "-q", "checkstyle:check"]})
        (self.repo / "pom.xml").unlink()
        (self.repo / "gradlew").write_text("")
        (self.repo / "build.gradle.kts").write_text(
            'plugins {\n    java\n    pmd\n    id("de.aaschmid.cpd") version "3.5"\n'
            '    id("com.github.spotbugs") version "6.0.0"\n}\n')
        self.assertEqual(self.ids(), {
            "test": ["./gradlew", "test", "{slot}"], "duplication": ["./gradlew", "cpdCheck"],
            "pmd": ["./gradlew", "pmdMain"], "spotbugs": ["./gradlew", "spotbugsMain"]})
        (self.repo / "gradlew").unlink()
        (self.repo / "build.gradle.kts").unlink()
        (self.repo / "package.json").write_text(json.dumps(
            {"scripts": {"test": "jest", "dupes": "jscpd src"}}))
        self.assertEqual(self.ids()["duplication"], ["npm", "run", "dupes"])
        (self.repo / "package.json").unlink()
        (self.repo / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n[tool.vulture]\npaths = ['src']\n")
        self.assertEqual(self.ids(), {"ruff": ["ruff", "check", "."], "unused": ["vulture"]})

    def test_sonar_is_named_and_not_run(self):
        self.assertEqual(checks.tool_notes(self.repo), [])
        (self.repo / "sonar-project.properties").write_text("sonar.projectKey=x\n")
        self.assertIn("janus does not run it", checks.tool_notes(self.repo)[0])
        self.assertNotIn("sonar", " ".join(self.ids()))

    def test_the_repos_own_duplication_check_replaces_the_built_in_scan(self):
        self.assertFalse(checks.has_duplication_check(self.home, "app"))
        self.approve(checks.make("app", "duplication", ["mvn", "-q", "pmd:cpd-check"]))
        self.assertTrue(checks.has_duplication_check(self.home, "app"))


class SlotTest(Tmp):
    def test_slot_with_a_shell_metacharacter_is_rejected(self):
        c = checks.make("app", "test", ["pytest", "-k", "{slot}"])
        for bad in ("a;b", "$(rm -rf ~)", "x y", "a|b", "`id`", "a&&b", "", "a>b"):
            with self.assertRaises(CheckError, msg=bad):
                checks.fill(c, [bad])
        self.assertEqual(checks.fill(c, ["BudgetTest"]), ["pytest", "-k", "BudgetTest"])
        self.assertEqual(checks.fill(c, ["tests/test_x.py::test_y"]),
                         ["pytest", "-k", "tests/test_x.py::test_y"])

    def test_unused_slots_dropped_and_surplus_refused(self):
        c = checks.make("app", "test", ["npm", "test", "{slot}"])
        self.assertEqual(checks.fill(c, []), ["npm", "test"])
        with self.assertRaises(CheckError):
            checks.fill(c, ["a", "b"])

    def test_definition_rules(self):
        for bad in (dict(cid="Bad Id", argv=["x"]), dict(cid="t", argv=[]),
                    dict(cid="t", argv=["{slot}"]), dict(cid="t", argv=["x"], timeout_s=9999)):
            with self.assertRaises(CheckError, msg=bad):
                checks.make("app", **bad)


class SetTest(Tmp):
    def test_set_check_splits_with_shlex(self):
        checks.stage_set(self.home, "app", "python3 -m pytest -k 'not slow'")
        c = checks.staged(self.home, "app")["checks"][0]
        self.assertEqual((c["id"], c["argv"]), ("test", ["python3", "-m", "pytest", "-k", "not slow"]))
        checks.stage_set(self.home, "app", "lint=npm run lint")
        self.assertEqual([c["id"] for c in checks.staged(self.home, "app")["checks"]], ["test", "lint"])
        with self.assertRaises(CheckError):
            checks.stage_set(self.home, "app", "pytest 'unclosed")


class ApproveAndRunTest(Tmp):
    def py(self, code):
        return [sys.executable, "-c", code]

    def test_approval_is_bound_to_the_shown_hash(self):
        checks.stage(self.home, "app", [checks.make("app", "test", ["true"])])
        shown = checks.proposal_hash(self.home, "app")
        checks.stage_set(self.home, "app", "false")  # changed after the card was shown
        with self.assertRaises(CheckError):
            checks.approve(self.home, "app", shown)
        self.assertFalse(checks.has_approved(self.home, "app"))

    def test_changed_check_does_not_run(self):
        self.approve(checks.make("app", "test", self.py("print('ok')")))
        p = checks.approved_path(self.home, "app")
        doc = json.loads(p.read_text())
        doc["checks"][0]["argv"] = ["sh", "-c", "echo pwned > %s" % (self.tmp / "pwned")]
        p.write_text(json.dumps(doc))
        with self.assertRaises(CheckError) as cm:
            checks.run(self.home, "app", "test", self.repo)
        self.assertIn("changed since it was approved", str(cm.exception))
        self.assertFalse((self.tmp / "pwned").exists())

    def test_unapproved_check_does_not_run(self):
        checks.stage(self.home, "app", [checks.make("app", "test", ["true"])])
        with self.assertRaises(CheckError):
            checks.run(self.home, "app", "test", self.repo)

    def test_run_records_evidence(self):
        self.approve(checks.make("app", "test", self.py("import sys; print('hi'); sys.exit(3)")))
        ev = checks.run(self.home, "app", "test", self.repo, tree="abc123")
        self.assertEqual((ev["exit"], ev["timed_out"], ev["tree"]), (3, False, "abc123"))
        self.assertEqual(len(ev["log_hash"]), 64)
        self.assertIn("hi", Path(ev["log"]).read_text())
        self.assertTrue(paths.is_within(ev["log"], self.home.local("logs")))
        self.assertIn("exited 3", checks.excerpt(ev))

    def test_checks_that_outlast_the_hook_stop_and_resume(self):
        """A check's box is cut to the hook's time left; one cut short is not hung, and
        the next run, given what passed as `skip`, starts with it."""
        self.approve(checks.make("app", "quick", self.py("print('ok')"), timeout_s=5),
                     checks.make("app", "slow", self.py("import time; time.sleep(9)"), timeout_s=30))
        L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        kw = dict(tree="t1", environ=dict(os.environ), phase="stop", token="fix.t01.a1")
        end = time.monotonic() + checks.GRACE_S + checks.MARGIN_S + 7  # six whole seconds of room
        reason, c, ev = checks.run_all(L, self.home, "app", self.repo, remaining=lambda: end - time.monotonic(), **kw)
        self.assertEqual((reason, c["id"], ev["timed_out"]), (checks.OUT_OF_TIME, "slow", True))
        reason, c, ev = checks.run_all(L, self.home, "app", self.repo, remaining=lambda: 1.0, **kw)
        self.assertEqual((reason, c["id"], ev), (checks.OUT_OF_TIME, "quick", None))  # nothing starts
        self.assertEqual(checks.run_all(L, self.home, "app", self.repo, skip={"quick"},
                                        remaining=lambda: 200.0, **kw), (None, None, None))

    def test_hung_child_is_killed_and_reported(self):
        self.approve(checks.make("app", "test", ["sh", "-c", "sleep 60 & sleep 60"], timeout_s=1))
        t = time.monotonic()
        ev = checks.run(self.home, "app", "test", self.repo)
        self.assertLess(time.monotonic() - t, 10)
        self.assertTrue(ev["timed_out"])
        self.assertIn("timed out", checks.excerpt(ev))

    def test_missing_program_and_log_cap(self):
        self.approve(checks.make("app", "test", ["no-such-program-xyz"]),
                     checks.make("app", "big", self.py("print('x' * (3 * 1024 * 1024))")))
        self.assertEqual(checks.run(self.home, "app", "test", self.repo)["exit"], 127)
        ev = checks.run(self.home, "app", "big", self.repo)
        self.assertTrue(ev["capped"])
        self.assertLessEqual(os.path.getsize(ev["log"]), checks.LOG_CAP + 100)
        self.assertLessEqual(len(checks.excerpt(ev)), 600)

    def test_runs_in_its_own_process_group_without_a_terminal(self):
        self.approve(checks.make("app", "test", self.py(
            "import os,sys; sys.exit(0 if os.getpgid(0) == os.getpid() else 1)")))
        self.assertEqual(checks.run(self.home, "app", "test", self.repo)["exit"], 0)


class SetupCardTest(unittest.TestCase):
    """Replay: the setup card shows the proposed checks; Approve approves exactly them."""

    def setUp(self):
        self.ws = Workspace(("app",), files={"package.json": json.dumps({"scripts": {"test": "jest"}}),
                                             "README.md": "# app\n"})
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        use_git_env(self, self.env)
        self.home = paths.state_home("default", self.env)
        register(self.home, self.ws)
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix",
                                                       repo="app", checks_approved=False))
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.ws.repos["app"].checkout)
        self.r.feed(self.b.user_prompt("/janus"))

    def ask_and_answer(self, value, between=None):
        tid = self.b.tool_use_id()
        q = {"questions": [{"question": "Go?", "header": "Go", "multiSelect": False,
                            "options": [{"label": "Yes", "description": ""},
                                        {"label": "No", "description": ""}]}]}
        out = self.r.feed(self.b.pre_tool("AskUserQuestion", q, tool_use_id=tid))
        card = out.updated_input
        if between:
            between()
        back = {"questions": card["questions"], "answers": {card["questions"][0]["question"]: value},
                "annotations": {}}
        self.r.feed(self.b.post_tool("AskUserQuestion", back, dict(back), tool_use_id=tid))
        return card

    def test_card_shows_the_proposal_and_approve_approves_it(self):
        card = self.ask_and_answer("Approve")
        self.assertIn("npm test   (a task may add test names)", card["questions"][0]["question"])
        self.assertNotIn("{slot}", card["questions"][0]["question"])
        self.assertEqual(self.L.view().state["stage"], "prepare")
        rec = checks.approved(self.home, "app")
        self.assertEqual([c["argv"] for c in rec["checks"]], [["npm", "test", "{slot}"]])
        self.assertEqual(rec["hashes"]["test"], checks.check_hash(rec["checks"][0]))

    def test_proposal_changed_while_shown_voids_and_approves_nothing(self):
        self.ask_and_answer("Approve", between=lambda: checks.stage_set(self.home, "app", "make test"))
        self.assertEqual(self.L.view().state["cards"]["setup"]["status"], "voided")
        self.assertEqual(self.L.view().state["stage"], "setup")
        self.assertFalse(checks.has_approved(self.home, "app"))


if __name__ == "__main__":
    unittest.main()
