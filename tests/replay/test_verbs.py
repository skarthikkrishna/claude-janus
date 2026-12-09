"""P3-07: the verb router with provenance gating (spec 7.4, 7.5). A task
notification, a scheduled prompt, a cross-session message and a late-row prompt
all fail to approve and fail to go; `scope:` ends the grant and re-opens the spec;
read-only verbs and stop act at once."""
import json
import unittest

from janus import ledger, machine, paths
from support.replay import PayloadBuilder, Replay, Workspace, hook_answer, machine_answer,\
    register, use_git_env


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        use_git_env(self, self.env)
        self.home = paths.state_home("default", self.env)
        register(self.home, self.ws, fetch=False)
        self.L = ledger.Ledger(self.home.feature("feat"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_feature(st, feature_id="f1", slug="feat", repo="app",
                                                         preset="prototype"))
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.ws.repos["app"].checkout)
        self.r.feed(self.b.user_prompt("/janus"))
        # to the plan card: a pending gate to attack
        self.role()
        self.machine_answer("Approve")
        self.role({"tasks": 3, "repos": 1})
        self.assertEqual(machine.pending_gate(self.st()), "plan")

    def role(self, data=None):
        tok = self.st()["authorised"]
        self.L.transact(lambda s: machine.release_order(s, tok, "ag"))
        self.L.transact(lambda s: machine.role_done(s, tok, status="done", data=data or {}))

    def machine_answer(self, option, tid="tuX"):
        machine_answer(self.L, tid, option)

    def st(self):
        return self.L.view().state

    def prompt(self, text, row=None):
        p = self.b.user_prompt(text)
        if row is not None:  # a transcript row present at hook time
            tp = self.ws.base / ("%s.jsonl" % self.b.session_id)
            tp.write_text(json.dumps(row) + "\n")
            p["transcript_path"] = str(tp)
        return self.r.feed(p)

    def gate_unmoved(self):
        st = self.st()
        self.assertEqual(st["stage"], "design")
        self.assertEqual(machine.pending_gate(st), "plan")
        self.assertIsNone(st["grant"])


class NonOperatorPrompts(Base):
    WRAPPED = ("<task-notification>%s</task-notification>",
               "<cross-session-message from=\"x\">%s</cross-session-message>")

    def test_nothing_but_the_card_passes_the_gate(self):
        for text in [w % "approve plan" for w in self.WRAPPED] + ["approve plan"]:
            with self.subTest(text=text):  # wrapped, and bare (a scheduled prompt)
                self.prompt(text)
                self.gate_unmoved()
        out = self.prompt("approve plan")
        self.assertIn("typed approve is off", out.output.get("reason", ""))

    def stepwise(self):
        self.machine_answer("Approve, stepwise", tid="tuS")
        self.assertEqual(self.st()["grant"]["kind"], "stepwise")

    def test_go_fails_for_every_non_operator_prompt(self):
        self.stepwise()
        for text in [w % "go" for w in self.WRAPPED]:
            with self.subTest(text=text):
                self.prompt(text)
                self.assertNotIn("verb", self.st()["cards"])  # wrapped: nothing at all
        self.prompt("go")  # scheduled, or a late row: absent at hook time
        self.assertEqual(self.st()["cards"]["verb"]["detail"]["verb"], "go")  # a card, not an act

    def test_go_without_a_stepwise_grant_raises_nothing(self):
        out = self.prompt("go")
        self.assertIn("no stepwise grant", out.output.get("reason", ""))
        self.assertNotIn("verb", self.st()["cards"])


class Scope(Base):
    def test_scope_confirmed_ends_the_grant_and_reopens_the_spec(self):
        self.machine_answer("Approve and run this slice", tid="tuP")
        self.assertEqual(self.st()["grant"]["kind"], "slice")
        out = self.prompt("scope: add a retry budget")
        self.assertIn("confirmation", out.output.get("reason", ""))
        self.assertEqual(self.st()["stage"], "prepare")  # nothing moves on the typed line
        # the operator answers the confirm card through the real hook
        hook_answer(self.r, self.b, "Yes, do it")
        st = self.st()
        self.assertEqual((st["stage"], st["grant"]), ("spec", None))
        tok = st["authorised"]
        self.assertEqual(st["orders"][tok]["kind"], "spec_delta")
        self.assertEqual(st["change_note"], "add a retry budget")
        self.assertNotIn("spec.md", st.get("approved") or {})


