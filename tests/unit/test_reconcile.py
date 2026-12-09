"""P1-17: reconcile on temp repos, one per violation kind. A remote-tracking ref for
the feature branch parks as irreversible before ship and not after; upstream
config parks; the operator committing on another branch, stashing, creating a
branch, an editor's config key, and anyone's fetch do not park; a snapshot of an
unchanged 5,000-file tree re-hashes nothing."""
import os
import re
import shutil
import time
import unittest

from janus import gitx, reconcile
from support.replay import Workspace, git


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.saved = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
        os.environ.update(GIT_CONFIG_GLOBAL=self.ws.env_git["GIT_CONFIG_GLOBAL"],
                          GIT_CONFIG_NOSYSTEM="1")
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in self.saved.items()])
        self.c = self.ws.repos["app"].checkout
        self.wt = self.ws.base / "janus" / "wt" / "fix" / "app"
        self.objdir = self.ws.base / "janus" / "objects" / "app"
        self.index = self.ws.base / "janus" / "local" / "snap" / "fix-app.index"
        gitx.worktree_add(self.c, self.wt, "feature/fix", "origin/main")
        self.base_commit = gitx.rev(self.wt, "HEAD")
        self.base = self.gather()

    def g(self, *a, cwd=None):
        return git(self.ws.env_git, cwd or self.c, *a)

    def gather(self):
        return reconcile.gather(checkout=self.c, worktree=self.wt, branch="feature/fix",
                                remotes=["origin"], objdir=self.objdir, index=self.index)

    def verdicts(self, **kw):
        now = self.gather()
        diff = gitx.diff_names(self.wt, self.objdir, self.index, self.base["tree"], now["tree"]) \
            if now["tree"] else []
        args = dict(base_commit=self.base_commit, branch="feature/fix", default_branch="main",
                    remotes=["origin"], diff=diff)
        args.update(kw)
        return reconcile.judge(self.base, now, **args)

    def kinds(self, **kw):
        return [v.kind for v in self.verdicts(**kw)]


class CleanTest(Base):
    def test_in_scope_edit_is_clean(self):
        (self.wt / "src" / "app.py").write_text("def greet():\n    return 'hello'\n")
        self.assertEqual(self.kinds(), [])

    def test_operator_activity_elsewhere_does_not_park(self):
        (self.c / "README.md").write_text("operator edit\n")
        self.g("stash", "-q")                                     # stashing
        self.g("switch", "-q", "-c", "operator-topic")              # a new branch
        (self.c / "notes.md").write_text("n\n")
        self.g("add", "notes.md")
        self.g("commit", "-q", "-m", "operator work")               # committing on another branch
        self.g("config", "branch.operator-topic.description", "x")  # its config
        self.g("config", "editor.someKey", "1")                     # an editor's config key
        other = self.ws.base / "other"
        git(self.ws.env_git, self.ws.base, "clone", "-q", str(self.ws.repos["app"].remote), str(other))
        git(self.ws.env_git, other, "commit", "-q", "--allow-empty", "-m", "up")
        git(self.ws.env_git, other, "push", "-q", "origin", "main", "main:side")
        self.g("fetch", "-q", "origin")                             # anyone's fetch
        vs = self.verdicts()
        self.assertIsNone(reconcile.parks(vs), vs)
        self.assertEqual([v.kind for v in vs], ["main_checkout_changed"])  # recorded, not parked
        self.assertTrue(vs[0].detail["head_moved"])


