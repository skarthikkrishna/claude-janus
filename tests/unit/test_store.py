"""P1-01: paths, hostos and store."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from janus import hostos, paths, store


class Tmp(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.tmp = Path(self._d.name)

    def tearDown(self):
        self._d.cleanup()


class PathsTest(Tmp):
    def test_root_from_env_and_default(self):
        env = {"JANUS_HOME": str(self.tmp / "jh")}
        self.assertEqual(paths.janus_root(env), paths.real(self.tmp / "jh"))
        with mock.patch.object(Path, "home", return_value=self.tmp):
            self.assertEqual(paths.janus_root({}), paths.real(self.tmp / ".janus"))

    def test_relative_janus_home_refused(self):
        with self.assertRaises(paths.PathRefused):
            paths.janus_root({"JANUS_HOME": "rel/dir"})

    def test_state_home_layout(self):
        home = paths.state_home("acme", {"JANUS_HOME": str(self.tmp)}, wsl=False)
        self.assertEqual(home.path, paths.real(self.tmp / "acme"))
        f = home.feature("retry-budget")
        self.assertEqual(f.ledger, home.path / "features/retry-budget/ledger.jsonl")
        self.assertTrue(home.contains(f.ledger_lock))
        self.assertTrue(paths.is_within(f.ledger_lock, home.local()))
        self.assertEqual(home.worktree("retry-budget", "billing-api"),
                         home.path / "wt/retry-budget/billing-api")

    def test_names_refused(self):
        home = paths.StateHome(self.tmp)
        for bad in ("..", "a/b", "A", "", "-x", "x" * 65):
            with self.assertRaises(paths.PathRefused, msg=bad):
                home.feature(bad)
        with self.assertRaises(paths.PathRefused):
            paths.check_session("../etc")

    def test_symlinked_paths_compare_equal(self):
        (self.tmp / "realdir").mkdir()
        (self.tmp / "link").symlink_to(self.tmp / "realdir")
        self.assertTrue(paths.same_path(self.tmp / "link", self.tmp / "realdir"))
        self.assertTrue(paths.is_within(self.tmp / "link" / "x", self.tmp / "realdir"))
        self.assertFalse(paths.is_within(self.tmp / "realdirx", self.tmp / "realdir"))

    def test_ignorecase_follows_git(self):
        a, b = self.tmp / "Repo", self.tmp / "repo"
        self.assertFalse(paths.same_path(a, b))
        self.assertTrue(paths.same_path(a, b, ignorecase=True))

    def test_windows_drive_refused_on_wsl(self):
        env = {"JANUS_HOME": "/mnt/c/Users/x/.janus"}
        with self.assertRaises(paths.PathRefused) as cm:
            paths.state_home("acme", env, wsl=True)
        self.assertIn("C:", str(cm.exception))
        paths.state_home("acme", env, wsl=False)  # not WSL: no opinion
        paths.state_home("acme", {"JANUS_HOME": "/mnt/data/j"}, wsl=True)  # not a drive

    def test_drive_mount_detection(self):
        self.assertEqual(hostos.windows_drive_mount("/mnt/d"), "d")
        self.assertEqual(hostos.windows_drive_mount("/mnt/D/x/y"), "d")
        self.assertIsNone(hostos.windows_drive_mount("/mnt/wsl/x"))
        self.assertIsNone(hostos.windows_drive_mount("/home/u/mnt/c"))

    def test_gitignore_written_only_for_git_state_home(self):
        plain = paths.StateHome(self.tmp / "plain").ensure()
        self.assertFalse(plain.gitignore.exists())
        (self.tmp / "tracked" / ".git").mkdir(parents=True)
        tracked = paths.StateHome(self.tmp / "tracked").ensure()
        self.assertEqual(tracked.gitignore.read_text().split(), ["wt/", "local/", "objects/"])

    def test_plugin_data_requires_env(self):
        with self.assertRaises(paths.PathRefused):
            paths.plugin_data({})
        pd = paths.plugin_data({"CLAUDE_PLUGIN_DATA": str(self.tmp)})
        self.assertEqual(pd.heartbeat("s1", "PreToolUse"),
                         paths.real(self.tmp) / "heartbeat/s1/pretooluse")


class StoreTest(Tmp):
    def test_atomic_json_round_trip_and_schema_stamp(self):
        p = self.tmp / "d" / "feature.json"
        store.write_json(p, "feature", {"id": "f1"})
        self.assertEqual(store.read_json(p, "feature"), {"id": "f1", "schema": 1})
        self.assertEqual([x.name for x in p.parent.iterdir()], ["feature.json"])

    def test_older_code_refuses_newer_data(self):
        p = self.tmp / "workspace.json"
        p.write_text(json.dumps({"schema": 99, "name": "acme"}))
        with self.assertRaises(store.SchemaTooNew) as cm:
            store.read_json(p, "workspace")
        self.assertIn("update the plugin", str(cm.exception))
        with self.assertRaises(store.SchemaTooNew):
            store.write_json(p, "workspace", {"name": "acme"})
        self.assertEqual(json.loads(p.read_text())["schema"], 99)  # untouched

    def test_missing_schema_refused(self):
        p = self.tmp / "x.json"
        p.write_text("{}")
        with self.assertRaises(store.SchemaMissing):
            store.read_json(p, "feature")

    def test_jsonl_ignores_partial_tail(self):
        p = self.tmp / "l.jsonl"
        store.append_jsonl(p, {"a": 1})
        store.append_jsonl(p, {"a": 2})
        with open(p, "ab") as f:
            f.write(b'{"a": 3')
        self.assertEqual(store.read_jsonl(p), [{"a": 1}, {"a": 2}])

    def test_noop_migration_runs_under_the_lock(self):
        p, lockp = self.tmp / "feature.json", self.tmp / "ledger.lock"
        p.write_text(json.dumps({"schema": 1, "id": "f1"}))
        seen = []

        def step(doc):
            seen.append(hostos.is_locked(lockp))
            return doc

        with mock.patch.dict(store.SCHEMAS, {"feature": 2}):
            self.assertEqual(store.migrate(p, "feature", lockp, migrations={1: step}), [2])
            self.assertEqual(store.migrate(p, "feature", lockp, migrations={1: step}), [])
        self.assertEqual(seen, [True])
        self.assertEqual(json.loads(p.read_text()), {"schema": 2, "id": "f1"})
        self.assertFalse(hostos.is_locked(lockp))

    def test_missing_migration_step_refuses(self):
        p = self.tmp / "feature.json"
        p.write_text(json.dumps({"schema": 1}))
        with mock.patch.dict(store.SCHEMAS, {"feature": 3}):
            with self.assertRaises(store.StoreError):
                store.migrate(p, "feature", self.tmp / "l", migrations={1: lambda d: d})
        self.assertEqual(json.loads(p.read_text())["schema"], 1)


class HostosTest(Tmp):
    def test_lock_excludes_other_process(self):
        lockp = self.tmp / "l"
        code = ("import sys; from janus import hostos\n"
                "try:\n  with hostos.lock(sys.argv[1], blocking=False): print('got')\n"
                "except hostos.LockBusy: print('busy')\n")
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
        with hostos.lock(lockp):
            out = subprocess.run([sys.executable, "-c", code, str(lockp)], env=env,
                                 capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "busy", out.stderr)
        with self.assertRaises(hostos.LockBusy):
            with hostos.lock(lockp):
                with hostos.lock(lockp, timeout=0.05):
                    pass

    def test_spawn_closes_stdin_and_kills_group_on_timeout(self):
        r = hostos.spawn([sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"],
                         timeout=10)
        self.assertEqual(r.stdout.strip(), b"''")
        t = time.monotonic()
        r = hostos.spawn(["sh", "-c", "sleep 30 & sleep 30"], timeout=0.3, grace=0.5)
        self.assertTrue(r.timed_out)
        self.assertLess(time.monotonic() - t, 5)

    def test_spawn_has_no_controlling_terminal(self):
        r = hostos.spawn(["sh", "-c", "( : </dev/tty ) 2>/dev/null && echo tty || echo none"], timeout=10)
        self.assertIn(b"none", r.stdout)

    def test_detach_returns_at_once(self):
        t = time.monotonic()
        pid = hostos.detach(["sleep", "2"])
        self.assertLess(time.monotonic() - t, 1)
        self.assertTrue(hostos.pid_alive(pid))
        os.kill(pid, 15)
        os.waitpid(pid, 0)

    def _fd_probe(self, force_fallback):
        """Detach a child that reports whether an inheritable descriptor reached it."""
        import sys
        from unittest import mock
        f = open(self.tmp / "held", "w")
        self.addCleanup(f.close)
        fd = f.fileno()
        os.set_inheritable(fd, True)
        out = self.tmp / ("probe-%s" % force_fallback)
        code = ("import os\ntry:\n os.fstat(%d); r = 'open'\nexcept OSError:\n r = 'closed'\n"
                "open(%r, 'w').write(r)" % (fd, str(out)))
        argv = [sys.executable, "-c", code]
        if force_fallback:
            with mock.patch("os.posix_spawn", side_effect=NotImplementedError("setsid")):
                pid = hostos.detach(argv)
        else:
            pid = hostos.detach(argv)
        os.waitpid(pid, 0)
        return out.read_text()

    def test_detached_child_gets_no_inherited_descriptor(self):
        self.assertEqual(self._fd_probe(False), "closed")

    def test_fork_fallback_detaches_and_closes_descriptors(self):
        self.assertEqual(self._fd_probe(True), "closed")

    def test_fork_fallback_reports_exec_failure(self):
        from unittest import mock
        missing = str(self.tmp / "no-such-program")
        open(missing, "w").close()  # exists, not executable: execve fails with EACCES
        with mock.patch("os.posix_spawn", side_effect=NotImplementedError("setsid")):
            with self.assertRaises(OSError):
                hostos.detach([missing])

    def test_argv_must_be_a_list(self):
        with self.assertRaises(TypeError):
            hostos.spawn("echo hi", timeout=1)


if __name__ == "__main__":
    unittest.main()
