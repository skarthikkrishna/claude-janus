"""P1-09: minimal workspace. A scan of a temp directory yields the expected draft;
a `set` overrides a detected value; a moved path marks the repo missing; a repo
with no remote needs `set base:`."""
import os
import shutil
import unittest

from janus import fetch, gitx, paths, session, store, workspace
from janus.workspace import SetRefused
from support.replay import PayloadBuilder, Replay, Workspace, git


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app", "lib"))
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        self.saved = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
        os.environ.update(GIT_CONFIG_GLOBAL=self.env["GIT_CONFIG_GLOBAL"], GIT_CONFIG_NOSYSTEM="1")
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in self.saved.items()])
        self.home = paths.state_home("default", self.env)
        self.src = self.ws.base / "src"

    def g(self, repo, *args):
        return git(self.ws.env_git, self.src / repo, *args)

    def local_repo(self, name):
        p = self.src / name
        p.mkdir()
        git(self.ws.env_git, p, "init", "-q", "-b", "trunk")
        (p / "main.tf").write_text("# infra\n")
        git(self.ws.env_git, p, "add", "-A")
        git(self.ws.env_git, p, "commit", "-q", "-m", "init")
        return p

    def row(self, draft, rid):
        return next(r for r in workspace.effective(draft) if r["id"] == rid)


class ScanTest(Base):
    def test_scan_yields_the_expected_draft(self):
        self.local_repo("Infra Stack")
        gitx.worktree_add(self.src / "app", self.ws.base / "elsewhere" / "wt", "feature/x", "main")
        draft = workspace.start_registration(self.home, [self.src / "app", self.src],
                                             network=False)
        rows = {r["id"]: r for r in workspace.effective(draft)}
        self.assertEqual(sorted(rows), ["app", "infra-stack", "lib"])
        app = rows["app"]
        self.assertEqual((app["remote_name"], app["default_branch"], app["role"], app["needs"]),
                         ("origin", "main", "service", []))
        self.assertEqual(app["remote"], os.path.realpath(self.ws.repos["app"].remote))
        infra = rows["infra-stack"]
        self.assertEqual((infra["remote_name"], infra["role"], infra["needs"]),
                         (None, "infra", ["base"]))

    def test_scan_skips_linked_worktrees_and_the_janus_root(self):
        jroot = self.ws.janus_home
        gitx.worktree_add(self.src / "app", self.src / "app-wt", "feature/y", "main")
        (jroot / "default" / "wt" / "f" / "r").mkdir(parents=True)
        found = workspace.scan([self.src, jroot / "default" / "wt" / "f"],
                               exclude=[jroot])
        self.assertEqual([os.path.basename(p) for p in found], ["app", "lib"])

    def test_remote_normalisation(self):
        n = workspace.normalise_remote
        self.assertEqual(n("git@GitHub.com:Acme/billing-api.git"), "github.com/Acme/billing-api")
        self.assertEqual(n("https://user@github.com/Acme/billing-api/"), "github.com/Acme/billing-api")
        self.assertEqual(n("ssh://git@github.com:22/Acme/billing-api.git"), "github.com/Acme/billing-api")
        self.assertEqual(n("/srv/repos/x.git"), "/srv/repos/x.git")

    def test_default_branch_from_ls_remote_when_origin_head_is_absent(self):
        self.g("app", "remote", "set-head", "origin", "--delete")
        draft = workspace.start_registration(self.home, [self.src], network=False)
        self.assertEqual(self.row(draft, "app")["needs"], ["base"])
        draft = workspace.resolve_defaults(self.home)
        self.assertEqual(self.row(draft, "app")["default_branch"], "main")

    def test_two_remotes_without_origin_need_set_remote(self):
        self.g("lib", "remote", "rename", "origin", "upstream")
        self.g("lib", "remote", "add", "fork", str(self.ws.repos["app"].remote))
        draft = workspace.start_registration(self.home, [self.src], network=False)
        self.assertIn("remote", self.row(draft, "lib")["needs"])
        workspace.stage_set(self.home, "remote", "upstream", "lib")
        self.assertEqual(self.row(workspace.load_draft(self.home), "lib")["remote_name"], "upstream")


