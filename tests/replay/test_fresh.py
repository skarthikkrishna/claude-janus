"""P1-16 replay: a deleted base ref refuses the order with UNVERIFIED; a moved base
changes the stamp; fresh() makes no network call."""
import os
import time
import unittest
from unittest import mock

from janus import fetch, fresh, gitx, ledger, machine, paths, store, workspace
from support.replay import PayloadBuilder, Replay, Workspace, git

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
        ws = workspace.commit(self.home)
        # binding starts a background fetch (16.1) that would race these tests' own
        # ref changes ("cannot lock ref", spec 13.5); fresh() is what is under test
        ws["repos"][0]["fetch"]["enabled"] = False
        from janus import store
        store.write_json(self.home.workspace_json, "workspace", ws)
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                                       checks_approved=True, text="x"))
        self.L.transact(lambda st: machine.prepared(st, repo="app", ok=True))
        self.wt = self.home.worktree("fix", "app")
        gitx.worktree_add(self.app.checkout, self.wt, "feature/fix", "origin/main")
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.r.feed(self.b.user_prompt("/janus"))

    def st(self):
        return self.L.view().state

    def order(self):
        return self.r.feed(self.b.pre_tool("Bash", {"command": "janus order " + TOK, "description": "o"},
                                           agent=("a1111111111111111", "janus:builder")))

    def g(self, *a, cwd=None):
        return git(self.ws.env_git, cwd or self.app.checkout, *a)


class FreshTest(Base):
    def test_current_with_stamp(self):
        v = fresh.fresh(self.home, self.st())
        self.assertEqual(v.verdict, "CURRENT")
        s = v.stamp["app"]
        self.assertEqual(s["base"], gitx.rev(self.app.checkout, "refs/remotes/origin/main"))
        self.assertEqual(s["tree"], gitx.rev(self.wt, "HEAD^{tree}"))
        self.assertIsNone(s["fetched_at"])  # no janus fetch yet: reported, not a verdict

    def test_deleted_base_ref_refuses_the_order_with_unverified(self):
        self.g("update-ref", "-d", "refs/remotes/origin/main")
        self.assertEqual(fresh.fresh(self.home, self.st()).verdict, "UNVERIFIED")
        out = self.order()
        self.assertTrue(out.denied)
        self.assertIn("UNVERIFIED", out.stderr)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "fresh_unverified")
        self.assertEqual(st["orders"][TOK]["status"], "authorised")
        self.assertIn("fresh_verdict", [e["ev"] for e in self.L.events()])

    def test_moved_base_changes_the_stamp_but_does_not_refuse(self):
        v1 = fresh.fresh(self.home, self.st())
        other = self.ws.base / "other"
        git(self.ws.env_git, self.ws.base, "clone", "-q", str(self.app.remote), str(other))
        (other / "up.txt").write_text("up\n")
        git(self.ws.env_git, other, "add", "-A")
        git(self.ws.env_git, other, "commit", "-q", "-m", "up")
        git(self.ws.env_git, other, "push", "-q", "origin", "main")
        self.g("fetch", "-q", "origin")
        v2 = fresh.fresh(self.home, self.st())
        self.assertNotEqual(v1.stamp["app"]["base"], v2.stamp["app"]["base"])
        self.assertEqual(v1.stamp["app"]["tree"], v2.stamp["app"]["tree"])  # the work tree did not move
        self.assertIsNone(fresh.recheck(self.home, self.st(), v1.stamp))
        out = self.order()
        self.assertFalse(out.denied, out.stderr)
        released = [e["data"] for e in self.L.events() if e["ev"] == "order_released"][0]
        self.assertEqual(released["fresh"]["app"]["base"], v2.stamp["app"]["base"])

    def test_work_tree_change_fails_the_recheck(self):
        v = fresh.fresh(self.home, self.st())
        (self.wt / "README.md").write_text("hand edit\n")
        self.assertIn("work tree changed", fresh.recheck(self.home, self.st(), v.stamp))

    def test_fetch_age_in_the_stamp(self):
        t = time.time() - 120
        self.home.local("fetch").mkdir(parents=True, exist_ok=True)
        fetch._write_result(self.home, "app", {"last_ok": t, "finished": t, "started": t})
        self.assertEqual(fresh.fresh(self.home, self.st()).stamp["app"]["fetched_at"], t)

    def test_fresh_makes_no_network_call(self):
        self.g("remote", "set-url", "origin", "ssh://stall.invalid/app.git")
        self.g("config", "core.sshCommand", "sleep 30 #")
        calls = []
        real = gitx.run

        def spy(args, cwd, **kw):
            calls.append(list(args))
            return real(args, cwd, **kw)
        with mock.patch.object(gitx, "run", spy):
            t = time.monotonic()
            v = fresh.fresh(self.home, self.st())
        self.assertLess(time.monotonic() - t, 5)
        self.assertEqual(v.verdict, "CURRENT")
        net = {"fetch", "ls-remote", "pull", "push", "remote", "clone"}
        self.assertEqual([c for c in calls if net & set(c)], [])

    def test_no_snapshot_object_lands_in_the_repo(self):
        before = sorted(p.name for p in (self.app.checkout / ".git" / "objects").rglob("*") if p.is_file())
        (self.wt / "new.txt").write_text("brand new %d\n" % time.time_ns())
        fresh.fresh(self.home, self.st())
        after = sorted(p.name for p in (self.app.checkout / ".git" / "objects").rglob("*") if p.is_file())
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
