"""P1-08b: the fetcher, against a local bare remote (never the network)."""
import http.server
import json
import os
import signal
import threading
import time
import unittest

from janus import fetch, gitx, ledger, machine, paths, store
from support.replay import PayloadBuilder, Replay, Workspace, git


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.app = self.ws.repos["app"]
        self.env = self.ws.env()
        self.saved = {k: os.environ.get(k) for k in
                      ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "GIT_ASKPASS", "SSH_ASKPASS",
                       "JANUS_HOME")}
        os.environ.update(GIT_CONFIG_GLOBAL=self.env["GIT_CONFIG_GLOBAL"], GIT_CONFIG_NOSYSTEM="1",
                          JANUS_HOME=self.env["JANUS_HOME"])
        self.addCleanup(self.restore_env)
        self.home = paths.state_home("default", self.env).ensure()
        self.register()
        self.spec = fetch.repo_specs(self.home)["app"]
        self.addCleanup(self.kill_fetchers)

    def restore_env(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def kill_fetchers(self):
        pid = fetch.read_result(self.home, "app").get("pid")
        if pid and pid != os.getpid():
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    def register(self, **fetch_cfg):
        store.write_json(self.home.workspace_json, "workspace", {
            "name": "default", "fetch": dict(fetch.DEFAULTS, **fetch_cfg),
            "repos": [{"id": "app", "remote_name": "origin", "default_branch": "main",
                       "fetch": {"enabled": True}}]})
        store.write_json(self.home.workspace_local_json, "workspace_local",
                         {"repos": {"app": {"path": str(self.app.checkout)}}})

    def g(self, *args, cwd=None):
        return git(self.ws.env_git, cwd or self.app.checkout, *args)

    def upstream_commit(self, tag=None, branch=None):
        other = self.ws.base / "other"
        if not other.exists():
            git(self.ws.env_git, self.ws.base, "clone", "-q", str(self.app.remote), str(other))
        (other / "up.txt").write_text("upstream %d\n" % time.time_ns())
        git(self.ws.env_git, other, "add", "-A")
        git(self.ws.env_git, other, "commit", "-q", "-m", "upstream")
        git(self.ws.env_git, other, "push", "-q", "origin", "main")
        if tag:
            git(self.ws.env_git, other, "tag", tag)
            git(self.ws.env_git, other, "push", "-q", "origin", tag)
        if branch:
            git(self.ws.env_git, other, "push", "-q", "origin", "main:" + branch)
        return git(self.ws.env_git, other, "rev-parse", "HEAD").strip()

    def stall_remote(self):
        self.g("remote", "set-url", "origin", "ssh://stall.invalid/app.git")
        self.g("config", "core.sshCommand", "sleep 30 #")

    def wait_finished(self, cap=10):
        t = time.time()
        while time.time() - t < cap:
            r = fetch.read_result(self.home, "app")
            if r.get("finished"):
                return r
            time.sleep(0.05)
        self.fail("fetch did not finish")


class CommandTest(Base):
    def test_exactly_one_ref_moves_even_with_a_remapping_refspec(self):
        self.g("config", "--add", "remote.origin.fetch", "+refs/heads/main:refs/remotes/mirror/main")
        before = self.ws.inventory()
        fetch_head = (self.app.checkout / ".git" / "FETCH_HEAD").read_bytes()  # from setup
        new = self.upstream_commit(tag="v1", branch="side")
        r = fetch.run_fetch(self.home, self.spec, time.time())
        self.assertEqual(r["exit"], 0, r)
        self.assertEqual(r["new"], new)
        self.assertNotEqual(r["old"], new)
        self.assertEqual(self.ws.violations(before), [])
        refs = self.ws.inventory()["app"]["refs"]
        self.assertEqual(refs["refs/remotes/origin/main"], new)
        for absent in ("refs/remotes/mirror/main", "refs/tags/v1", "refs/remotes/origin/side"):
            self.assertNotIn(absent, refs)
        self.assertEqual((self.app.checkout / ".git" / "FETCH_HEAD").read_bytes(), fetch_head)

    def test_password_remote_fails_fast_without_asking(self):
        marker = self.ws.base / "asked"
        askpass = self.ws.base / "askpass.sh"
        askpass.write_text("#!/bin/sh\ntouch '%s'\necho secret\n" % marker)
        askpass.chmod(0o755)
        os.environ.update(GIT_ASKPASS=str(askpass), SSH_ASKPASS=str(askpass))

        class Auth(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="x"')
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Auth)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.g("remote", "set-url", "origin", "http://127.0.0.1:%d/app.git" % srv.server_port)
        t = time.monotonic()
        r = fetch.run_fetch(self.home, self.spec, time.time(), timeout_s=10)
        self.assertLess(time.monotonic() - t, 8)
        self.assertNotEqual(r["exit"], 0)
        self.assertTrue(r["err"])
        self.assertFalse(marker.exists(), "an askpass helper was run")
        self.assertIsNone(r.get("last_ok"))

    def test_stalled_remote_is_killed_at_the_time_box(self):
        self.stall_remote()
        t = time.monotonic()
        r = fetch.run_fetch(self.home, self.spec, time.time(), timeout_s=1)
        self.assertLess(time.monotonic() - t, 8)
        self.assertEqual(r["exit"], 124)


class StartTest(Base):
    def test_two_starters_run_one_fetch(self):
        self.upstream_commit()
        got = []
        threads = [threading.Thread(target=lambda: got.append(
            fetch.start(self.home, "default", self.spec, force=True, environ=self.env)))
            for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sum(1 for g in got if g), 1)
        r = self.wait_finished()
        time.sleep(0.5)
        self.assertEqual(fetch.read_result(self.home, "app")["runs"], 1)
        self.assertEqual(r["exit"], 0, r)

    def test_rate_limit(self):
        self.assertIsNotNone(fetch.start(self.home, "default", self.spec, environ=self.env))
        self.wait_finished()
        self.assertIsNone(fetch.start(self.home, "default", self.spec, environ=self.env))
        self.assertIsNotNone(fetch.start(self.home, "default", self.spec, force=True,
                                         environ=self.env))
        self.wait_finished()

    def test_disabled_repo_never_fetches(self):
        spec = fetch.RepoSpec("app", str(self.app.checkout), "origin", "main", enabled=False)
        self.assertIsNone(fetch.start(self.home, "default", spec, force=True, environ=self.env))

    def test_hook_that_starts_a_stalled_fetch_returns_fast(self):
        self.register(timeout_s=5)
        self.stall_remote()
        L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                                   checks_approved=True))
        r = Replay(self.ws)
        b = PayloadBuilder(self.app.checkout)
        r.feed(b.session_start())  # warm caches the way a live session would have
        t = time.monotonic()
        out = r.feed(b.user_prompt("/janus"))
        elapsed = time.monotonic() - t
        self.assertEqual(out.exit, 0, out.stderr)
        deadline = time.time() + 5
        while not fetch.read_result(self.home, "app").get("pid") and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(fetch.read_result(self.home, "app").get("pid"), "no fetch was started")
        self.assertIsNone(fetch.read_result(self.home, "app").get("finished"))
        print("\n[bind with stalled fetch: %.0f ms] " % (elapsed * 1000), end="")
        self.assertLess(elapsed, 0.2)


