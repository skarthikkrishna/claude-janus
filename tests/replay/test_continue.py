"""P5-04: the main session's Stop continues it while `next` is its own job, at most
five times per operator prompt, and never while it waits for the operator or an agent."""
import json

from tests.replay.test_small_path import Base


class Continuation(Base):
    def stop(self):
        return self.r.feed(self.b.stop())

    def test_bounded_and_never_on_a_wait(self):
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.card("Approve")                                    # setup: stage prepare
        self.assertEqual(self.st()["stage"], "prepare")
        self.prompt("carry on")
        outs = [self.stop() for _ in range(7)]
        blocked = [o for o in outs if o.exit == 2]
        self.assertEqual(len(blocked), 5)                       # the bound holds
        self.assertIn("janus prepare", blocked[0].stderr)
        self.prompt("carry on")                                 # a new prompt: a new count
        self.assertEqual(self.stop().exit, 2)
        self.prepare()
        tok = self.st()["authorised"]                           # main's job: spawn the builder
        self.assertEqual(self.stop().exit, 2)
        # the builder is live: waiting for an agent never continues
        self.r.feed(self.b.pre_tool("Agent", {"subagent_type": "janus:builder", "prompt": tok,
                                              "description": "build"}))
        from support.replay import FakeActor
        from tests.replay.test_small_path import AGENT
        self.r.feed(self.b.subagent_start(*AGENT))
        FakeActor(self.r, self.b, agent=AGENT).bash("janus order " + tok)
        self.prompt("and now")
        self.assertEqual(self.stop().exit, 0)
        agent = FakeActor(self.r, self.b, agent=AGENT)
        wt = self.home.worktree(self.st()["slug"], "app")
        agent.write(wt / "src" / "app.py", "def greet():\n    return 'hello'\n")
        from janus import orders
        agent.write(orders.draft_dir(self.home, tok) / "status.json",
                    json.dumps({"status": "done", "note": "ok"}))
        self.r.feed(self.b.subagent_stop(*AGENT))
        self.assertEqual(self.st()["stage"], "diff_review")
        self.prompt("ok")
        self.assertEqual(self.stop().exit, 2)                   # main: call AskUserQuestion
        tid = self.b.tool_use_id()
        self.r.feed(self.b.pre_tool("AskUserQuestion", {"questions": [{"question": "?", "header": "Go",
            "multiSelect": False, "options": [{"label": "a", "description": ""},
                                              {"label": "b", "description": ""}]}]}, tool_use_id=tid))
        self.assertEqual(self.stop().exit, 0)                   # the card is on screen: wait
