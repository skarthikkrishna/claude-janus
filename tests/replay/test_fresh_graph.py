"""P4-12: fresh() in full on the 12-repo fixture. Commit, pull, branch switch, a
force-push of the base and an uncommitted manifest edit each give exactly the targeted
update; time budgets: under 150 ms warm for 10 repos, under 2 s after a 500-file pull."""
import importlib.util
import json
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from janus import fresh, gitx, graph, paths, store, workspace

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("ws12", os.path.join(HERE, "fixtures", "workspace12", "gen.py"))
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=dict(os.environ, **gen.ENV), check=True,
                          capture_output=True, text=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="janus-fresh-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = os.path.join(self.tmp, "src")
        gen.generate(self.src)
        self.env = {"JANUS_HOME": os.path.join(self.tmp, "janus")}
        self.home = paths.state_home("default", self.env)
        workspace.start_registration(self.home, [self.src], network=False)
        ws = workspace.commit(self.home)
        ws["declared_keys"] = json.loads(Path(os.path.join(self.src, "declared.json")).read_text())["keys"]
        store.write_json(self.home.workspace_json, "workspace", ws)
        self.state = {"repo": "core-lib", "slug": "feat", "bases": {}, "mode": "worktree"}

    def co(self, rid):
        return os.path.join(self.src, rid)

    def commit_on_base(self, rid, files, msg="change"):
        """A commit that lands on the base ref (as a fetch would bring it)."""
        d = self.co(rid)
        for p, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, p)) or d, exist_ok=True)
            with open(os.path.join(d, p), "w") as f:
                f.write(text)
        git(d, "add", "-A")
        git(d, "commit", "-q", "-m", msg)
        git(d, "update-ref", "refs/remotes/origin/main", "HEAD")

    def run_fresh(self):
        v = fresh.fresh(self.home, self.state)
        self.assertTrue(v.ok, v.reason)
        return v


class TargetedUpdates(Base):
    def test_each_change_kind(self):
        v = self.run_fresh()  # first use: every repo indexed in full
        self.assertEqual(sorted(graph.read_index(self.home)), sorted(gen.REPOS))
        self.assertEqual(sorted(v.stamp), ["acme-parent", "billing-svc", "core-lib", "ledger-gradle"])
        self.assertTrue(v.stamp["billing-svc"]["neighbour"])
        v = self.run_fresh()
        self.assertEqual(v.updates["core-lib"], ["none", []])  # warm: nothing re-read

        # a commit on the base touching a manifest and a source file
        pom = open(os.path.join(self.co("core-lib"), "pom.xml")).read().replace(
            "</dependencies>", "<dependency><groupId>com.acme</groupId><artifactId>ui-x</artifactId>"
            "</dependency></dependencies>")
        self.commit_on_base("core-lib", {"pom.xml": pom, "src/main/java/com/acme/core/X.java": "class X {}\n"})
        v = self.run_fresh()
        self.assertEqual(v.updates["core-lib"], ["targeted", ["pom.xml"]])
        keys = {f["key"] for f in graph.read_facts(self.home, "core-lib") if f["kind"] == "requires"}
        self.assertIn("maven:com.acme:ui-x", keys)

        # the operator switches branch in their own checkout: the base ref did not move
        git(self.co("core-lib"), "checkout", "-q", "-b", "topic")
        v = self.run_fresh()
        self.assertEqual(v.updates["core-lib"], ["none", []])

        # a force-push of the base: the indexed commit is no ancestor
        d = self.co("core-lib")
        git(d, "checkout", "-q", "--orphan", "rewritten")
        git(d, "commit", "-q", "-m", "rewritten history")
        git(d, "update-ref", "refs/remotes/origin/main", "HEAD")
        v = self.run_fresh()
        self.assertEqual(v.updates["core-lib"][0], "full")

    def test_uncommitted_manifest_edit_in_the_work_tree(self):
        base = gitx.rev(self.co("core-lib"), "refs/remotes/origin/main")
        wt = self.home.worktree("feat", "core-lib")
        gitx.worktree_add(self.co("core-lib"), wt, "feature/feat", base)
        self.state["bases"] = {"core-lib": {"commit": base, "mode": "worktree"}}
        self.run_fresh()
        overlay = json.loads((self.home.graph / "overlay" / "feat" / "core-lib.json").read_text())
        self.assertEqual(overlay["changed"], [])
        with open(os.path.join(wt, "pom.xml")) as f:
            pom = f.read()
        with open(os.path.join(wt, "pom.xml"), "w") as f:
            f.write(pom.replace("<artifactId>junit</artifactId>", "<artifactId>junit-jupiter</artifactId>"))
        with open(os.path.join(wt, "NOTES.md"), "w") as f:
            f.write("not a manifest\n")
        self.run_fresh()
        overlay = json.loads((self.home.graph / "overlay" / "feat" / "core-lib.json").read_text())
        self.assertEqual(overlay["changed"], ["pom.xml"])
        self.assertIn("maven:junit:junit-jupiter", {f["key"] for f in overlay["facts"]})
        # the base layer is untouched by the work tree
        self.assertIn("maven:junit:junit", {f["key"] for f in graph.read_facts(self.home, "core-lib")})

    def test_a_git_error_is_unverified(self):
        self.run_fresh()
        git(self.co("core-lib"), "update-ref", "-d", "refs/remotes/origin/main")
        v = fresh.fresh(self.home, self.state)
        self.assertEqual(v.verdict, "UNVERIFIED")


class Budgets(Base):
    def test_warm_ten_repos_and_a_500_file_pull(self):
        self.state["repo"] = None
        repos = sorted(gen.REPOS)[:10]
        self.run_fresh()  # bootstrap
        # warm: every one of 10 repos in scope, nothing moved
        t0 = time.perf_counter()
        for r in repos:
            self.state["repo"] = r
            fresh.update_base(self.home, workspace_rec(self.home, r), self.co(r),
                              gitx.rev(self.co(r), "refs/remotes/origin/main"),
                              graph.read_index(self.home), [])
        warm = time.perf_counter() - t0
        self.assertLess(warm, 0.150, "warm %.0f ms" % (warm * 1000))
        # a 500-file pull with one manifest in it
        files = {"src/gen/F%03d.java" % i: "class F%03d {}\n" % i for i in range(499)}
        pom = open(os.path.join(self.co("billing-svc"), "pom.xml")).read().replace("2.1.0", "2.2.0")
        files["pom.xml"] = pom
        self.commit_on_base("billing-svc", files)
        self.state["repo"] = "billing-svc"
        t0 = time.perf_counter()
        v = self.run_fresh()
        pull = time.perf_counter() - t0
        self.assertEqual(v.updates["billing-svc"], ["targeted", ["pom.xml"]])
        self.assertLess(pull, 2.0, "pull %.0f ms" % (pull * 1000))
        self.warm_ms, self.pull_ms = warm * 1000, pull * 1000
        print("\n[fresh: warm 10 repos %.0f ms; after a 500-file pull %.0f ms]" % (self.warm_ms, self.pull_ms))


def workspace_rec(home, rid):
    ws = store.read_json(home.workspace_json, "workspace")
    return next(r for r in ws["repos"] if r["id"] == rid)


if __name__ == "__main__":
    unittest.main()
