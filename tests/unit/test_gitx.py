"""P1-08: gitx on temp repos."""
import os
import time
import unittest
from pathlib import Path

from janus import gitx
from support.replay import Workspace, git


def objects_listing(repo_checkout):
    objdir = Path(repo_checkout) / ".git" / "objects"
    return sorted(str(p.relative_to(objdir)) for p in objdir.rglob("*") if p.is_file())


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.app = self.ws.repos["app"]
        self.c = self.app.checkout
        self.objdir = self.ws.base / "janus" / "w" / "objects" / "app"
        self.index = self.ws.base / "janus" / "w" / "local" / "snap" / "app.index"
        self.wt = self.ws.base / "janus" / "w" / "wt" / "fix" / "app"
        # run gitx with the workspace's isolated git config
        os.environ.update({k: v for k, v in self.ws.env_git.items() if k.startswith("GIT_CONFIG")})
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("GIT_CONFIG_GLOBAL",
                                                                     "GIT_CONFIG_NOSYSTEM")])

    def g(self, *args, cwd=None):
        return git(self.ws.env_git, cwd or self.c, *args)

    def snap(self, where=None):
        return gitx.snapshot(where or self.wt, self.objdir, self.index)


class ChildRulesTest(Base):
    def test_env_turns_prompting_off(self):
        env = gitx.child_env({"GIT_ASKPASS": "/x/askpass", "SSH_ASKPASS": "/x/a", "PATH": "/bin",
                              "GIT_INDEX_FILE": "/tmp/i"})
        self.assertNotIn("GIT_ASKPASS", env)
        self.assertNotIn("SSH_ASKPASS", env)
        self.assertNotIn("GIT_INDEX_FILE", env)
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["SSH_ASKPASS_REQUIRE"], "never")
        self.assertEqual(env["GCM_INTERACTIVE"], "never")
        self.assertEqual(env["GIT_SSH_COMMAND"], "ssh -o BatchMode=yes")
        self.assertNotIn("GIT_SSH_COMMAND", gitx.child_env({}, ssh_command_set=True))

    def test_child_reading_stdin_or_tty_fails_instead_of_hanging(self):
        (self.c / "README.md").write_text("changed\n")
        for editor in ("sh -c 'read x'", "sh -c 'read x </dev/tty'"):
            t = time.monotonic()
            with self.assertRaises(gitx.GitError) as cm:
                gitx.run(["commit", "-a"], self.c, extra_env={"GIT_EDITOR": editor}, timeout=20)
            self.assertNotIsInstance(cm.exception, gitx.GitTimeout)
            self.assertLess(time.monotonic() - t, 10)

    def test_timeout_kills_and_is_typed(self):
        t = time.monotonic()
        with self.assertRaises(gitx.GitTimeout):
            gitx.run(["-c", "alias.slow=!sleep 30", "slow"], self.c, timeout=0.5, grace=0.5)
        self.assertLess(time.monotonic() - t, 5)

    def test_typed_error_carries_stderr(self):
        with self.assertRaises(gitx.GitError) as cm:
            gitx.run(["rev-parse", "--verify", "nope"], self.c)
        self.assertEqual(cm.exception.exit, 128)
        self.assertIsNone(gitx.rev(self.c, "nope"))

    def test_small_reads(self):
        self.assertEqual(gitx.head_branch(self.c), "main")
        self.assertEqual(gitx.rev(self.c, "origin/main"), gitx.rev(self.c, "HEAD"))
        self.g("checkout", "-q", "--detach")
        self.assertIsNone(gitx.head_branch(self.c))


class WorktreeTest(Base):
    def test_add_from_remote_base_sets_no_upstream_and_remove(self):
        before = self.ws.inventory()
        gitx.worktree_add(self.c, self.wt, "feature/fix", "origin/main")
        self.assertEqual(gitx.head_branch(self.wt), "feature/fix")
        self.assertIsNone(gitx.config_get(self.c, "branch.feature/fix.remote"))
        self.assertEqual(self.ws.violations(before), [])
        gitx.worktree_remove(self.c, self.wt)
        self.assertFalse(self.wt.exists())