class WhenTest(Base):
    """13.5 'when': a plan or intake card issued, or an order authorised, starts fetches
    for the feature's repos and graph neighbours (rate-limited); other events do not."""

    def setUp(self):
        super().setUp()
        self.calls = []
        real = fetch.start_all
        fetch.start_all = lambda home, ws, repos, environ=None: self.calls.append((ws, list(repos)))
        self.addCleanup(setattr, fetch, "start_all", real)
        ledger.observe(fetch.on_appended)

    def test_plan_card_and_authorised_order_start_fetches(self):
        L = machine.feature_ledger(self.home, "f-one")
        L.transact(lambda s: [ledger.event("feature_created", {
            "id": "f1", "slug": "f-one", "size": "feature", "repo": "app"})])
        self.assertEqual(self.calls, [])
        L.transact(lambda s: [ledger.event("card_issued", {
            "gate": "plan", "epoch": 1, "kind": "plan", "labels": ["Approve"]})])
        self.assertEqual(self.calls, [("default", ["app"])])
        L.transact(lambda s: [ledger.event("order_authorised", {
            "token": "f1.s1.t01.b1", "kind": "builder"})])
        self.assertEqual(len(self.calls), 2)
        L.transact(lambda s: [ledger.event("card_issued", {
            "gate": "diff", "epoch": 1, "kind": "diff", "labels": ["Approve"]})])
        self.assertEqual(len(self.calls), 2, "a diff card is not a fetch moment")

    def test_intake_card_on_the_workspace_ledger_fetches_every_repo(self):
        L = machine.workspace_ledger(self.home)
        L.transact(lambda s: [ledger.event("card_issued", {
            "gate": "intake", "epoch": 1, "kind": "intake", "labels": ["Small fix"]})])
        self.assertEqual(self.calls, [("default", ["app"])])

    def test_a_failing_observer_never_breaks_the_append(self):
        fetch.start_all = lambda *a, **k: 1 / 0
        L = machine.feature_ledger(self.home, "f-two")
        out = L.transact(lambda s: [ledger.event("card_issued", {
            "gate": "plan", "epoch": 1, "kind": "plan", "labels": ["Approve"]})])
        self.assertEqual(len(out), 1)


class WaitTest(Base):
    def test_wait_point_sees_a_fresh_fetch(self):
        new = self.upstream_commit()
        res = fetch.wait(self.home, "default", [self.spec], environ=self.env)["app"]
        self.assertEqual(res["new"], new)
        self.assertEqual(fetch.verdict(res, max_age_s=86400)[0], "fresh")

    def test_wait_point_caps_at_its_limit_and_reports_stale(self):
        self.stall_remote()
        t = time.monotonic()
        res = fetch.wait(self.home, "default", [self.spec], cap=1.0, environ=self.env)["app"]
        self.assertLess(time.monotonic() - t, 2.5)
        state, age = fetch.verdict(res, max_age_s=86400)
        self.assertEqual((state, age), ("stale", None))

    def test_verdicts(self):
        now = 10_000.0
        self.assertEqual(fetch.verdict({"last_ok": now - 100}, max_age_s=86400, now=now),
                         ("fresh", 100.0))
        self.assertEqual(fetch.verdict({"last_ok": now - 90000}, max_age_s=86400, now=now)[0],
                         "stale")
        # `Released`: only a fetch finished after the answer counts
        self.assertEqual(fetch.verdict({"last_ok": now - 5}, max_age_s=86400, now=now,
                                       finished_after=now - 1)[0], "stale")
        self.assertEqual(fetch.human_age(3 * 3600 + 5), "3h")
        self.assertEqual(fetch.human_age(None), "never")


if __name__ == "__main__":
    unittest.main()