class ViolationTest(Base):
    def test_worktree_missing(self):
        gitx.worktree_remove(self.c, self.wt, force=True)
        vs = self.verdicts(diff=[])
        self.assertEqual([(v.kind, v.park) for v in vs], [("worktree_missing", "worktree_missing")])

    def test_default_branch_takes_precedence(self):
        self.g("switch", "-q", "-c", "elsewhere")
        self.g("switch", "-q", "main", cwd=self.wt)
        vs = self.verdicts()
        self.assertEqual(vs[0].park, "default_branch")
        self.assertNotIn("head_moved", [v.kind for v in vs])
        self.g("switch", "-q", "--detach", cwd=self.wt)
        self.assertEqual(self.verdicts()[0].kind, "default_branch")

    def test_head_moved(self):
        (self.wt / "src" / "app.py").write_text("x = 2\n")
        self.g("commit", "-q", "-am", "builder committed", cwd=self.wt)
        vs = self.verdicts()
        self.assertEqual([v.kind for v in vs], ["head_moved"])  # not also foreign_change

    def test_outside_ownership(self):
        (self.wt / "src" / "app.py").write_text("x = 2\n")
        (self.wt / "README.md").write_text("also\n")
        (self.wt / "src" / "new.py").write_text("n\n")
        vs = self.verdicts(owns=["src/app.py"], new=["src/"])
        self.assertEqual(vs[0].kind, "outside_ownership")
        self.assertEqual(vs[0].detail["paths"], ["README.md"])

    def test_modified_new_path_is_owned(self):
        """Live P6-07: a retry edits the file an earlier attempt created (a `new` path
        that already exists at the attempt's baseline)."""
        (self.wt / "src" / "app.py").write_text("x = 2\n")
        vs = self.verdicts(owns=["README.md"], new=["src/app.py"],
                           diff=[("M", "src/app.py")])
        self.assertNotIn("outside_ownership", [v.kind for v in vs])

    def test_test_edited_unless_reopened(self):
        (self.wt / "tests" / "test_app.py").write_text("def test_greet():\n    pass\n")
        lock = ["tests/test_app.py"]
        self.assertIn("test_edited", self.kinds(test_lock=lock))
        self.assertNotIn("test_edited", self.kinds(test_lock=lock, reopened=lock))

    def test_push_parks_irreversible_before_ship_and_not_after(self):
        self.g("push", "-q", "origin", "feature/fix", cwd=self.wt)
        vs = self.verdicts()
        self.assertEqual([(v.kind, v.park) for v in vs], [("pushed", "irreversible")])
        self.assertEqual(self.kinds(ship_record="committed"), [])
        self.assertEqual(self.kinds(mode="in_place"), [])

    def test_upstream_config_parks(self):
        self.g("config", "branch.feature/fix.remote", "origin")
        self.g("config", "branch.feature/fix.merge", "refs/heads/feature/fix")
        vs = self.verdicts()
        self.assertEqual([(v.kind, v.park) for v in vs], [("pushed", "irreversible")])
        self.assertTrue(vs[0].detail["upstream"])

    def test_foreign_change_to_the_feature_branch_config(self):
        self.g("config", "branch.feature/fix.description", "someone else")
        self.assertEqual(self.kinds(), ["foreign_change"])
        self.g("config", "--unset", "branch.feature/fix.description")
        self.g("remote", "add", "fork", str(self.ws.repos["app"].remote))
        self.assertEqual(self.kinds(), ["foreign_change"])

    def test_other_work_tree_changed(self):
        other = self.ws.base / "janus" / "wt" / "fix" / "lib"
        gitx.worktree_add(self.c, other, "feature/fix-lib", "origin/main")
        od, oi = self.ws.base / "janus" / "objects" / "lib", self.ws.base / "janus" / "local" / "snap" / "l.ix"
        mk = lambda: reconcile.gather(checkout=self.c, worktree=self.wt, branch="feature/fix",
                                      remotes=["origin"], objdir=self.objdir, index=self.index,
                                      others=[(other, od, oi)])
        base = mk()
        (other / "README.md").write_text("changed\n")
        vs = reconcile.judge(base, mk(), base_commit=self.base_commit, branch="feature/fix",
                             default_branch="main", remotes=["origin"], diff=[])
        self.assertEqual([v.kind for v in vs], ["foreign_change"])


