"""P1-19 replay: `recover` refused while the holder is live; `Finish the stop
pipeline` keeps the work; a stock agent type is denied; three denials park."""
import io
import json
import os
import sys
import unittest

from janus import checks, cli, fences, gitx, hook, ledger, machine, orders, paths, provision, store, workspace
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace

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
        ws = workspace.commit(self.home)
        ws["repos"][0]["fetch"]["enabled"] = False
        store.write_json(self.home.workspace_json, "workspace", ws)
        checks.stage(self.home, "app", [checks.make("app", "test", [sys.executable, "-c", "pass"])])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                                       checks_approved=True, text="greet"))
        provision.provision(self.env, self.home, self.L, "app",
                            gitx.rev(self.app.checkout, "refs/remotes/origin/main"))
        self.wt = self.home.worktree("fix", "app")
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.r.feed(self.b.user_prompt("/janus"))
        self.main = FakeActor(self.r, self.b)

    def st(self):
        return self.L.view().state

    def spawn_and_take(self):
        out = self.r.feed(self.b.pre_tool("Agent", {"subagent_type": "janus:builder", "prompt": TOK,
                                                    "description": "build"}))
        self.assertEqual(out.decision, "allow", out.stderr)
        self.r.feed(self.b.subagent_start(*AGENT))
        self.agent = FakeActor(self.r, self.b, agent=AGENT)
        pre, _ = self.agent.bash("janus order " + TOK)
        self.assertFalse(pre.denied, pre.stderr)

    def hook_main(self, tool, tool_input, **extra):
        p = self.b.pre_tool("Bash", {"command": "x", "description": "x"})
        p.update(tool_name=tool, tool_input=tool_input, **extra)
        return hook.run("PreToolUse", json.dumps(p), self.env)

    def recover(self):
        return self.main.bash("janus recover fix")

    def answer_card(self, option):
        tid = self.b.tool_use_id()
        q = {"questions": [{"question": "?", "header": "Q", "multiSelect": False,
                            "options": [{"label": "A", "description": ""}, {"label": "B", "description": ""}]}]}
        out = self.r.feed(self.b.pre_tool("AskUserQuestion", q, tool_use_id=tid))
        card = out.updated_input
        back = {"questions": card["questions"], "answers": {card["questions"][0]["question"]: option},
                "annotations": {}}
        self.r.feed(self.b.post_tool("AskUserQuestion", back, dict(back), tool_use_id=tid))
        return card


class RecoverTest(Base):
    def test_recover_refused_while_the_holder_is_live(self):
        self.spawn_and_take()
        pre, _ = self.recover()
        self.assertTrue(pre.denied)
        self.assertIn("still running", pre.stderr)

    def test_finish_the_stop_pipeline_keeps_the_work(self):
        self.spawn_and_take()
        self.agent.write(self.wt / "src" / "app.py", "def greet():\n    return 'hello'\n")
        self.agent.write(orders.draft_dir(self.home, TOK) / "status.json", json.dumps({"status": "done"}))
        # the agent dies without a SubagentStop reaching janus: drop it from the open list
        (self.ws.plugin_data / "agents" / (self.b.session_id + ".json")).write_text("{}")
        out = self.r.feed(self.b.user_prompt("where are we?"))
        self.assertIn("janus recover fix", out.output["hookSpecificOutput"]["additionalContext"])
        pre, _ = self.recover()
        self.assertFalse(pre.denied, pre.stderr)
        card = self.answer_card("Finish the stop pipeline")
        self.assertIn("stopped before janus finished", card["questions"][0]["question"])
        code, text = self.recover_cli_after()
        self.assertIn("stage diff_review", text)
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        self.assertEqual((self.wt / "src" / "app.py").read_text(), "def greet():\n    return 'hello'\n")
        self.assertEqual(len([e for e in self.L.events() if e["ev"] == "order_released"]), 1)

    def recover_cli_after(self):
        pre, _ = self.recover()
        self.assertFalse(pre.denied, pre.stderr)
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["recover", "fix"], environ=self.env, out=out, err=err)
        return code, out.getvalue()

    def test_roll_back_and_retry(self):
        self.spawn_and_take()
        self.agent.write(self.wt / "src" / "app.py", "half done\n")
        (self.ws.plugin_data / "agents" / (self.b.session_id + ".json")).write_text("{}")
        self.recover()
        self.answer_card("Roll back and retry")
        code, text = self.recover_cli_after()
        self.assertIn("next attempt f1.s0.t01.b2 is authorised", text)
        st = self.st()
        self.assertEqual((st["orders"][TOK]["status"], st["authorised"]), ("orphaned", "f1.s0.t01.b2"))
        self.assertEqual((self.wt / "src" / "app.py").read_text(), "def greet():\n    return 'hi'\n")
        self.assertIn("rollback_point", [e["ev"] for e in self.L.events()])

    def test_nothing_to_recover(self):
        pre, _ = self.recover()
        self.assertTrue(pre.denied)
        self.assertIn("no order is waiting", pre.stderr)


