"""P1-06 replay: binding on /janus, leases, resume, detach, the unbound rule."""
import json
import os
import time
import unittest

from janus import ledger, machine, paths, session, store
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        self.pd = paths.plugin_data(self.env)
        self.app = self.ws.repos["app"]
        self.r = Replay(self.ws)

    def home(self):
        return paths.state_home("default", self.env)

    def register(self):
        home = self.home().ensure()
        store.write_json(home.workspace_json, "workspace", {"name": "default", "repos": []})
        return home

    def feature(self, slug, fid="f1"):
        L = ledger.Ledger(self.home().feature(slug), fold=machine.FOLD)
        L.transact(lambda st: machine.intake_small(st, feature_id=fid, slug=slug, repo="app",
                                                   checks_approved=True))
        return L

    def session(self):
        return PayloadBuilder(self.app.checkout)

    def context(self, outcome):
        return outcome.output.get("hookSpecificOutput", {}).get("additionalContext", "")


class BindTest(Base):
    def test_first_ever_janus_binds_with_nothing_bound_before(self):
        self.assertFalse((self.ws.plugin_data / "sessions").exists())
        b = self.session()
        out = self.r.feed(b.user_prompt("/janus fix the greeting"))
        self.assertEqual(out.exit, 0, out.stderr)
        self.assertIn("registration starts", self.context(out))
        lease = session.read_lease(self.pd, b.session_id)
        self.assertEqual((lease["workspace"], lease["feature"], lease["state"]),
                         ("default", None, "active"))
        self.assertEqual(lease["intake"], "fix the greeting")

    def test_namespaced_form_binds(self):
        b = self.session()
        self.r.feed(b.user_prompt("/janus:janus"))
        self.assertIsNotNone(session.read_lease(self.pd, b.session_id))

    def test_ordinary_prompt_does_not_bind(self):
        b = self.session()
        self.r.feed(b.user_prompt("please run /janus later"))
        self.assertIsNone(session.read_lease(self.pd, b.session_id))

    def test_binds_to_the_one_open_feature_and_records_it(self):
        self.register()
        L = self.feature("fix")
        b = self.session()
        out = self.r.feed(b.user_prompt("/janus"))
        self.assertIn("bound to fix", self.context(out))
        self.assertEqual(session.read_lease(self.pd, b.session_id)["feature"], "fix")
        self.assertEqual([e["ev"] for e in L.events()][-1], "bound")
        self.r.feed(b.user_prompt("/janus"))  # re-binding the same session records nothing new
        self.assertEqual([e["ev"] for e in L.events()].count("bound"), 1)

    def test_several_features_need_a_slug(self):
        self.register()
        self.feature("one", "f1")
        self.feature("two", "f2")
        b = self.session()
        out = self.r.feed(b.user_prompt("/janus"))
        self.assertIn("several open features", self.context(out))
        self.assertIsNone(session.read_lease(self.pd, b.session_id)["feature"])
        self.r.feed(b.user_prompt("/janus two"))
        self.assertEqual(session.read_lease(self.pd, b.session_id)["feature"], "two")

    def test_several_features_get_a_choosing_card(self):
        self.register()
        for n in range(1, 7):
            self.feature("f%d" % n, "id%d" % n)
        b = self.session()
        out = self.r.feed(b.user_prompt("/janus"))
        self.assertIn("a card asks which one", self.context(out))
        self.assertIn("call AskUserQuestion", self.context(out))
        tid = b.tool_use_id()
        q = {"questions": [{"question": "?", "header": "Go", "options": [
            {"label": "a", "description": ""}, {"label": "b", "description": ""}], "multiSelect": False}]}
        shown = self.r.feed(b.pre_tool("AskUserQuestion", q, tool_use_id=tid)).updated_input
        labels = [o["label"] for o in shown["questions"][0]["options"]]
        self.assertEqual(len(labels), 4)                                     # the four newest
        self.assertIn("2 older ones: type /janus <slug>", shown["questions"][0]["question"])
        q0 = shown["questions"][0]["question"]
        back = {"questions": shown["questions"], "answers": {q0: labels[1]}, "annotations": {}}
        self.r.feed(b.post_tool("AskUserQuestion", back, dict(back), tool_use_id=tid))
        lease = session.read_lease(self.pd, b.session_id)
        self.assertEqual((lease["feature"], lease["state"]), (labels[1], "active"))

    def test_new_stages_intake_even_with_an_open_feature(self):
        self.register()
        self.feature("fix")
        b = self.session()
        out = self.r.feed(b.user_prompt("/janus new add a flag"))
        self.assertIn("intake staged", self.context(out))
        self.assertIsNone(session.read_lease(self.pd, b.session_id)["feature"])
        W = ledger.Ledger(self.home().workspace_ledger(), fold=machine.FOLD).view().state
        self.assertEqual(W["cards"]["intake"]["detail"]["text"], "add a flag")
        self.assertIn("call AskUserQuestion", self.context(out))

    def test_finished_feature_is_not_open(self):
        self.register()
        L = self.feature("fix")
        L.transact(lambda st: machine.prepared(st, repo="app", ok=False, reason="env_blocked"))
        L.transact(lambda st: machine.show_card(st, "tu1"))
        L.transact(lambda st: machine.answer_card(st, "tu1", "Abandon"))
        self.assertEqual(session.open_features(self.home()), [])


