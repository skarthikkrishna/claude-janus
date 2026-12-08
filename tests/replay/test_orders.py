"""P1-10 replay: wrong token denied; a second agent on the same token denied; no
hook, no order file; a work tree on the default branch refuses the release and
parks default_branch."""
import io
import os
import subprocess
import unittest

from janus import cli, gitx, ledger, machine, orders, paths, session, workspace
from support.replay import ROOT, PayloadBuilder, Replay, Workspace, git

BUILDER = "janus:builder"
TOK = "f1.s0.t01.b1"


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        self.saved = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
        os.environ.update(GIT_CONFIG_GLOBAL=self.env["GIT_CONFIG_GLOBAL"], GIT_CONFIG_NOSYSTEM="1")
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in self.saved.items()])
        self.app = self.ws.repos["app"]
        self.home = paths.state_home("default", self.env)
        workspace.start_registration(self.home, [self.ws.base / "src"], network=False)
        workspace.commit(self.home)
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(
            st, feature_id="f1", slug="fix", repo="app", checks_approved=True,
            text="make greet() return 'hello'"))
        self.L.transact(lambda st: machine.prepared(st, repo="app", ok=True))
        self.wt = self.home.worktree("fix", "app")
        gitx.worktree_add(self.app.checkout, self.wt, "feature/fix", "origin/main")
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.r.feed(self.b.user_prompt("/janus"))
        self.before = self.ws.inventory()

    def order(self, tok=TOK, agent=("a1111111111111111", BUILDER)):
        return self.r.feed(self.b.pre_tool("Bash", {"command": "janus order " + tok,
                                                    "description": "fetch my order"}, agent=agent))

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        return cli.main(list(argv), environ=self.env, out=out, err=err), out.getvalue(), err.getvalue()

    def evs(self):
        return [e["ev"] for e in self.L.events()]


class ReleaseTest(Base):
    def test_release_compiles_and_the_cli_prints_it(self):
        out = self.order()
        self.assertFalse(out.denied, out.stderr)
        code, text, _ = self.cli("order", TOK)
        self.assertEqual(code, 0)
        self.assertIn("ROLE builder   TASK f1.s0.t01   ATTEMPT 1", text)
        self.assertIn("EVERY SHELL COMMAND STARTS: cd '%s' &&" % self.wt, text)
        self.assertIn("DO: make greet() return 'hello'", text)
        self.assertEqual(orders.order_file(self.home, TOK).read_text(), text)
        self.assertTrue(orders.draft_dir(self.home, TOK).is_dir())
        st = self.L.view().state
        self.assertEqual(st["orders"][TOK]["agent"], "a1111111111111111")
        self.assertEqual(self.ws.violations(self.before), [])

    def test_wrong_token_denied(self):
        for tok in ("f1.s0.t01.b2", "f9.s0.t01.b1", "garbage"):
            out = self.order(tok)
            self.assertTrue(out.denied, tok)
            self.assertIn("Stop now.", out.stderr)
        self.assertEqual(self.evs().count("order_refused"), 3)
        self.assertNotIn("order_released", self.evs())

    def test_second_agent_on_the_same_token_denied(self):
        self.assertFalse(self.order().denied)
        out = self.order(agent=("a2222222222222222", BUILDER))
        self.assertTrue(out.denied)
        self.assertIn("already released", out.stderr)
        self.assertEqual(machine.live_orders(self.L.view().state), [TOK])

    def test_main_thread_and_wrong_role_denied(self):
        out = self.r.feed(self.b.pre_tool("Bash", {"command": "janus order " + TOK,
                                                   "description": "x"}))
        self.assertIn("only a janus role agent", out.stderr)
        out = self.order(agent=("a3333333333333333", "general-purpose"))
        self.assertTrue(out.denied)
        self.assertIn("may not take a builder order", out.stderr)

    def test_no_hook_no_order_file(self):
        # the agent's Bash ran without the hook: nothing compiled, nothing to print
        code, text, err = self.cli("order", TOK)
        self.assertEqual((code, text), (cli.EXIT_HOOKS, ""))
        self.assertFalse(orders.order_file(self.home, TOK).exists())
        self.assertNotIn("order_released", self.evs())

    def test_cli_through_the_shell_prints_the_released_order(self):
        self.assertFalse(self.order().denied)
        r = subprocess.run([str(ROOT / "bin" / "janus"), "order", TOK], env=self.env,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("ROLE builder"))


class DefaultBranchTest(Base):
    def test_work_tree_on_the_default_branch_refuses_and_parks(self):
        git(self.ws.env_git, self.app.checkout, "switch", "-q", "-c", "operator-elsewhere")
        git(self.ws.env_git, self.wt, "switch", "-q", "main")
        out = self.order()
        self.assertTrue(out.denied)
        self.assertIn("default branch main", out.stderr)
        st = self.L.view().state
        self.assertEqual(st["park"], {"reason": "default_branch", "stage": "build"})
        self.assertEqual(st["orders"][TOK]["status"], "authorised")
        self.assertFalse(orders.order_file(self.home, TOK).exists())

    def test_detached_head_refuses(self):
        git(self.ws.env_git, self.wt, "switch", "-q", "--detach")
        out = self.order()
        self.assertTrue(out.denied)
        self.assertIn("detached", out.stderr)
        self.assertEqual(self.L.view().state["park"]["reason"], "default_branch")

    def test_missing_worktree_parks(self):
        gitx.worktree_remove(self.app.checkout, self.wt, force=True)
        out = self.order()
        self.assertTrue(out.denied)
        self.assertIn("does not exist", out.stderr)
        self.assertEqual(self.L.view().state["park"]["reason"], "worktree_missing")


class CompileTest(Base):
    def test_over_budget_fails_and_never_truncates(self):
        self.L.transact(lambda st: [])
        st = dict(self.L.view().state, text="x" * 7000)
        with self.assertRaises(orders.OrderRefused) as cm:
            orders.compile_order(self.home, st, TOK, self.wt)
        self.assertIn("nothing is truncated", str(cm.exception))

    def test_tokens(self):
        self.assertEqual(orders.parse_token("f3.s1.t04.b2")["role"], "builder")
        self.assertEqual(orders.parse_token("f3.s1.t04.j1")["attempt"], 1)
        with self.assertRaises(orders.OrderRefused):
            orders.parse_token("f3.s1.t04.x2")


if __name__ == "__main__":
    unittest.main()
