"""P2-04: role files, draft schemas, non-builder fences, the ingest step.
Size test per role file; an invalid draft blocks once, then `wrong_output`; a
reviewer's non-`janus` shell command is denied."""
import json
import os
import re
import sys
import unittest
from pathlib import Path

from janus import checks, drafts, fences, gitx, ledger, machine, orders, paths, provision, store, workspace
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace

ROOT = Path(__file__).resolve().parents[2]
ROLES = ("builder", "planner", "reviewer", "judge", "cartographer")


class RoleFiles(unittest.TestCase):
    def test_size_and_frontmatter(self):
        for role in ROLES:
            text = (ROOT / "agents" / (role + ".md")).read_text()
            self.assertLess(len(text), 1600, role)
            fm = dict(l.split(": ", 1) for l in text.split("---")[1].strip().splitlines())
            self.assertEqual(fm["name"], role)
            self.assertEqual(fm["omitClaudeMd"], "true", role)
            self.assertEqual(int(fm["maxTurns"]), fences.TURN_CAPS[role], role)
            tools = {t.strip() for t in fm["tools"].split(",")}
            self.assertTrue({"Bash", "Write"} <= tools, role)  # D12
            self.assertIn("janus order <token>", text)


class Base(unittest.TestCase):
    role, kind, letter = "judge", None, "j"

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
        ws["repos"][0]["fetch"]["enabled"] = False
        store.write_json(self.home.workspace_json, "workspace", ws)
        checks.stage(self.home, "app", [checks.make("app", "test", [sys.executable, "-c", "pass"])])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                                       checks_approved=True, text="greet hello"))
        provision.provision(self.env, self.home, self.L, "app",
                            gitx.rev(self.app.checkout, "refs/remotes/origin/main"))
        # test-only: authorise this role's order directly (stages that do it come later)
        self.tok = "f1.s1.t01.%s1" % self.letter
        self.L.transact(lambda st: [ledger.event("order_authorised",
                                                 {"token": self.tok, "kind": self.kind})])
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.r.feed(self.b.user_prompt("/janus"))
        self.agent_ids = ("a2222222222222222", "janus:" + self.role)
        self.agent = FakeActor(self.r, self.b, agent=self.agent_ids)
        pre, out = self.agent.bash("janus order " + self.tok)
        self.assertFalse(pre.denied, pre.stderr)
        self.draft = orders.draft_dir(self.home, self.tok)

    def st(self):
        return self.L.view().state

    def put(self, name, text):
        pre, _ = self.agent.write(self.draft / name, text)
        self.assertFalse(pre.denied, pre.stderr)

    def stop(self, active=False):
        return self.r.feed(self.b.subagent_stop(*self.agent_ids, stop_hook_active=active))

    def completed(self):
        return [e["data"] for e in self.L.events() if e["ev"] == "order_completed"
                and e["data"]["token"] == self.tok]


class ReviewerFence(Base):
    role, letter = "reviewer", "r"

    def test_non_janus_shell_denied(self):
        for cmd in ("ls", "cat /etc/passwd", "janus status && rm -rf x", "git status"):
            pre, _ = self.agent.bash(cmd)
            self.assertTrue(pre.denied, cmd)

    def test_janus_verb_allowed_and_writes_only_in_draft(self):
        pre, _ = self.agent.bash("janus status")
        self.assertFalse(pre.denied, pre.stderr)
        pre, _ = self.agent.write(self.home.worktree("fix", "app") / "src" / "app.py", "x")
        self.assertTrue(pre.denied)
        self.put("items.json", "[]")


class JudgeStatus(Base):
    def test_invalid_verdict_blocks_once_then_wrong_output(self):
        self.put("status.json", json.dumps({"status": "reject", "evidence": [{"why": "bad"}]}))
        out = self.stop()
        self.assertEqual(out.exit, 2, out.stderr)
        self.assertIn("evidence item 1", out.stderr)
        self.assertLessEqual(len(out.stderr), 700)
        out = self.stop(active=True)
        self.assertEqual(out.exit, 0, out.stderr)
        self.assertEqual(self.completed()[0]["status"], "wrong_output")
        self.assertEqual(self.st()["park"]["reason"], "wrong_output")

    def test_valid_verdict_recorded(self):
        self.put("status.json", json.dumps({"status": "reject", "note": "R1 unmet",
                                            "evidence": [{"requirement": "R1", "file": "src/app.py",
                                                          "line": 2}]}))
        out = self.stop()
        self.assertEqual(out.exit, 0, out.stderr)
        done = self.completed()[0]
        self.assertEqual(done["status"], "reject")
        self.assertEqual(done["evidence"][0]["line"], 2)
        self.assertEqual([e for e in self.L.events() if e["ev"] == "usage_recorded"][-1]["data"]["role"],
                         "judge")