class SnapshotTest(Base):
    def setUp(self):
        super().setUp()
        gitx.worktree_add(self.c, self.wt, "feature/fix", "origin/main")

    def test_repository_object_store_gains_nothing(self):
        before = objects_listing(self.c)
        (self.wt / "src" / "new.py").write_text("x = %d\n" % time.time_ns())
        (self.wt / "README.md").write_text("changed %d\n" % time.time_ns())
        tree = self.snap()
        self.assertEqual(objects_listing(self.c), before)
        self.assertTrue(any(self.objdir.rglob("*")))
        names = dict((p, s) for s, p in gitx.diff_names(
            self.wt, self.objdir, self.index, gitx.rev(self.wt, "HEAD^{tree}"), tree))
        self.assertEqual(names, {"README.md": "M", "src/new.py": "A"})

    def test_snapshot_writes_nothing_into_the_work_tree_index(self):
        own = Path(gitx.git_path(self.wt, "index"))
        before = own.read_bytes()
        (self.wt / "README.md").write_text("changed\n")
        self.snap()
        self.assertEqual(own.read_bytes(), before)

    def test_assume_unchanged_and_skip_worktree_files_are_seen(self):
        base = self.snap()
        self.g("update-index", "--assume-unchanged", "README.md", cwd=self.wt)
        self.g("update-index", "--skip-worktree", "src/app.py", cwd=self.wt)
        (self.wt / "README.md").write_text("hidden change 1\n")
        (self.wt / "src" / "app.py").write_text("hidden change 2\n")
        self.assertEqual(self.g("status", "--porcelain", cwd=self.wt), "")  # git itself hides them
        names = {p for _, p in gitx.diff_names(self.wt, self.objdir, self.index, base, self.snap())}
        self.assertEqual(names, {"README.md", "src/app.py"})

    def test_unchanged_snapshot_is_stable_and_ignores_ignored(self):
        a = self.snap()
        (self.wt / "build").mkdir()
        (self.wt / "build" / "x.log").write_text("ignored\n")
        self.assertEqual(self.snap(), a)
        self.assertEqual(a, gitx.rev(self.wt, "HEAD^{tree}"))

    def test_rollback_restores_a_tree_exactly(self):
        (self.wt / "src" / "keep.py").write_text("keep\n")
        good = self.snap()
        (self.wt / "README.md").write_text("broken\n")
        (self.wt / "src" / "keep.py").unlink()
        (self.wt / "src" / "app.py").chmod(0o755)
        (self.wt / "junk" / "deep").mkdir(parents=True)
        (self.wt / "junk" / "deep" / "x.txt").write_text("junk\n")
        (self.wt / "build").mkdir()
        (self.wt / "build" / "out.log").write_text("ignored stays\n")
        self.assertNotEqual(self.snap(), good)
        gitx.rollback(self.wt, self.objdir, self.index, good)
        self.assertEqual(self.snap(), good)
        self.assertFalse((self.wt / "junk").exists())
        self.assertEqual((self.wt / "build" / "out.log").read_text(), "ignored stays\n")
        self.assertEqual((self.wt / "src" / "keep.py").read_text(), "keep\n")


class DigestTest(Base):
    def test_ref_digest_sees_only_the_feature_branches(self):
        gitx.worktree_add(self.c, self.wt, "feature/fix", "origin/main")
        d0 = gitx.ref_digest(self.c, ["feature/fix"], ["origin"])
        self.assertIsNone(d0["refs"]["refs/remotes/origin/feature/fix"])
        # operator activity elsewhere does not change it
        self.g("branch", "operator-work")
        self.g("config", "branch.operator-work.description", "mine")
        self.g("config", "editor.thing", "1")
        self.assertEqual(gitx.ref_digest(self.c, ["feature/fix"], ["origin"]), d0)
        # a push of the feature branch does
        self.g("push", "-q", "-u", "origin", "feature/fix", cwd=self.wt)
        d1 = gitx.ref_digest(self.c, ["feature/fix"], ["origin"])
        self.assertIsNotNone(d1["refs"]["refs/remotes/origin/feature/fix"])
        self.assertEqual(d1["upstream"]["feature/fix"], "origin")
        self.assertNotEqual(d1["config"], d0["config"])

    def test_fingerprint_writes_nothing_and_sees_new_paths(self):
        own = self.c / ".git" / "index"
        before = own.read_bytes()
        f0 = gitx.fingerprint(self.c)
        self.assertEqual(own.read_bytes(), before)
        (self.c / "newfile.txt").write_text("x")
        f1 = gitx.fingerprint(self.c)
        self.assertNotEqual(f0["status"], f1["status"])
        self.assertIn("newfile.txt", f1["status_paths"])
        self.assertEqual(f0["head"], f1["head"])



class RepoPredicates(unittest.TestCase):
    def test_checkout_and_work_tree(self):
        import tempfile
        from pathlib import Path
        d = Path(tempfile.mkdtemp())
        (d / "main" / ".git").mkdir(parents=True)
        (d / "linked").mkdir()
        (d / "linked" / ".git").write_text("gitdir: elsewhere\n")
        (d / "plain").mkdir()
        self.assertEqual([gitx.is_checkout(d / n) for n in ("main", "linked", "plain")],
                         [True, False, False])
        self.assertEqual([gitx.is_work_tree(d / n) for n in ("main", "linked", "plain")],
                         [True, True, False])
        self.assertFalse(gitx.is_checkout(None))

if __name__ == "__main__":
    unittest.main()