class LeaseTest(Base):
    def test_resumed_session_is_still_bound(self):
        self.register()
        self.feature("fix")
        b = self.session()
        self.r.feed(b.user_prompt("/janus"))
        self.r.feed(b.stop())
        self.r.feed(b.session_end())
        self.assertIsNotNone(session.read_lease(self.pd, b.session_id))  # end keeps the lease
        out = self.r.feed(b.session_start(source="resume"))
        ctx = self.context(out)
        self.assertIn("feature fix (S, standard preset), stage prepare", ctx)
        self.assertIn("janus prepare fix", ctx)
        self.assertLessEqual(len(ctx), 3000)

    def test_unbound_session_start_is_silent(self):
        out = self.r.feed(self.session().session_start())
        self.assertEqual((out.exit, out.stdout), (0, ""))

    def test_live_holder_keeps_the_feature_and_newcomer_is_read_only(self):
        self.register()
        self.feature("fix")
        a, b = self.session(), self.session()
        self.r.feed(a.user_prompt("/janus"))
        out = self.r.feed(b.user_prompt("/janus"))
        self.assertIn("held by another live session", self.context(out))
        lb = session.read_lease(self.pd, b.session_id)  # P5-07: it asks on a takeover card
        self.assertEqual((lb.get("feature"), lb.get("takeover")), (None, "fix"))
        actor = FakeActor(self.r, b)
        pre, _ = actor.read(self.app.checkout / "README.md")
        self.assertTrue(pre.denied)
        self.assertEqual(session.read_lease(self.pd, a.session_id)["state"], "active")

    def test_stale_holder_loses_the_lease_without_a_card(self):
        self.register()
        L = self.feature("fix")
        a, b = self.session(), self.session()
        self.r.feed(a.user_prompt("/janus"))
        old = time.time() - session.STALE_S - 60
        for f in (self.ws.plugin_data / "heartbeat" / a.session_id).iterdir():
            os.utime(f, (old, old))
        self.r.feed(b.user_prompt("/janus"))
        self.assertEqual(session.read_lease(self.pd, b.session_id)["state"], "active")
        self.assertEqual(session.read_lease(self.pd, a.session_id)["state"], "detached")
        self.assertIn("lease_transferred", [e["ev"] for e in L.events()])
        # the old session now denies everything until it types /janus
        pre, _ = FakeActor(self.r, a).bash("ls")
        self.assertTrue(pre.denied)

    def test_two_janus_roots_do_not_share_a_lease(self):
        """Found by live tracer one: leases from different janus roots live in one
        plugin-data dir; same workspace name and slug must not collide."""
        self.register()
        self.feature("fix")
        a = self.session()
        self.r.feed(a.user_prompt("/janus"))
        other_root = self.ws.base / "janus-two"
        r2 = Replay(self.ws, env={"JANUS_HOME": str(other_root)})
        home2 = paths.state_home("default", r2.env).ensure()
        store.write_json(home2.workspace_json, "workspace", {"name": "default", "repos": []})
        ledger.Ledger(home2.feature("fix"), fold=machine.FOLD).transact(
            lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                            checks_approved=True))
        b = self.session()
        r2.feed(b.user_prompt("/janus"))
        self.assertEqual(session.read_lease(self.pd, b.session_id)["state"], "active")
        self.assertEqual(session.read_lease(self.pd, a.session_id)["state"], "active")
        self.assertEqual(session.read_lease(self.pd, b.session_id)["home"], str(home2.path))

    def test_open_agent_keeps_a_stale_lease(self):
        self.register()
        self.feature("fix")
        a, b = self.session(), self.session()
        self.r.feed(a.user_prompt("/janus"))
        self.r.feed(a.subagent_start("a0123456789abcdef", "janus:builder"))
        old = time.time() - session.STALE_S - 60
        for f in (self.ws.plugin_data / "heartbeat" / a.session_id).iterdir():
            os.utime(f, (old, old))
        self.r.feed(b.user_prompt("/janus"))
        self.assertIsNone(session.read_lease(self.pd, b.session_id).get("feature"))  # a card asks
        self.assertEqual(session.read_lease(self.pd, a.session_id)["state"], "active")
        self.r.feed(a.subagent_stop("a0123456789abcdef", "janus:builder"))
        self.assertEqual(session.open_agents(self.pd, a.session_id), {})


class UnboundRuleTest(Base):
    def test_unbound_session_cannot_write_the_state_home(self):
        home = self.register()
        b = self.session()
        actor = FakeActor(self.r, b)
        target = home.path / "features" / "x" / "ledger.jsonl"
        for pre, _ in (actor.write(target, "{}\n"),
                       actor.bash("echo x >> '%s'" % target),
                       actor.bash("rm -rf ~/.janus/default"),
                       actor.bash("rm -rf ~/.janus"),
                       actor.bash("echo hi > $JANUS_HOME/x")):
            self.assertTrue(pre.denied, pre)
        self.assertFalse(target.exists())
        self.assertIsNone(session.read_lease(self.pd, b.session_id))

    def test_janus_verbs_and_reads_are_allowed(self):
        home = self.register()
        actor = FakeActor(self.r, self.session())
        pre, _ = actor.read(home.workspace_json)
        self.assertFalse(pre.denied)
        pre, _ = actor.bash("janus status")
        self.assertFalse(pre.denied)
        pre, _ = actor.bash("ls ~/claude-janus/.janusrc-not ; echo .janusx")
        self.assertFalse(pre.denied)

    def test_relative_path_resolved_against_cwd(self):
        self.register()
        b = PayloadBuilder(self.ws.janus_home)
        out = self.r.feed(b.pre_tool("Write", {"file_path": "default/x.json", "content": "{}"}))
        self.assertTrue(out.denied)

    def test_ordinary_work_untouched_and_footprint_holds(self):
        before = self.ws.inventory()
        actor = FakeActor(self.r, self.session())
        pre, _ = actor.read(self.app.checkout / "README.md")
        self.assertFalse(pre.denied)
        self.r.feed(actor.b.user_prompt("/janus fix it"))
        self.assertEqual(self.ws.violations(before), [])


if __name__ == "__main__":
    unittest.main()