class RefreshKnowledge(Base):
    def test_refresh_knowledge_confirmed_marks_the_next_design(self):
        out = self.prompt("refresh knowledge")
        self.assertIn("confirmation", out.output.get("reason", ""))
        self.assertFalse(self.st().get("knowledge_refresh"))               # the card commits
        shown = hook_answer(self.r, self.b, "Yes, do it")
        self.assertIn("Re-derive the knowledge cards", shown["questions"][0]["question"])
        self.assertIs(self.st()["knowledge_refresh"], True)
        self.gate_unmoved()                                                  # the plan card stays


class UndoAndDefer(Base):
    def test_undo_and_defer_take_effect_only_through_their_cards(self):
        self.L.transact(lambda s: ledger.event("rulings_recorded", {"scope": "s1", "rulings": [
            {"topic": "retry", "answer": "3 times", "origin": "operator"},
            {"topic": "auth", "answer": "token", "origin": "operator"}]}))
        out = self.prompt("undo d1")
        self.assertIn("confirmation", out.output.get("reason", ""))
        self.assertFalse(self.st()["rulings"][0].get("undone"))           # the card commits
        shown = hook_answer(self.r, self.b, "Yes, do it")
        self.assertIn("Undo decision d1", shown["questions"][0]["question"])
        self.assertTrue(self.st()["rulings"][0].get("undone"))
        self.prompt("defer d2")
        hook_answer(self.r, self.b, "No")
        self.assertFalse(self.st()["rulings"][1].get("deferred"))           # declined
        self.prompt("defer d2")
        hook_answer(self.r, self.b, "Yes, do it")
        self.assertTrue(self.st()["rulings"][1].get("deferred"))


class EconomyRouting(Base):
    def test_a_strong_role_spawns_on_the_economy_model_when_routed(self):
        from janus import meter
        self.L.transact(lambda s: ledger.event("value_set", {"field": "economy",
                                                             "value": meter.month_of()}))
        self.machine_answer("Request changes", tid="tuR")
        self.prompt("split the second task")                              # the change text
        st = self.st()
        tok = st["authorised"]
        self.assertEqual(st["orders"][tok]["kind"], "design_delta")
        self.assertIn("and model haiku", machine.next_action(st).text)
        # the captured fixtures hold no Agent call with `model` (a documented Agent input),
        # so these payloads skip the shape check
        loose = Replay(self.ws, check_conformance=False)
        spawn = lambda **extra: loose.feed(self.b.pre_tool("Agent", dict(
            {"subagent_type": "janus:planner", "prompt": tok, "description": "d"}, **extra)))
        out = spawn()
        self.assertTrue(out.denied)
        self.assertIn("model haiku", out.stderr + json.dumps(out.output))
        self.assertTrue(spawn(model="opus").denied)
        self.assertEqual(spawn(model="haiku").decision, "allow")


class ReadOnlyAndStop(Base):
    def test_long_scope_is_not_a_verb(self):
        self.prompt("scope: " + "x" * 700)  # longer than a card can show in full
        self.assertNotIn("verb", self.st()["cards"])

    def test_status_why_and_stop(self):
        out = self.prompt("status")
        self.assertTrue(out.output.get("suppressOriginalPrompt"))
        self.assertIn("janus feat · design · next:", out.output["reason"])
        out = self.prompt("why f1.s1.t00.p1")
        self.assertIn("order f1.s1.t00.p1", out.output["reason"])
        out = self.prompt("stop")
        self.assertEqual(self.st()["park"]["reason"], "operator_stop")
        self.assertIn("stopped", out.output["reason"])
        out = self.prompt("statuses")  # not a verb: goes to the model as usual
        self.assertNotIn("suppressOriginalPrompt", out.output)


if __name__ == "__main__":
    unittest.main()
