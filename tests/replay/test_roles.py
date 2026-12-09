"""P2-04: role files, draft schemas, non-builder fences, the ingest step.
Size test per role file; an invalid draft blocks once, then `wrong_output`; a
reviewer's non-`janus` shell command is denied."""
import json
import sys
import unittest
from pathlib import Path

from janus import checks, drafts, fences, gitx, ingest, knowledge, ledger, machine, orders, paths, provision, \
    store
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace, register, use_git_env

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
        use_git_env(self, self.env)
        self.app = self.ws.repos["app"]
        self.home = paths.state_home("default", self.env)
        register(self.home, self.ws, fetch=False)
        checks.stage(self.home, "app", [checks.make("app", "test", [sys.executable, "-c", "pass"])])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                                       checks_approved=True, text="greet hello"))
        provision.provision(self.env, self.home, self.L, "app",
                            gitx.rev(self.app.checkout, "refs/remotes/origin/main"))
        # test-only: authorise this role's order directly (stages that do it come later)
        self.tok = f"f1.s1.t01.{self.letter}1"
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


class PlannerDesign(Base):
    role, kind, letter = "planner", "design", "p"
    TASKS = ('{"id": "t01", "slice": 1, "title": "budget", "requirement_ids": ["R1"], "owner": "App", '
             '"owns": ["src/app.py"], "new": ["src/budget.py"], "checks": ["test"]}\n')
    DELTA = [{"concept": "App", "repo": "app", "change": "mapped", "paths": ["src/"]}]

    def good(self):
        self.put("design.md", "# Design\nAdd a budget beside greet.\n")
        self.put("delta.json", json.dumps(self.DELTA))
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

    def test_a_handed_back_agent_is_not_blocked(self):
        """Found live (P5-09): an agent that ended with SubagentHandback cannot be
        continued by a block, and no second stop comes. The pipeline gives up at once."""
        self.good()
        self.put("tasks.jsonl", '{"id": "t01", "slice": 1, "title": "x", "owns": ["src/*.py"]}\n')
        tp = self.ws.base / "agent.jsonl"
        tp.write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "SubagentHandback", "input": {"message": "STATUS done"}}]}}) + "\n")
        p = self.b.subagent_stop(*self.agent_ids)
        p["agent_transcript_path"] = str(tp)
        out = self.r.feed(p)
        self.assertEqual(out.exit, 0, out.stderr)
        self.assertEqual(self.completed()[0]["status"], "wrong_output")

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
        # ingested, then its pointers stamped (P5-01): the same task, keys sorted
        self.assertEqual([json.loads(l) for l in (fdir / "tasks.jsonl").read_text().splitlines()],
                         [dict(json.loads(l), pointers=json.loads(l).get("pointers", []))
                          for l in self.TASKS.splitlines()])
        ing = [e["data"] for e in self.L.events() if e["ev"] == "artifact_ingested"]
        self.assertEqual(ing[0]["kind"], "design")
        self.assertEqual({f["path"] for f in ing[0]["files"]},
                         {"design.md", "delta.json", "slices.json", "tasks.jsonl"})
        self.assertEqual(self.completed()[0]["status"], "done")


class Cartographer(Base):
    role, kind, letter = "cartographer", "knowledge", "c"

    def test_line_without_citation_rejected_then_valid_ingested(self):
        blob = gitx.blob_at(self.app.checkout, "HEAD", "src/app.py")
        self.put("rules.md", "- greet returns a string\n")
        self.put("owners.json", "[]")
        self.put("status.json", json.dumps({"status": "done"}))
        out = self.stop()
        self.assertEqual(out.exit, 2)
        self.assertIn("no [path@blob] citation", out.stderr)
        self.put("rules.md", f"- greet returns a string [src/app.py@{blob}]\n")
        out = self.stop(active=True)
        self.assertEqual(out.exit, 0, out.stderr)
        # the one block was used: a second failure would be wrong_output; this one passed
        self.assertEqual(self.completed()[0]["status"], "done")
        self.assertTrue((self.home.knowledge("app") / "rules.md").exists())


