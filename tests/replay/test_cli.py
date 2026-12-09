"""P1-07: CLI skeleton, request-verb plumbing, refusal when hooks are not running."""
import io
import json
import os
import subprocess
import time
import unittest

from janus import cli, hook, ledger, machine, paths, requests, store
from janus.hook.decision import Decision
from support.replay import ROOT, PayloadBuilder, Replay, Workspace


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.ws.repos["app"].checkout)
        self.addCleanup(requests.HANDLERS.clear)

    def setup_feature(self):
        home = paths.state_home("default", self.env).ensure()
        store.write_json(home.workspace_json, "workspace", {"name": "default", "repos": []})
        L = ledger.Ledger(home.feature("fix"), fold=machine.FOLD)
        L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                                   checks_approved=False))
        self.r.feed(self.b.user_prompt("/janus"))  # binds and leaves a heartbeat
        return L

    def cli(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(list(argv), environ=env or self.env, out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def age_heartbeats(self, seconds):
        old = time.time() - seconds
        hb = self.ws.plugin_data / "heartbeat" / self.b.session_id
        for f in hb.iterdir():
            f.write_text("exit %.3f 1\n" % old)
            os.utime(f, (old, old))


class RefusalTest(Base):
    def test_dead_hooks_give_exit_3_and_doctor_still_runs(self):
        self.setup_feature()
        self.age_heartbeats(cli.HOOK_SILENCE_S + 60)
        for argv in (["status"], ["next", "fix"], ["card", "fix"], ["prepare", "fix"]):
            code, _, err = self.cli(*argv)
            self.assertEqual(code, cli.EXIT_HOOKS, argv)
            self.assertIn("hooks are not running", err)
        code, out, _ = self.cli("doctor")
        self.assertNotEqual(code, cli.EXIT_HOOKS)
        self.assertIn("Heartbeats", out)

    def test_no_bound_session_refuses_too(self):
        code, _, err = self.cli("status")
        self.assertEqual(code, cli.EXIT_HOOKS)
        self.assertIn("no session is bound", err)

    def test_through_the_shell_shim(self):
        self.setup_feature()
        self.age_heartbeats(cli.HOOK_SILENCE_S + 60)
        r = subprocess.run([str(ROOT / "bin" / "janus"), "status"], env=self.env,
                           capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(r.returncode, 3, r.stderr)
        r = subprocess.run([str(ROOT / "bin" / "janus"), "doctor"], env=self.env,
                           capture_output=True, text=True, timeout=30, check=False)
        self.assertIn(r.returncode, (0, 1), r.stderr)


class ReadOnlyVerbTest(Base):
    def test_status_next_card(self):
        self.setup_feature()
        code, out, _ = self.cli("status")
        self.assertEqual(code, 0)
        self.assertIn("fix (f1)  stage setup", out)
        self.assertIn("verbs:", out)
        code, out, _ = self.cli("next", "fix")
        self.assertEqual(out, "do: call AskUserQuestion (janus shows the setup card)\n")
        code, out, _ = self.cli("card", "fix")
        card = json.loads(out)
        self.assertEqual((card["gate"], card["labels"]), ("setup", ["Approve", "Not now"]))
        self.assertEqual(self.cli("next", "nope")[0], 1)

    def test_cli_writes_nothing(self):
        self.setup_feature()
        root = self.ws.janus_home

        def snapshot():
            return sorted((str(p), p.stat().st_mtime_ns) for p in root.rglob("*"))
        before = snapshot()
        for argv in (["status"], ["next", "fix"], ["card", "fix"], ["prepare", "fix"]):
            self.cli(*argv)
        self.assertEqual(snapshot(), before)


class RequestVerbTest(Base):
    def run_hook(self, command):
        p = self.b.pre_tool("Bash", {"command": command, "description": "janus"})
        return hook.run("PreToolUse", json.dumps(p), self.env)

    def test_hook_does_the_work_and_cli_prints_it(self):
        self.setup_feature()
        calls = []

        def prepare(payload, ctx, args):
            calls.append(args)
            return Decision(), "prepared %s\n" % args[0]
        requests.HANDLERS["prepare"] = prepare
        code, out, _ = self.run_hook("janus prepare fix")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "allow")
        self.assertEqual(calls, [["fix"]])
        self.assertEqual(self.cli("prepare", "fix"), (0, "prepared fix\n", ""))
        code, _, err = self.cli("prepare", "other")  # output is per request
        self.assertEqual(code, cli.EXIT_HOOKS)

    def test_refusal_is_a_deny_and_leaves_no_output(self):
        self.setup_feature()
        requests.HANDLERS["prepare"] = lambda p, c, a: (Decision.deny("janus: not now. Stop now."), "")
        code, _, err = self.run_hook("janus prepare fix")
        self.assertEqual(code, 2)
        self.assertEqual(self.cli("prepare", "fix")[0], cli.EXIT_HOOKS)

    def test_stale_output_is_not_printed(self):
        self.setup_feature()
        requests.write_out(self.env, "prepare", ["fix"], "old\n", now=time.time() - 500)
        code, out, err = self.cli("prepare", "fix")
        self.assertEqual((code, out), (cli.EXIT_HOOKS, ""))
        self.assertIn("500 s old", err)

    def test_unknown_or_unbound_request_denied_through_the_shim(self):
        out = self.r.feed(self.b.pre_tool("Bash", {"command": "janus prepare fix",
                                                   "description": "x"}))
        self.assertTrue(out.denied)
        self.assertIn("needs a bound session", out.stderr)
        self.setup_feature()
        out = self.r.feed(self.b.pre_tool("Bash", {"command": "janus restore fix p1",
                                                   "description": "x"}))
        self.assertTrue(out.denied)
        self.assertIn("no rollback point", out.stderr)  # restore exists since P2-12
        out = self.r.feed(self.b.pre_tool("Bash", {"command": "janus commit fix app",
                                                   "description": "x"}))
        self.assertTrue(out.denied)
        self.assertIn("commit refused", out.stderr)  # before ship prep

    def test_grammar(self):
        self.assertEqual(requests.parse("janus prepare fix"), ("prepare", ["fix"]))
        self.assertEqual(requests.parse("  janus order f1.s0.t01.b1 "), ("order", ["f1.s0.t01.b1"]))
        for bad in ("janus status", "janus prepare fix; rm -rf /", "janus prepare 'fix'",
                    "cd x && janus prepare fix", "janus", "janusx prepare a"):
            self.assertIsNone(requests.parse(bad), bad)


if __name__ == "__main__":
    unittest.main()