class SetTest(Base):
    def setUp(self):
        super().setUp()
        workspace.start_registration(self.home, [self.src], network=False)

    def test_set_overrides_a_detected_value_and_is_shown_as_set(self):
        self.g("app", "push", "-q", "origin", "main:develop")
        self.g("app", "fetch", "-q", "origin")
        workspace.stage_set(self.home, "base", "develop", "app")
        workspace.stage_set(self.home, "role", "library", "app")
        r = self.row(workspace.load_draft(self.home), "app")
        self.assertEqual((r["default_branch"], r["role"]), ("develop", "library"))
        self.assertEqual(r["set_fields"], ["base", "role"])
        self.assertEqual(self.row(workspace.load_draft(self.home), "lib")["default_branch"], "main")

    def test_set_parsing(self):
        self.assertEqual(workspace.parse_set("set base: main"), ("base", None, "main"))
        self.assertEqual(workspace.parse_set("set base: api main"), ("base", "api", "main"))
        self.assertEqual(workspace.parse_set("set pattern: wip/{slug}"),
                         ("branch_pattern", None, "wip/{slug}"))
        self.assertIsNone(workspace.parse_set("please set base"))

    def test_refusals(self):
        cases = [("base", "nope", "app", "has no refs/remotes/origin/nope"),
                 ("remote", "nope", "app", "no remote"),
                 ("role", "frontend", "app", "role must be"),
                 ("colour", "x", "app", "unknown field"),
                 ("base", "main", None, "name the repo"),
                 ("path", str(self.ws.base), None, "not a repository")]
        for field, value, repo, want in cases:
            with self.assertRaises(SetRefused, msg=(field, value)) as cm:
                workspace.stage_set(self.home, field, value, repo)
            self.assertIn(want, str(cm.exception))

    def test_pattern_that_yields_the_default_branch_is_rejected(self):
        for bad, why in (("{slug}", "could name the default branch"), ("feature", "exactly one"),
                         ("ma{slug}", "could produce main"), ("{slug}n", "could produce main"),
                         ("bad..{slug}", "valid branch name")):
            with self.assertRaises(SetRefused, msg=bad) as cm:
                workspace.stage_set(self.home, "branch_pattern", bad, "app")
            self.assertIn(why, str(cm.exception))
        workspace.stage_set(self.home, "branch_pattern", "wip/{slug}", "app")
        self.assertEqual(self.row(workspace.load_draft(self.home), "app")["branch_pattern"],
                         "wip/{slug}")

    def test_set_path_adds_a_repo(self):
        other = self.ws.base / "far" / "svc"
        other.mkdir(parents=True)
        git(self.ws.env_git, other, "init", "-q", "-b", "main")
        workspace.stage_set(self.home, "path", str(other))
        self.assertIn("svc", [r["id"] for r in workspace.effective(workspace.load_draft(self.home))])


class CommitTest(Base):
    def test_no_remote_repo_needs_set_base_before_commit(self):
        self.local_repo("ops")
        workspace.start_registration(self.home, [self.src], network=False)
        with self.assertRaises(SetRefused) as cm:
            workspace.commit(self.home)
        self.assertIn("ops needs set base:", str(cm.exception))
        workspace.stage_set(self.home, "base", "trunk", "ops")
        ws = workspace.commit(self.home)
        ops = next(r for r in ws["repos"] if r["id"] == "ops")
        self.assertEqual((ops["remote_name"], ops["fetch"]["enabled"]), (None, False))
        self.assertEqual(workspace.base_ref(ops), "refs/heads/trunk")
        app = next(r for r in ws["repos"] if r["id"] == "app")
        self.assertEqual(workspace.base_ref(app), "refs/remotes/origin/main")
        self.assertEqual(sorted(fetch.repo_specs(self.home)), ["app", "lib"])  # fetch reads it

    def test_moved_path_marks_the_repo_missing(self):
        workspace.start_registration(self.home, [self.src], network=False)
        workspace.commit(self.home)
        self.assertEqual(workspace.repo_status(self.home), {"app": "ok", "lib": "ok"})
        shutil.move(str(self.src / "lib"), str(self.ws.base / "moved-lib"))
        self.g("app", "remote", "set-url", "origin", "git@github.com:someone/else.git")
        self.assertEqual(workspace.repo_status(self.home), {"app": "missing", "lib": "missing"})

    def test_footprint_holds_through_registration(self):
        before = self.ws.inventory()
        workspace.start_registration(self.home, [self.src], network=False)
        workspace.resolve_defaults(self.home)
        workspace.commit(self.home)
        workspace.repo_status(self.home)
        self.assertEqual(self.ws.violations(before), [])


