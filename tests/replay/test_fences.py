"""P1-11: agent fences, part one, and the builder role file."""
import json
import os
import re
import unittest
from pathlib import Path

from janus import fences, gitx, ledger, machine, orders, paths, workspace
from support.replay import ROOT, FakeActor, PayloadBuilder, Replay, Workspace, git

TOK = "f1.s0.t01.b1"
AGENT = ("a1111111111111111", "janus:builder")


class Base(unittest.TestCase):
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
        workspace.commit(self.home)
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                                       checks_approved=True, text="greet"))
        self.L.transact(lambda st: machine.prepared(st, repo="app", ok=True))
        self.wt = self.home.worktree("fix", "app")
        gitx.worktree_add(self.app.checkout, self.wt, "feature/fix", "origin/main")
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.r.feed(self.b.user_prompt("/janus"))
        self.agent = FakeActor(self.r, self.b, agent=AGENT)
        self.draft = orders.draft_dir(self.home, TOK)
        self.before = self.ws.inventory()

    def take_order(self):
        pre, _ = self.agent.bash("janus order " + TOK)
        self.assertFalse(pre.denied, pre.stderr)

    def prefix(self):
        return "cd '%s' && " % self.wt


class NoOrderTest(Base):
    def test_without_an_order_only_janus_order_is_considered(self):
        for pre, _ in (self.agent.read(self.wt / "README.md"),
                       self.agent.write(self.wt / "x.py", "x"),
                       self.agent.bash(self.prefix() + "ls"),
                       self.agent.bash("janus status")):
            self.assertTrue(pre.denied)
            self.assertIn("hold no order", pre.stderr)
        self.take_order()

    def test_handback_always_allowed(self):
        code, out, _ = self.hook("SubagentHandback", {})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "allow")

    def hook(self, tool, tool_input):
        """In process: tools with no captured fixture cannot go through Replay's conformance."""
        from janus import hook
        p = self.b.pre_tool("Bash", {"command": "x", "description": "x"}, agent=AGENT)
        p.update(tool_name=tool, tool_input=tool_input)
        return hook.run("PreToolUse", json.dumps(p), self.env)


