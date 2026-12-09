"""P1-15 replay: the worktree is under the state home; the footprint holds; a
failing setup parks env_blocked."""
import os
import sys
import unittest

from janus import checks, gitx, ledger, machine, paths, provision
from support.replay import Workspace, git, register, use_git_env

PY = sys.executable


class Base(unittest.TestCase):
    files = {"README.md": "# app\n", ".gitignore": ".env\nbuild/\n", "src/app.py": "x = 1\n"}

    def setUp(self):
        self.ws = Workspace(("app",), files=self.files)
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        use_git_env(self, self.env)
        self.app = self.ws.repos["app"]
        (self.app.checkout / ".env").write_text("TOKEN=local\n")
        self.home = paths.state_home("default", self.env)
        register(self.home, self.ws)
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix",
                                                       repo="app", checks_approved=True))
        self.base = gitx.rev(self.app.checkout, "refs/remotes/origin/main")
        self.before = self.ws.inventory()

    def approve(self, setup=None, test="import sys; sys.exit(0)", copy=()):
        cs = []
        if setup is not None:
            cs.append(checks.make("app", "setup", [PY, "-c", setup]))
        cs.append(checks.make("app", "test", [PY, "-c", test]))
        checks.stage(self.home, "app", cs, list(copy))
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))

    def run_provision(self):
        return provision.provision(self.env, self.home, self.L, "app", self.base)

    def state(self):
        return self.L.view().state

    def evs(self, name):
        return [e["data"] for e in self.L.events() if e["ev"] == name]


class HappyPathTest(Base):
    def test_worktree_under_the_state_home_and_footprint_holds(self):
        self.approve(setup="open('built.txt','w').write('ok')", copy=[".env"])
        self.run_provision()
        wt = self.home.worktree("fix", "app")
        self.assertTrue(paths.is_within(wt, self.home.path))
        self.assertEqual(gitx.head_branch(wt), "feature/fix")
        self.assertEqual(gitx.rev(wt, "HEAD"), self.base)
        self.assertIsNone(gitx.config_get(self.app.checkout, "branch.feature/fix.remote"))
        self.assertEqual((wt / ".env").read_text(), "TOKEN=local\n")
        self.assertEqual((wt / "built.txt").read_text(), "ok")
        st = self.state()
        self.assertEqual((st["stage"], st["authorised"]), ("build", "f1.s0.t01.b1"))
        self.assertEqual([r["phase"] for r in st["checks_run"]], ["setup", "first"])
        self.assertEqual(st["bases"]["app"]["commit"], self.base)
        self.assertEqual(self.ws.violations(self.before), [])

    def test_no_setup_runs_the_first_check_only(self):
        self.approve()
        self.run_provision()
        self.assertEqual([r["id"] for r in self.state()["checks_run"]], ["test"])
        self.assertEqual(self.state()["stage"], "build")


class ProgressTest(Base):
    """`janus prepare` in timed steps: a step that does not fit in the hook's time left,
    or any step after PROGRESS_S, ends the call with a progress line; the next call
    goes on from there and runs nothing twice."""

    def test_with_time_enough_one_call_prepares(self):
        self.approve(setup="open('built.txt','w').write('ok')")
        clock = [400.0]                                     # the hook's time left, in seconds
        got = provision.provision(self.env, self.home, self.L, "app", self.base,
                                  remaining=lambda: clock[0])
        self.assertIsNone(got)                              # everything fitted
        self.assertEqual(self.state()["stage"], "build")

    def test_out_of_time_reports_progress_and_resumes(self):
        self.approve(setup="open('built.txt','w').write('ok')")
        left = iter([400.0, 1.0])                           # setup fits, the first check does not
        got = provision.provision(self.env, self.home, self.L, "app", self.base,
                                  remaining=lambda: next(left, 1.0))
        self.assertRegex(got, r"^janus: preparing app: done setup \d+s; still to do: test$")
        self.assertEqual(self.state()["stage"], "prepare")
        self.assertIsNone(provision.provision(self.env, self.home, self.L, "app", self.base,
                                              remaining=lambda: 400.0))
        self.assertEqual([r["id"] for r in self.state()["checks_run"]], ["setup", "test"])  # setup once
        self.assertEqual(self.state()["stage"], "build")

    def test_a_long_call_reports_back_after_progress_s_with_an_estimate(self):
        self.approve(setup="open('built.txt','w').write('ok')")
        steps = provision.Steps(self.L, "app", None)
        steps.run("setup", 0, lambda: None)
        steps.started -= provision.PROGRESS_S + 1           # as if the call had run that long
        self.L.transact(lambda s: ledger.event("check_run", {"repo": "app", "id": "test", "duration_s": 41.6}))
        with self.assertRaises(checks.OutOfTime):
            steps.run("test", 0, lambda: self.fail("not started"), "test")
        self.assertEqual(steps.text(), "janus: preparing app: done setup 0s; still to do: test "
                                       "(about 42s last time)")