class OwnershipMap(Base):
    """23.1: the cartographer's third file is the map; its rows are checked at the base."""
    role, kind, letter = "cartographer", "knowledge", "c"
    ROW = {"concept": "Greeting", "paths": ["src/"], "does": "says hello", "not": "no I/O",
           "surface": [{"name": "greet", "path": "src/app.py"}]}

    def test_a_missing_map_and_a_made_up_surface_block_then_a_valid_map_lands(self):
        self.put("status.json", json.dumps({"status": "done"}))
        out = self.stop()
        self.assertEqual(out.exit, 2)
        self.assertIn("owners.json is missing", out.stderr)
        bad = dict(self.ROW, surface=[{"name": "nowhere", "path": "src/app.py"}], paths=["src/", "lib/"])
        self.put("owners.json", json.dumps([bad]))
        ctx_problems = drafts.validate("knowledge", self.draft, self.ctx())[1]
        self.assertEqual(ctx_problems, ["Greeting: path lib/ is not in the repository",
                                        "Greeting: src/app.py does not define nowhere"])
        self.put("owners.json", json.dumps([self.ROW]))
        out = self.stop(active=True)
        self.assertEqual(out.exit, 0, out.stderr)
        self.assertEqual(self.completed()[0]["status"], "done")
        rows = knowledge.read_map(self.home, "app")
        self.assertEqual([r["concept"] for r in rows], ["Greeting"])
        blob = gitx.blob_at(self.app.checkout, "HEAD", "src/app.py")
        self.assertEqual(rows[0]["surface"], [{"name": "greet", "path": "src/app.py", "blob": blob}])
        self.assertFalse((self.home.knowledge("app") / "reuse.md").exists())

    def ctx(self):
        return ingest.draft_context(self.home, self.st(), {"kind": "knowledge", "repo": "app"})

    def test_a_second_order_adds_to_the_map_and_cannot_take_an_owned_path(self):
        store.write_json(knowledge.map_path(self.home, "app"), "owners",
                         {"rows": [dict(self.ROW, surface=[])]})
        self.put("owners.json", json.dumps([{"concept": "Other", "paths": ["src"], "surface": []}]))
        self.assertEqual(drafts.validate("knowledge", self.draft, self.ctx())[1],
                         ["Other: path src is already owned by Greeting"])
        self.put("owners.json", json.dumps([{"concept": "Readme", "paths": ["README.md"]}]))
        files, problems = drafts.validate("knowledge", self.draft, self.ctx())
        self.assertEqual(problems, [])
        self.assertEqual([r["concept"] for r in json.loads(files["owners.json"])["rows"]],
                         ["Greeting", "Readme"])

    def test_the_order_lists_the_files_near_the_feature_with_their_definitions(self):
        text = orders.order_file(self.home, self.tok).read_text()
        self.assertIn("owners.json", text)
        self.assertIn("--- files near this feature", text)
        self.assertIn("src/app.py: greet", text)
        self.assertNotIn("reuse.md", text)


class ReviewFixes(Base):
    role, kind, letter = "cartographer", "knowledge", "c"

    def test_made_up_citation_and_bad_bytes_rejected(self):
        self.put("rules.md", "- greet returns a string [src/app.py@%s]\n" % ("ab" * 20))
        self.put("owners.json", "[]")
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
            self.assertEqual(out[0], "requirement ids repeat: R1")
            # 23.5: each requirement says how it is seen to be met; out of scope is stated
            self.assertIn("no acceptance example under R1", out[1])
            self.assertEqual(out[2], "spec.md has no `## Out of scope` section (write `- none` under it)")
            Path(d, "spec.md").write_text(
                "# Spec\nR1: retries stop at the budget.\n  Observe: `tool retry 4` prints refused.\n"
                "R2: errors read plainly.\n- By eye: the message on a refused retry.\n"
                "## Out of scope\n- none\n")
            self.assertEqual(drafts.validate("spec", d)[1], [])
            self.assertEqual(drafts.examples(Path(d, "spec.md").read_text()),
                             [("R1", 1, "observe", "`tool retry 4` prints refused."),
                              ("R2", 1, "eye", "the message on a refused retry.")])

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