class BuilderFenceTest(Base):
    def setUp(self):
        super().setUp()
        self.take_order()

    def test_in_scope_write_allowed_without_a_prompt(self):
        pre, _ = self.agent.write(self.wt / "src" / "app.py", "def greet():\n    return 'hello'\n")
        self.assertEqual(pre.decision, "allow")
        pre, _ = self.agent.edit(self.wt / "README.md", "#", "# Hello")
        self.assertEqual(pre.decision, "allow")
        pre, _ = self.agent.write(self.draft / "status.json", json.dumps({"status": "done"}))
        self.assertEqual(pre.decision, "allow")
        self.assertEqual((self.wt / "src" / "app.py").read_text(), "def greet():\n    return 'hello'\n")

    def test_out_of_scope_write_denied(self):
        for target in (self.app.checkout / "src" / "app.py",          # the main checkout
                       self.home.feature("fix").ledger,              # state home
                       self.ws.base / "elsewhere.txt",
                       self.wt / ".." / "app-other" / "x.py"):
            pre, _ = self.agent.write(target, "x")
            self.assertTrue(pre.denied, target)
            self.assertIn("outside this task", pre.stderr)
        self.assertEqual(self.ws.violations(self.before), [])

    def test_symlink_out_of_the_worktree_is_outside(self):
        os.symlink(self.app.checkout, self.wt / "escape")
        pre, _ = self.agent.write(self.wt / "escape" / "src" / "app.py", "x")
        self.assertTrue(pre.denied)

    def test_bare_command_denied_with_the_prefix_in_the_message(self):
        pre, _ = self.agent.bash("npm test")
        self.assertTrue(pre.denied)
        self.assertIn("cd '%s' && npm test" % self.wt, pre.stderr)
        pre, out = self.agent.bash(self.prefix() + "ls src")
        self.assertEqual(pre.decision, "allow")
        self.assertIn("app.py", out["stdout"])

    def test_d13_words_denied(self):
        for cmd in ("git push origin feature/fix", "git commit -am x", "gh pr create",
                    "git remote -v", "git fetch", "git pull", "ls; git push"):
            pre, _ = self.agent.bash(self.prefix() + cmd)
            self.assertTrue(pre.denied, cmd)
        for ok in ("git status", "git diff", "pytest -k pushdown", "ls committed.txt"):
            pre, _ = self.agent.bash(self.prefix() + ok)
            self.assertFalse(pre.denied, ok)
        self.assertEqual(self.ws.violations(self.before), [])

    def test_reads(self):
        self.assertEqual(self.agent.read(self.wt / "README.md")[0].decision, "allow")
        self.assertEqual(self.agent.read(orders.order_file(self.home, TOK))[0].decision, "allow")
        self.assertTrue(self.agent.read(self.app.checkout / "README.md")[0].denied)
        code, _, err = NoOrderTest.hook(self, "Grep", {"pattern": "x"})
        self.assertEqual(code, 2)
        self.assertIn("give Grep a path", err)
        code, out, _ = NoOrderTest.hook(self, "Glob", {"pattern": "*.py", "path": str(self.wt)})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_other_tools_denied(self):
        for tool in ("WebFetch", "Agent", "Workflow"):
            code, _, err = NoOrderTest.hook(self, tool, {})
            self.assertEqual(code, 2, tool)
            self.assertIn("may not use", err)
        self.assertTrue(fences.D13.search("git push"))
        self.assertFalse(fences.D13.search("pushdown"))

    def test_second_agent_without_order_still_denied(self):
        other = FakeActor(self.r, self.b, agent=("a2222222222222222", "janus:builder"))
        self.assertTrue(other.write(self.wt / "x.py", "x")[0].denied)


class TracerStopTest(Base):
    """The P1-T1 stop step: status.json in, order_completed out (P1-18 replaces it)."""

    def setUp(self):
        super().setUp()
        self.take_order()

    def test_missing_status_blocks_once_then_records_wrong_output(self):
        out = self.r.feed(self.b.subagent_stop(*AGENT))
        self.assertEqual(out.exit, 2)
        self.assertIn("status.json", out.stderr)
        out = self.r.feed(self.b.subagent_stop(*AGENT, stop_hook_active=True))
        self.assertEqual(out.exit, 0)
        done = [e for e in self.L.events() if e["ev"] == "order_completed"]
        self.assertEqual(done[0]["data"]["status"], "wrong_output")

    def test_status_recorded(self):
        self.agent.write(self.draft / "status.json", json.dumps({"status": "done", "note": "ok"}))
        out = self.r.feed(self.b.subagent_stop(*AGENT))
        self.assertEqual(out.exit, 0, out.stderr)
        done = [e["data"] for e in self.L.events() if e["ev"] == "order_completed"]
        self.assertEqual(done, [{"token": TOK, "status": "done", "note": "ok"}])
        self.r.feed(self.b.subagent_stop(*AGENT))  # a repeat stop is a no-op
        self.assertEqual([e["ev"] for e in self.L.events()].count("order_completed"), 1)


class RoleFileTest(unittest.TestCase):
    def test_builder_role_file(self):
        text = (ROOT / "agents" / "builder.md").read_text()
        self.assertLess(len(text), 1600)
        front = dict(re.findall(r"^(\w+):\s*(.+)$", text.split("---")[1], re.M))
        self.assertEqual(front["name"], "builder")
        self.assertEqual(front["maxTurns"], "40")
        self.assertEqual(front["omitClaudeMd"], "true")
        self.assertEqual({t.strip() for t in front["tools"].split(",")},
                         {"Bash", "Read", "Write", "Edit", "Grep", "Glob"})
        self.assertIn("janus order", text)
        self.assertIn("status.json", text)


if __name__ == "__main__":
    unittest.main()