class FailureTest(Base):
    def test_failing_setup_parks_env_blocked(self):
        self.approve(setup="import sys; print('npm ERR! missing token'); sys.exit(1)")
        self.run_provision()
        st = self.state()
        self.assertEqual(st["park"], {"reason": "env_blocked", "stage": "prepare"})
        card = st["cards"]["park"]
        self.assertEqual(card["labels"], ["Re-run setup", "Edit the recipe", "Abandon"])
        self.assertIn("npm ERR! missing token", card["detail"]["text"])
        self.assertEqual(self.ws.violations(self.before), [])

    def test_failing_first_check_parks_env_blocked(self):
        self.approve(test="import sys; sys.exit(2)")
        self.run_provision()
        self.assertEqual(self.state()["park"]["reason"], "env_blocked")
        self.assertIn("test failed", self.state()["cards"]["park"]["detail"]["text"])

    def test_resumed_run_does_not_repeat_a_passed_step(self):
        marker = self.ws.base / "fixed"
        self.approve(setup="open('s.txt','a').write('x')",
                     test=f"import os,sys; sys.exit(0 if os.path.exists({str(marker)!r}) else 1)")
        self.run_provision()
        self.assertEqual(self.state()["park"]["reason"], "env_blocked")
        L = self.L
        L.transact(lambda st: machine.show_card(st, "tu1"))
        L.transact(lambda st: machine.answer_card(st, "tu1", "Re-run setup"))
        marker.write_text("")
        self.run_provision()
        self.assertEqual(self.state()["stage"], "build")
        setup_runs = [r for r in self.state()["checks_run"] if r["id"] == "setup"]
        self.assertEqual(len(setup_runs), 1)
        self.assertEqual((self.home.worktree("fix", "app") / "s.txt").read_text(), "x")

    def test_recipe_copy_rules(self):
        for copy, why in (([".gitignore"], "not ignored"), (["../outside"], "relative path"),
                          (["missing.env"], "not a regular file")):
            with self.subTest(copy=copy):
                L = ledger.Ledger(self.home.feature(f"f-{len(why)}"), fold=machine.FOLD)
                L.transact(lambda st: machine.intake_small(st, feature_id="f9", slug=f"f-{len(why)}",
                                                          repo="app", checks_approved=True))
                self.approve(copy=copy)
                provision.provision(self.env, self.home, L, "app", self.base)
                st = L.view().state
                self.assertEqual(st["park"]["reason"], "env_blocked")
                self.assertIn(why, st["cards"]["park"]["detail"]["text"])

    def test_existing_branch_is_not_taken_over(self):
        git(self.ws.env_git, self.app.checkout, "branch", "feature/fix")
        self.approve()
        self.run_provision()
        self.assertIn("already exists", self.state()["cards"]["park"]["detail"]["text"])


class HooksPathTest(Base):
    def test_unresolved_hooks_path_withholds_commit(self):
        git(self.ws.env_git, self.app.checkout, "config", "core.hooksPath", ".husky/_")
        self.before = self.ws.inventory()
        self.approve()
        self.run_provision()
        self.assertEqual(self.state()["stage"], "build")
        held = [d for d in self.evs("value_set") if d["field"] == "commit_withheld"]
        self.assertEqual(len(held), 1)
        self.assertIn(".husky/_", held[0]["why"])

    def test_resolving_hooks_path_is_fine(self):
        git(self.ws.env_git, self.app.checkout, "config", "core.hooksPath", ".hooks")
        self.approve(setup="import os; os.makedirs('.hooks', exist_ok=True)")
        self.run_provision()  # the recipe's setup recreates the directory before the rule reads it
        self.assertEqual([d for d in self.evs("value_set") if d["field"] == "commit_withheld"], [])
        self.assertEqual(self.state()["stage"], "build")


class ProposeTest(unittest.TestCase):
    def test_recipe_from_lockfile_and_ignored_env(self):
        with Workspace(("app",), files={"package.json": "{}", "package-lock.json": "{}",
                                        ".gitignore": ".env\n", "README.md": "x"}) as ws:
            env = ws.env()
            old = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL",)}
            os.environ["GIT_CONFIG_GLOBAL"] = env["GIT_CONFIG_GLOBAL"]
            try:
                (ws.repos["app"].checkout / ".env").write_text("A=1\n")
                setup, copy = checks.propose_recipe("app", str(ws.repos["app"].checkout))
            finally:
                os.environ.pop("GIT_CONFIG_GLOBAL") if old["GIT_CONFIG_GLOBAL"] is None else \
                    os.environ.__setitem__("GIT_CONFIG_GLOBAL", old["GIT_CONFIG_GLOBAL"])
            self.assertEqual(setup["argv"], ["npm", "ci"])
            self.assertEqual(copy, [".env"])


if __name__ == "__main__":
    unittest.main()
