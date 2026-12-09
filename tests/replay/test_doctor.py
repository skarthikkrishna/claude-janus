"""P1-22: the remaining Phase 1 doctor checks (spec 18): git, permission mode,
footprint, fixtures. Each passes on a sound input and fails on one broken one."""
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import time

from janus import cli, doctor, footprint, hook, intake, paths, store, workspace
from support.replay import PayloadBuilder, Replay, Workspace, git, use_git_env


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        use_git_env(self, self.env)
        self.app = self.ws.repos["app"]
        self.home = paths.state_home("default", self.env)
        workspace.start_registration(self.home, [self.ws.base / "src"], network=False)
        # as the register card's answer does it, inside the hook (records the baseline)
        intake.on_register(self.env, self.home, {}, "Register these", {}, "s1")


class GitCheckTest(Base):
    def test_sound(self):
        status, text = doctor.check_git(self.env)
        self.assertEqual(status, doctor.OK, text)
        self.assertIn("1 registered repo", text)

    def test_old_git_fails(self):
        self.assertEqual(doctor.check_git(self.env, version=(2, 28, 0))[0], doctor.FAIL)
        self.assertEqual(doctor.git_version(lambda: "git version 2.29.1\n"), (2, 29, 1))

    def test_missing_repo_fails(self):
        shutil.rmtree(self.app.checkout / ".git")
        status, text = doctor.check_git(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("default/app: no repository", text)

    def test_changed_remote_fails(self):
        git(self.ws.env_git, self.app.checkout, "remote", "set-url", "origin",
            "https://example.invalid/other.git")
        status, text = doctor.check_git(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("remote origin is now example.invalid/other", text)


class StateAndConductorTest(Base):
    def feature(self):
        from janus import ledger, machine
        L = machine.feature_ledger(self.home, "fix")
        L.transact(lambda s: machine.intake_small(s, feature_id="f1", slug="fix", repo="app",
                                                  checks_approved=True))
        return L, ledger

    def test_state_schema(self):
        self.assertEqual(doctor.check_state_schema(self.env)[0], doctor.OK)
        L, _ = self.feature()
        self.assertEqual(doctor.check_state_schema(self.env)[0], doctor.OK)
        ws = json.loads(self.home.workspace_json.read_text())
        self.home.workspace_json.write_text(json.dumps(dict(ws, schema=99)))
        status, text = doctor.check_state_schema(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("newer than this janus supports", text)
        self.home.workspace_json.write_text(json.dumps(ws))
        with open(L.path, "a") as f:  # an event a newer janus wrote
            f.write(json.dumps({"seq": 99, "ts": "x", "ev": "noop", "code": "9.0.0",
                                "data": {}}) + "\n")
        status, text = doctor.check_state_schema(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("written by janus 9.0.0", text)

    def test_conductor(self):
        self.assertEqual(doctor.check_conductor(self.env)[0], doctor.OK)
        L, ledger = self.feature()
        L.transact(lambda s: ledger.event("value_set", {"field": "conductor_drift",
                                                        "value": "model x (conductor is y)"}))
        status, text = doctor.check_conductor(self.env)
        self.assertEqual(status, doctor.WARN)
        self.assertIn("default/fix: model x", text)


class HookErrorsTest(Base):
    def test_a_logged_error_in_the_last_day_warns(self):
        pd = Path(tempfile.mkdtemp())
        env = dict(self.env, CLAUDE_PLUGIN_DATA=str(pd))
        self.assertEqual(doctor.check_errors(env)[0], doctor.OK)
        (pd / "errors.log").write_text("2026-12-09 Stop\nTraceback (most recent call last):\n  x\n")
        status, text = doctor.check_errors(env)
        self.assertEqual(status, doctor.WARN)
        self.assertIn("last: Traceback", text)
        self.assertEqual(doctor.check_errors(env, now=time.time() + 2 * 86400)[0], doctor.OK)


class PermissionModeTest(Base):
    def bound(self, mode):
        b = PayloadBuilder(self.app.checkout, permission_mode=mode)
        Replay(self.ws).feed(b.user_prompt("/janus"))  # binds; the heartbeat carries the mode
        return b

    def test_no_session(self):
        self.assertEqual(doctor.check_permission_mode(self.env)[0], doctor.OK)

    def test_cleared_mode(self):
        self.bound("acceptEdits")
        status, text = doctor.check_permission_mode(self.env)
        self.assertEqual(status, doctor.OK, text)
        self.assertIn("acceptEdits", text)

    def test_plan_mode_fails(self):
        self.bound("plan")
        status, text = doctor.check_permission_mode(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("plan mode", text)

    def test_unprobed_mode_fails(self):
        b = self.bound("default")
        self.assertEqual(doctor.check_permission_mode(self.env)[0], doctor.OK)
        Replay(self.ws).feed(PayloadBuilder(self.app.checkout, session_id=b.session_id,
                                            permission_mode="somethingNew").stop())
        self.assertEqual(doctor.session_modes(self.env), {b.session_id: "somethingNew"})
        status, text = doctor.check_permission_mode(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("somethingNew", text)

    def test_heartbeat_without_mode_still_reads(self):
        hook.heartbeat(self.env, "s1", "Stop", "enter")
        self.assertEqual(len(doctor.heartbeats(self.env)), 1)


class FootprintTest(Base):
    def test_registration_records_the_baseline_before_any_janus_work(self):
        self.assertTrue(footprint.baseline_path(self.home, "app").exists())
        status, text = doctor.check_footprint(self.env)
        self.assertEqual(status, doctor.OK, text)

    def test_missing_baseline_is_reported_not_adopted(self):
        footprint.baseline_path(self.home, "app").unlink()
        (self.app.checkout / "scratch.txt").write_text("changed by someone\n")
        status, text = doctor.check_footprint(self.env)
        self.assertEqual(status, doctor.WARN)
        self.assertIn("no baseline for default/app", text)
        self.assertFalse(footprint.baseline_path(self.home, "app").exists())

    def test_allowed_changes_pass(self):
        git(self.ws.env_git, self.app.checkout, "branch", "feature/some-fix")
        self.assertEqual(doctor.check_footprint(self.env)[0], doctor.OK)

    def test_write_into_an_ignored_directory_fails(self):
        target = self.app.checkout / "build" / "out.log"  # ignored by the fixture repo
        self.assertTrue(target.exists())
        target.write_text("changed, and longer than before\n")
        status, text = doctor.check_footprint(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("path build/out.log changed", text)
        self.assertIn("For the operator", text)
        self.assertIn("in your own terminal", text)
        self.assertEqual(doctor.check_footprint(self.env, rebaseline=True)[0], doctor.OK)
        self.assertEqual(doctor.check_footprint(self.env)[0], doctor.OK)

    def test_ref_outside_the_pattern_fails(self):
        git(self.ws.env_git, self.app.checkout, "branch", "scratch")
        status, text = doctor.check_footprint(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("ref refs/heads/scratch created", text)

    def test_special_files_are_not_opened(self):
        fifo = self.app.checkout / "build" / "pipe"
        os.mkfifo(fifo)  # opening it for reading would hang the doctor
        status, text = doctor.check_footprint(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("path build/pipe added", text)
        self.assertTrue(footprint.inventory(self.app.checkout)["files"]["build/pipe"]
                        .startswith("special:"))

    def test_deadline_bounds_the_walk(self):
        with self.assertRaises(footprint.TimeUp):
            footprint.tree(self.app.checkout, exact=False, deadline=time.monotonic() - 1)
        status, text = doctor.check_footprint(self.env, budget_s=-1)
        self.assertEqual(status, doctor.WARN)
        self.assertIn("did not finish", text)

    def test_compact_baseline(self):
        deep = self.app.checkout / "build" / "pkg" / "lib"
        deep.mkdir(parents=True)
        for i in range(50):
            (deep / ("m%d.js" % i)).write_text("x\n")
        inv = footprint.inventory(self.app.checkout, exact=False)
        self.assertIn("build/pkg", inv["files"])  # one digest per group, not per file
        self.assertEqual([k for k in inv["files"] if k.startswith("build/pkg")], ["build/pkg"])

    def test_linked_work_tree_as_checkout(self):
        linked = self.ws.base / "linked"
        git(self.ws.env_git, self.app.checkout, "worktree", "add", "-q", str(linked), "-b", "side")
        self.assertTrue((linked / ".git").is_file())
        self.assertTrue(footprint.is_repo(linked))
        inv = footprint.inventory(linked, exact=False)
        self.assertNotIn(".git", inv["files"])
        self.assertTrue(inv["head"].startswith("ref: refs/heads/side"))

    def test_cli_rebaseline(self):
        out, err = io.StringIO(), io.StringIO()
        cli.main(["doctor", "--rebaseline"], environ=self.env, out=out, err=err)
        self.assertRegex(out.getvalue(), r"ok\s+Footprint\s+baseline recorded for default/app")


class FetchCheckTest(Base):
    def test_never_fetched_is_fine(self):
        self.assertEqual(doctor.check_fetch(self.env)[0], doctor.OK)

    def test_failed_fetch_fails_with_its_stderr_line(self):
        store.write_text(self.home.fetch_result("app"), json.dumps({
            "started": 1, "finished": 2, "exit": 128,
            "err": "fatal: could not read Username for 'https://example.invalid'"}))
        status, text = doctor.check_fetch(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("default/app: last fetch failed: fatal: could not read Username", text)

    def test_disabled_is_reported_not_failed(self):
        ws = store.read_json(self.home.workspace_json, "workspace")
        ws["repos"][0]["fetch"]["enabled"] = False
        store.write_json(self.home.workspace_json, "workspace", ws)
        status, text = doctor.check_fetch(self.env)
        self.assertEqual(status, doctor.OK)
        self.assertIn("fetch disabled", text)


class CommitHooksCheckTest(Base):
    def make_wt(self):
        wt = self.home.worktree("fix", "app")
        wt.parent.mkdir(parents=True, exist_ok=True)
        git(self.ws.env_git, self.app.checkout, "worktree", "add", "-q", str(wt), "-b",
            "feature/fix")
        return wt

    def test_no_hooks_path(self):
        self.make_wt()
        status, text = doctor.check_commit_hooks(self.env)
        self.assertEqual(status, doctor.OK, text)
        self.assertIn("1 work tree", text)

    def test_hooks_path_missing_in_a_work_tree_fails(self):
        wt = self.make_wt()
        git(self.ws.env_git, self.app.checkout, "config", "core.hooksPath", ".husky/_")
        status, text = doctor.check_commit_hooks(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("core.hooksPath .husky/_ does not exist", text)
        (wt / ".husky" / "_").mkdir(parents=True)
        self.assertEqual(doctor.check_commit_hooks(self.env)[0], doctor.OK)


class FixturesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_installed_version_present(self):
        status, text = doctor.check_fixtures("2.1.339")
        self.assertEqual(status, doctor.OK, text)

    def test_missing_version_fails(self):
        (self.tmp / "2.1.332" / "main-tools").mkdir(parents=True)
        (self.tmp / "2.1.332" / "main-tools" / "Stop-0.json").write_text("{}")
        status, text = doctor.check_fixtures("9.9.9", self.tmp)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("Claude Code 9.9.9 (have: 2.1.332)", text)

    def test_empty_set_fails(self):
        (self.tmp / "9.9.9" / "main-tools").mkdir(parents=True)
        (self.tmp / "9.9.9" / "main-tools" / "Stop-0.meta.json").write_text("{}")
        self.assertEqual(doctor.check_fixtures("9.9.9", self.tmp)[0], doctor.FAIL)

    def test_version_parse(self):
        self.assertEqual(doctor.claude_version(lambda: "2.1.339 (Claude Code)\n"), "2.1.339")
        self.assertIsNone(doctor.claude_version(lambda: "garbage"))


class NeverCreatesTheRootTest(unittest.TestCase):
    def test_doctor_creates_no_janus_root(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        env = {"JANUS_HOME": str(tmp / "janus"), "CLAUDE_CONFIG_DIR": str(tmp / "cfg"),
               "PATH": os.environ.get("PATH", "")}
        doctor.run(env, out=io.StringIO())
        doctor.run(env, out=io.StringIO(), rebaseline=True)
        self.assertFalse((tmp / "janus").exists())


if __name__ == "__main__":
    unittest.main()