class BindScanTest(Base):
    def test_first_janus_scans_without_network(self):
        r = Replay(self.ws)
        b = PayloadBuilder(self.src / "app")
        out = r.feed(b.user_prompt("/janus fix it"))
        ctx = out.output["hookSpecificOutput"]["additionalContext"]
        self.assertIn("repositories: app, lib", ctx)
        rows = workspace.effective(workspace.load_draft(self.home))
        self.assertEqual([x["id"] for x in rows], ["app", "lib"])


if __name__ == "__main__":
    unittest.main()


class Registry12(unittest.TestCase):
    """P4-03: registration in full, replayed on the 12-repo fixture."""

    def setUp(self):
        import importlib.util
        import tempfile
        from pathlib import Path
        here = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("ws12", here / "fixtures" / "workspace12" / "gen.py")
        self.gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.gen)
        self.tmp = Path(tempfile.mkdtemp(prefix="janus-reg12-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, True))
        self.gen.generate(self.tmp / "src")
        from janus import paths
        self.home = paths.state_home("default", {"JANUS_HOME": str(self.tmp / "janus")})

    def test_scan_roles_flags_and_test_roots(self):
        from janus import workspace
        draft = workspace.start_registration(self.home, [str(self.tmp / "src")], network=False)
        rows = {d["id"]: d for d in draft["detected"]}
        self.assertEqual(sorted(rows), sorted(self.gen.REPOS))
        self.assertEqual({k: rows[k]["role"] for k in ("infra-live", "contracts", "py-service",
                                                         "core-lib", "web-app")},
                         {"infra-live": "infra", "contracts": "contract", "py-service": "service",
                          "core-lib": "library", "web-app": "service"})
        self.assertEqual(rows["core-lib"]["test_roots"], ["src/test/"])
        self.assertEqual(rows["py-common"]["test_roots"], ["tests/"])
        self.assertTrue(all(r["remote"] == "github.com/acme/%s" % k for k, r in rows.items()))
        workspace.stage_set(self.home, "consumers", "external", "contracts", network=False)
        workspace.stage_set(self.home, "tests", "spec, e2e", "web-app", network=False)
        ws = workspace.commit(self.home)
        by = {r["id"]: r for r in ws["repos"]}
        self.assertTrue(by["contracts"]["external_consumers"])
        self.assertFalse(by["ui-kit"]["external_consumers"])
        self.assertEqual(by["web-app"]["test_roots"], ["spec/", "e2e/"])

    def test_operator_list_and_editor_workspace_file(self):
        from janus import workspace
        lst = self.tmp / "repos.txt"
        lst.write_text("# mine\nsrc/ui-kit\nsrc/web-app  # the app\n")
        cw = self.tmp / "acme.code-workspace"
        cw.write_text('{\n  // editor comment\n  "folders": [{"path": "src/py-common"}, {"path": "src/contracts"},],\n}\n')
        draft = workspace.start_registration(self.home, [str(lst), str(cw)], network=False)
        self.assertEqual(sorted(d["id"] for d in draft["detected"]),
                         ["contracts", "py-common", "ui-kit", "web-app"])