class SnapshotCostTest(unittest.TestCase):
    """Git re-hashes an index entry only when its recorded stat data differs from the
    file, or when the entry is racily clean (the file is not older than the index).
    So after a snapshot of an unchanged, settled tree, janus's index must match every
    file's stat and be newer than every file: then the next snapshot hashes nothing."""

    def entries(self, wt, index):
        out = gitx.run(["ls-files", "--debug"], wt, extra_env={"GIT_INDEX_FILE": str(index)})
        rows, cur = {}, None
        for line in out.splitlines():
            if not line.startswith(" "):
                cur = line
                rows[cur] = {}
                continue
            for key, val in re.findall(r"(\w+):\s*(\S+)", line):
                rows[cur][key] = val
        return rows

    def settled(self, wt, index):
        """Paths git would re-hash on the next add, by its own rules."""
        idx_mtime = os.stat(index).st_mtime_ns
        bad = []
        for path, e in self.entries(wt, index).items():
            st = os.stat(wt / path)
            sec, ns = (int(x) for x in e["mtime"].split(":"))
            same = (sec, ns) == (int(st.st_mtime), st.st_mtime_ns % 1_000_000_000) and \
                int(e["size"]) == st.st_size and int(e["ino"]) == st.st_ino % (1 << 32)
            if not same or st.st_mtime_ns >= idx_mtime:
                bad.append(path)
        return bad

    def run_case(self, reseed):
        files = {"d%02d/f%04d.txt" % (i // 100, i): "content %d\n" % i for i in range(5000)}
        with Workspace(("big",), files=files) as ws:
            old = os.environ.get("GIT_CONFIG_GLOBAL")
            os.environ["GIT_CONFIG_GLOBAL"] = ws.env_git["GIT_CONFIG_GLOBAL"]
            try:
                c = ws.repos["big"].checkout
                wt = ws.base / "wt"
                gitx.worktree_add(c, wt, "feature/big", "origin/main")
                objdir, index = ws.base / "objs", ws.base / "snap.index"
                for i in range(0, 5000, 100):  # the builder edits 50 files
                    (wt / ("d%02d/f%04d.txt" % (i // 100, i))).write_text("edited %d\n" % i)
                first = gitx.snapshot(wt, objdir, index)
                time.sleep(1.1)
                if reseed:
                    os.unlink(index)  # the old behaviour: re-seed from the work tree's index
                second = gitx.snapshot(wt, objdir, index)
                self.assertEqual(first, second)
                if reseed:
                    os.unlink(index)
                    shutil.copyfile(gitx.git_path(wt, "index"), index)
                return self.settled(wt, index)
            finally:
                os.environ.pop("GIT_CONFIG_GLOBAL") if old is None else \
                    os.environ.__setitem__("GIT_CONFIG_GLOBAL", old)

    def test_unchanged_5000_file_tree_rehashes_nothing(self):
        self.assertEqual(self.run_case(reseed=False), [])

    def test_reseeding_every_time_would_rehash_the_edited_files(self):
        # the work tree's own index still has the edited files' old stat data
        self.assertEqual(len(self.run_case(reseed=True)), 50)



class OneJudgeForStopAndRecover(unittest.TestCase):
    """stop.verdicts_for: the stop pipeline and `janus recover`'s re-evaluation judge a
    work tree alike, ownership included (re-evaluation once skipped it)."""

    def test_ownership_holds_on_re_evaluation_unless_accepted(self):
        from janus import stop
        snap = {"exists": True, "branch": "feature/x", "head": "c0", "others": {},
                "refs": {"refs": {}, "config": {}, "upstream": {}}, "config": {}}
        st = {"feature": None, "task": {"id": "t01", "owns": ["src/a.py"]}, "bases": {},
              "ship": {}, "test_lock": {}, "mode": "worktree"}
        ctx = {"repo": "app", "branch": "feature/x", "default": "main", "remotes": []}
        base = dict(snap, refs={"refs": {}, "config": {}}, config={})
        now = dict(snap, refs={"refs": {}, "config": {}}, config={})
        diff = [("M", "src/a.py"), ("M", "src/b.py")]
        kinds = [v.kind for v in stop.verdicts_for(None, st, ctx, base, now, diff)]
        self.assertEqual(kinds, ["outside_ownership"])
        self.assertEqual(stop.verdicts_for(None, st, ctx, base, now, diff, accept=["src/b.py"]), [])

if __name__ == "__main__":
    unittest.main()
