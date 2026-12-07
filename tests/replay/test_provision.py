"""P1-15 replay: the worktree is under the state home; the footprint holds; a
failing setup parks env_blocked."""
import json
import os
import sys
import unittest

from janus import checks, gitx, ledger, machine, paths, provision, workspace
from support.replay import Workspace, git

PY = sys.executable


class Base(unittest.TestCase):
    files = {"README.md": "# app\n", ".gitignore": ".env\nbuild/\n", "src/app.py": "x = 1\n"}

    def setUp(self):
        self.ws = Workspace(("app",), files=self.files)
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        self.saved = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
        os.environ.update(GIT_CONFIG_GLOBAL=self.env["GIT_CONFIG_GLOBAL"], GIT_CONFIG_NOSYSTEM="1")
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in self.saved.items()])
        self.app = self.ws.repos["app"]
        (self.app.checkout / ".env").write_text("TOKEN=local\n")
        self.home = paths.state_home("default", self.env)
        workspace.start_registration(self.home, [self.ws.base / "src"], network=False)
        workspace.commit(self.home)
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
                     test="import os,sys; sys.exit(0 if os.path.exists(%r) else 1)" % str(marker))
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
                L = ledger.Ledger(self.home.feature("f-%d" % len(why)), fold=machine.FOLD)
                L.transact(lambda st: machine.intake_small(st, feature_id="f9", slug="f-%d" % len(why),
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
