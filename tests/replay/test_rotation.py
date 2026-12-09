"""P5-06 / P5-07: past the hard threshold a spawn is denied in that session; a new
session's /janus moves the lease with no card and gets a ledger summary within its
size and the same next action; a live, non-transferable holder needs the takeover
card, after which the old session denies everything."""
import json

from janus import hook, ledger, machine, session
from support.replay import PayloadBuilder
from tests.replay.test_small_path import Base


class Rotation(Base):
    def to_prepare(self):
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.card("Approve")
        self.prepare()
        return self.st()["authorised"]

    def spawn(self, b, tok):
        return self.r.feed(b.pre_tool("Agent", {"subagent_type": "janus:builder", "prompt": tok,
                                                "description": "build"}))

    def test_hard_threshold_then_a_new_session(self):
        tok = self.to_prepare()
        sid = self.b.session_id
        # what the UserPromptSubmit hook does past the hard threshold (15)
        self.L().transact(lambda s: ledger.event("rotation_required", {"text": "past", "session": sid}))
        from janus import paths
        pd = paths.PluginData(self.ws.plugin_data)
        session.write_lease(pd, sid, **dict(self.lease(), transferable=True))
        out = self.spawn(self.b, tok)
        self.assertTrue(out.denied)
        self.assertIn("past the hard threshold", out.stderr)
        before = machine.next_action(self.st()).text
        # a new session: /janus rehydrates from the ledger and takes the lease, no card
        b2 = PayloadBuilder(self.app.checkout)
        out = self.r.feed(b2.user_prompt("/janus"))
        ctx = out.output["hookSpecificOutput"]["additionalContext"]
        self.assertLess(len(ctx), 3000)
        self.assertIn(before, ctx)
        self.assertEqual(session.read_lease(pd, sid)["state"], "detached")
        self.assertEqual(session.read_lease(pd, b2.session_id)["state"], "active")
        self.assertIn("lease_transferred", [e["ev"] for e in self.L().events()])
        self.assertEqual(self.spawn(b2, tok).decision, "allow")
        self.assertTrue(self.r.feed(self.b.pre_tool("Bash", {"command": "ls", "description": "x"})).denied)


class Compaction(Rotation):
    def test_a_compaction_is_said_once_at_the_next_prompt(self):
        self.to_prepare()
        raw = json.dumps({"session_id": self.b.session_id, "hook_event_name": "PreCompact",
                          "trigger": "auto"})
        self.assertEqual(hook.run("PreCompact", raw, self.ws.env())[0], 0)
        self.assertIn("context was compacted", self.context(self.prompt("how is it going")))
        self.assertNotIn("compacted", self.context(self.prompt("and now")))


class Takeover(Rotation):
    def test_a_live_holder_needs_the_takeover_card(self):
        tok = self.to_prepare()
        from janus import paths
        pd = paths.PluginData(self.ws.plugin_data)
        a = self.b
        self.r.feed(a.stop())  # a heartbeat: session A is live
        b2 = PayloadBuilder(self.app.checkout)
        out = self.r.feed(b2.user_prompt("/janus"))
        self.assertIn("takeover card", out.output["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(session.read_lease(pd, a.session_id)["state"], "active")
        self.b = b2                                # B answers its card
        card, _ = self.card("Take over")
        self.assertEqual(card["questions"][0]["options"][0]["label"], "Take over")
        self.assertEqual(session.read_lease(pd, a.session_id)["state"], "detached")
        self.assertEqual(session.read_lease(pd, b2.session_id)["feature"], self.st()["slug"])
        # the old session denies everything; the new one works
        self.assertTrue(self.r.feed(a.pre_tool("Bash", {"command": "janus status", "description": "x"})).denied)
        self.assertEqual(self.spawn(b2, tok).decision, "allow")