class AllowlistTest(Base):
    def test_stock_agent_type_denied(self):
        for sub in ("general-purpose", "Explore"):
            out = self.r.feed(self.b.pre_tool("Agent", {"subagent_type": sub, "prompt": TOK,
                                                        "description": "x"}))
            self.assertTrue(out.denied, sub)
            self.assertIn("only the authorised janus agent", out.stderr)
        out = self.r.feed(self.b.pre_tool("Agent", {"subagent_type": "janus:builder",
                                                    "prompt": "please build " + TOK, "description": "x"}))
        self.assertTrue(out.denied)  # the prompt must be the token and nothing else

    def test_main_thread_may_not_read_or_change_code(self):
        for pre, _ in (self.main.read(self.app.checkout / "README.md"),
                       self.main.write(self.app.checkout / "x.txt", "x"),
                       self.main.bash("ls")):
            self.assertTrue(pre.denied)
            self.assertIn("Next:", pre.stderr)
        self.assertFalse(self.main.bash("janus status")[0].denied)
        for cmd in ("janus status", "janus next fix", "janus card fix", "janus doctor"):
            self.assertEqual(self.main.bash(cmd)[0].decision, "allow", cmd)  # no prompt (7.7)

    def test_janus_lines_with_anything_else_are_denied(self):
        """P1-22 review: `\\s` and `$` let a second command ride on an allowed verb."""
        bad = ["janus status\nrm -rf /tmp/x", "janus status\rrm -rf /tmp/x",
               "janus status\trm", "janus status\n", "janus next fix\n",
               "janus status; rm -rf /tmp/x", "janus status && rm -rf /tmp/x",
               "janus next $(rm -rf /tmp/x)", "janus next `rm -rf /tmp/x`",
               "janus status > /tmp/x", "janus status < /tmp/x", "janus status | sh",
               "FOO=1 janus status", "janus prepare fix\nrm -rf /tmp/x",
               "janus next", "janus next fix extra", "janus status fix", "janus card",
               "janus doctor --rebaseline", "janus", "janus --version"]
        for cmd in bad:
            pre = self.main.bash(cmd)[0]
            self.assertNotEqual(pre.decision, "allow", repr(cmd))
            self.assertTrue(pre.denied, repr(cmd))
        from janus import requests, session
        self.assertIsNone(requests.parse("janus prepare fix\nrm -rf /tmp/x"))
        self.assertIsNone(requests.parse("janus prepare fix\n"))
        self.assertEqual(requests.parse("janus prepare fix"), ("prepare", ["fix"]))
        self.assertIsNone(requests.words("janus status\n"))
        root = str(self.ws.janus_home)
        self.assertTrue(session.touches_state_home(self.env, {
            "tool_name": "Bash", "tool_input": {"command": "janus status\nrm -rf " + root}}))
        self.assertEqual(self.main.read(self.home.feature("fix").ledger)[0].decision, "allow")

    def test_host_ui_tools_and_the_skill_pass(self):
        for tool, ti in (("mcp__ccd_turn__update_plan", {"items": []}),
                         ("mcp__ccd_turn__wrap_up", {"recap": "x"}), ("ToolSearch", {"query": "x"}),
                         ("Skill", {"skill": "janus"})):
            code, _, err = self.hook_main(tool, ti)
            self.assertEqual(code, 0, (tool, err))
        self.assertEqual(self.hook_main("Skill", {"skill": "other"})[0], 2)

    def test_workflow_resume_denied(self):
        code, _, err = self.hook_main("Workflow", {"scriptPath": "/x.js", "resumeFromRunId": "wf_x", "args": {}})
        self.assertEqual(code, 2)
        self.assertIn("janus next", err)

    def test_plan_mode_refused(self):
        code, _, err = self.hook_main("Bash", {"command": "janus status"}, permission_mode="plan")
        self.assertEqual(code, 2)
        self.assertIn("plan mode", err)

    def test_three_denials_of_the_same_rule_park(self):
        for i in range(2):
            self.assertTrue(self.main.bash("ls")[0].denied)
        self.assertIsNone(self.st()["park"])
        self.main.bash("cat README.md")
        st = self.st()
        self.assertEqual(st["park"]["reason"], "denials")

    def test_denials_reset_on_the_operators_next_prompt(self):
        self.main.bash("ls")
        self.main.bash("ls")
        self.r.feed(self.b.user_prompt("try something else"))  # a new prompt_id
        self.main.bash("ls")
        self.assertIsNone(self.st()["park"])

    def test_different_rules_do_not_add_up(self):
        self.main.bash("ls")
        self.main.read(self.app.checkout / "README.md")
        self.main.bash("ls")
        self.assertIsNone(self.st()["park"])


class TurnCapTest(Base):
    def test_turn_cap_denies_then_records_turn_cap(self):
        self.spawn_and_take()
        prefix = "cd '%s' && " % self.wt
        p = fences.turns_path(self.home, TOK)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(fences.TURN_CAPS["builder"]))
        pre, _ = self.agent.bash(prefix + "ls")
        self.assertTrue(pre.denied)
        self.assertIn("turn cap reached", pre.stderr)
        status = orders.draft_dir(self.home, TOK) / "status.json"
        pre, _ = self.agent.write(status, json.dumps({"status": "done"}))
        self.assertEqual(pre.decision, "allow")
        self.r.feed(self.b.subagent_stop(*AGENT))
        self.assertEqual(self.st()["park"]["reason"], "turn_cap")


if __name__ == "__main__":
    unittest.main()