class PlannerDesign(Base):
    role, kind, letter = "planner", "design", "p"
    TASKS = ('{"id": "t01", "slice": 1, "title": "budget", "requirement_ids": ["R1"], '
             '"owns": ["src/app.py"], "new": ["src/budget.py"], "checks": ["test"]}\n')

    def good(self):
        self.put("design.md", "# Design\nAdd a budget beside greet.\n")
        self.put("slices.json", json.dumps([{"n": 1, "repo": "app", "depends_on_release_of": []}]))
        self.put("tasks.jsonl", self.TASKS)
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))

    def test_invalid_draft_blocks_once_then_wrong_output(self):
        self.good()
        self.put("tasks.jsonl", '{"id": "t01", "slice": 1, "title": "x", "owns": ["src/*.py"]}\n')
        out = self.stop()
        self.assertEqual(out.exit, 2)
        self.assertIn("glob", out.stderr)
        out = self.stop(active=True)
        self.assertEqual(out.exit, 0, out.stderr)
        self.assertEqual(self.completed()[0]["status"], "wrong_output")
        self.assertFalse((self.home.feature("fix").dir / "tasks.jsonl").exists())

    def test_missing_path_rejected_against_the_base_tree(self):
        self.good()
        self.put("tasks.jsonl", self.TASKS.replace("src/app.py", "src/nope.py"))
        out = self.stop()
        self.assertEqual(out.exit, 2)
        self.assertIn("does not exist", out.stderr)

    def test_valid_draft_ingested(self):
        self.good()
        out = self.stop()
        self.assertEqual(out.exit, 0, out.stderr)
        fdir = self.home.feature("fix").dir
        self.assertEqual((fdir / "tasks.jsonl").read_text(), self.TASKS)
        ing = [e["data"] for e in self.L.events() if e["ev"] == "artifact_ingested"]
        self.assertEqual(ing[0]["kind"], "design")
        self.assertEqual({f["path"] for f in ing[0]["files"]}, {"design.md", "slices.json", "tasks.jsonl"})
        self.assertEqual(self.completed()[0]["status"], "done")


class Cartographer(Base):
    role, kind, letter = "cartographer", "knowledge", "c"

    def test_line_without_citation_rejected_then_valid_ingested(self):
        blob = gitx.blob_at(self.app.checkout, "HEAD", "src/app.py")
        self.put("rules.md", "- greet returns a string\n")
        self.put("status.json", json.dumps({"status": "done"}))
        out = self.stop()
        self.assertEqual(out.exit, 2)
        self.assertIn("no [path@blob] citation", out.stderr)
        self.put("rules.md", "- greet returns a string [src/app.py@%s]\n" % blob)
        out = self.stop(active=True)
        self.assertEqual(out.exit, 0, out.stderr)
        # the one block was used: a second failure would be wrong_output; this one passed
        self.assertEqual(self.completed()[0]["status"], "done")
        self.assertTrue((self.home.knowledge("app") / "rules.md").exists())


class ReviewFixes(Base):
    role, kind, letter = "cartographer", "knowledge", "c"

    def test_made_up_citation_and_bad_bytes_rejected(self):
        self.put("rules.md", "- greet returns a string [src/app.py@%s]\n" % ("ab" * 20))
        self.put("status.json", json.dumps({"status": "done"}))
        out = self.stop()
        self.assertEqual(out.exit, 2)
        self.assertIn("does not match the repo", out.stderr)
        (self.draft / "rules.md").write_bytes(b"- caf\xff [src/app.py@abcdef1]\n")
        out = self.stop(active=True)
        self.assertEqual(out.exit, 0, out.stderr)
        self.assertEqual(self.completed()[0]["status"], "wrong_output")


class DraftUnits(unittest.TestCase):
    def test_spec_needs_requirement_lines(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            Path(d, "spec.md").write_text("# Spec\nSomething.\n")
            _, out = drafts.validate("spec", d)
            self.assertTrue(out)
            Path(d, "spec.md").write_text("# Spec\nR1: retries stop at the budget.\nR1: again\n")
            _, out = drafts.validate("spec", d)
            self.assertEqual(out, ["requirement ids repeat: R1"])

    def test_judge_evidence_shape(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for ev in ([{"file": "a", "line": True, "requirement": "R1"}],
                       [{"file": "a", "line": 3}]):
                Path(d, "status.json").write_text(json.dumps({"status": "reject", "evidence": ev}))
                doc, why = drafts.read_status("judge", d)
                self.assertIsNone(doc, ev)

    def test_knowledge_line_cap(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            Path(d, "style.md").write_text("".join("- x [a@%s]\n" % ("0" * 40) for _ in range(41)))
            _, out = drafts.validate("knowledge", d)
            self.assertTrue(any("over 40" in p for p in out))


if __name__ == "__main__":
    unittest.main()
