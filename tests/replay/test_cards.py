"""P1-13 replay: an answer with no card_shown is discarded; an answer after an
artifact edit is discarded; free text never approves; no answer leaves the gate
pending and nothing re-asks."""
import io
import json
import os
import unittest

from janus import cards, doctor, ledger, machine, paths, render, store, workspace
from support.replay import PayloadBuilder, Replay, Workspace

MODEL_Q = {"questions": [{"question": "Shall I go ahead?", "header": "Go",
                          "options": [{"label": "Yes", "description": ""},
                                      {"label": "No", "description": ""}],
                          "multiSelect": False}]}


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        self.saved = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
        os.environ.update(GIT_CONFIG_GLOBAL=self.env["GIT_CONFIG_GLOBAL"], GIT_CONFIG_NOSYSTEM="1")
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in self.saved.items()])
        self.home = paths.state_home("default", self.env)
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.ws.repos["app"].checkout)

    def feature_in_setup(self):
        workspace.start_registration(self.home, [self.ws.base / "src"], network=False)
        workspace.commit(self.home)
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix",
                                                       repo="app", checks_approved=False))
        self.r.feed(self.b.user_prompt("/janus"))

    def ask(self, tool_input=MODEL_Q):
        """The main session calls AskUserQuestion; returns (outcome, tool_use_id)."""
        tid = self.b.tool_use_id()
        out = self.r.feed(self.b.pre_tool("AskUserQuestion", tool_input, tool_use_id=tid))
        return out, tid

    def answer(self, tid, shown_input, value):
        """The PostToolUse as the platform sends it (P1-T2, live): the tool input comes
        back with `answers` and `annotations` added beside the questions."""
        q0 = shown_input["questions"][0]["question"]
        answers = {} if value is None else {q0: value}
        back = {"questions": shown_input["questions"], "answers": answers, "annotations": {}}
        return self.r.feed(self.b.post_tool("AskUserQuestion", back, dict(back), tool_use_id=tid))

    def state(self, L=None):
        return (L or self.L).view().state

    def evs(self, L=None):
        return [e["ev"] for e in (L or self.L).events()]


class RoundTripTest(Base):
    def test_card_replaces_the_question_and_a_click_passes_the_gate(self):
        self.feature_in_setup()
        out, tid = self.ask()
        self.assertFalse(out.denied, out.stderr)
        self.assertIsNone(out.decision)  # updatedInput only, never "allow" (probe 0.2)
        card = out.updated_input
        self.assertEqual(card["questions"][0]["header"], "Setup")
        self.assertEqual([o["label"] for o in card["questions"][0]["options"]], ["Approve", "Not now"])
        self.assertEqual(self.state()["cards"]["setup"]["status"], "shown")
        self.answer(tid, card, "Approve")
        self.assertEqual(self.state()["stage"], "prepare")
        self.assertIn("gate_passed", self.evs())

    def test_no_card_pending_denies_the_question(self):
        self.feature_in_setup()
        out, tid = self.ask()
        self.answer(tid, out.updated_input, "Approve")
        out, _ = self.ask()
        self.assertTrue(out.denied)
        self.assertIn("no janus card is pending", out.stderr)

    def test_unbound_session_question_untouched(self):
        out, _ = self.ask()
        self.assertEqual((out.exit, out.stdout), (0, ""))


class ProofTest(Base):
    def test_answer_with_no_card_shown_is_discarded(self):
        self.feature_in_setup()
        # a PostToolUse for a question the hook never showed (made-up tool_use_id)
        self.answer("toolu_never_shown", MODEL_Q, "Yes")
        self.assertEqual(self.state()["stage"], "setup")
        self.assertNotIn("card_answered", self.evs())
        # and the shown card, answered with the model's own input instead of the card
        out, tid = self.ask()
        self.answer(tid, MODEL_Q, "Approve")
        self.assertNotIn("card_answered", self.evs())
        self.assertEqual(self.state()["cards"]["setup"]["status"], "unanswered")

    def test_answer_after_an_artifact_edit_is_discarded(self):
        self.r.feed(self.b.user_prompt("/janus"))  # no workspace: the register card is issued
        out, tid = self.ask()
        card = out.updated_input
        self.assertEqual(card["questions"][0]["header"], "Register")
        workspace.stage_set(self.home, "role", "library", "app")  # the draft changes
        self.answer(tid, card, "Register these")
        WL = ledger.Ledger(self.home.workspace_ledger(), fold=machine.FOLD)
        self.assertIn("card_voided", self.evs(WL))
        self.assertNotIn("gate_passed", self.evs(WL))

    def test_free_text_never_approves(self):
        self.feature_in_setup()
        out, tid = self.ask()
        self.answer(tid, out.updated_input, "yes, approve it please")
        self.assertNotIn("card_answered", self.evs())
        self.assertEqual(self.state()["stage"], "setup")
        # on a card with Request changes, free text is a change request, never an approval
        self.r.feed(self.b.user_prompt("go on"))
        out, tid = self.ask()
        self.answer(tid, out.updated_input, "Approve")
        L = self.L
        L.transact(lambda st: machine.prepared(st, repo="app", ok=True))
        L.transact(lambda st: machine.release_order(st, "f1.s0.t01.b1", "ag"))
        L.transact(lambda st: machine.order_done(st, "f1.s0.t01.b1", status="done",
                                                  checks_green=True, reconciled=True))
        out, tid = self.ask()
        self.answer(tid, out.updated_input, "looks good but rename x")
        st = self.state()
        self.assertEqual(st["cards"]["diff"]["option"], "Request changes")
        self.assertEqual(st["stage"], "build")

    def test_no_answer_leaves_the_gate_pending_and_nothing_reasks(self):
        self.feature_in_setup()
        out, tid = self.ask()
        self.answer(tid, out.updated_input, None)              # answers {}
        st = self.state()
        self.assertEqual((st["stage"], st["cards"]["setup"]["status"]), ("setup", "unanswered"))
        self.assertEqual(machine.next_action(st).who, "operator")
        self.r.feed(self.b.stop())                             # the session goes idle
        self.r.feed(self.b.user_prompt("<task-notification>agent done</task-notification>"))
        again, _ = self.ask()                                   # the model tries anyway
        self.assertTrue(again.denied)
        self.assertEqual(self.state()["cards"]["setup"]["epoch"], 1)
        out = self.r.feed(self.b.user_prompt("ok, ask me again"))  # the operator speaks
        self.assertIn("janus next:", out.output["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.state()["cards"]["setup"]["epoch"], 2)
        out, tid = self.ask()
        self.answer(tid, out.updated_input, "[No preference]")  # desktop's dismissal
        self.assertEqual(self.state()["cards"]["setup"]["status"], "unanswered")

    def test_terminal_dismissal_waits_for_the_operator(self):
        self.feature_in_setup()
        out, tid = self.ask()                     # Esc on terminal: no PostToolUse at all
        again, _ = self.ask()
        self.assertTrue(again.denied)
        self.assertIn("already on screen", again.stderr)
        self.r.feed(self.b.user_prompt("show it again"))
        out, tid = self.ask()
        self.assertFalse(out.denied)
        self.answer(tid, out.updated_input, "Approve")
        self.assertEqual(self.state()["stage"], "prepare")


class KindTest(Base):
    def test_every_kind_builds_within_the_limits(self):
        recs = [
            {"kind": "register", "labels": ["Register these", "Not now"],
             "detail": {"rows": [{"id": "r%d" % i, "remote": "github.com/a/r%d" % i,
                                  "default_branch": "main", "role": "service", "needs": []}
                                 for i in range(40)]}},
            {"kind": "intake", "labels": ["Small fix", "Feature"],
             "detail": {"text": "fix the thing " * 100, "repo": "app", "in_place_branch": "topic"}},
            {"kind": "setup", "labels": ["Approve", "Not now"],
             "detail": {"repo": "app", "checks": [["npm", "test"], ["npm", "run", "lint"]]}},
            {"kind": "diff", "labels": list(machine.LABELS["diff"]),
             "detail": {"files": [("a.py", 1, 2)], "branch": "feature/x", "message": "Fix"}},
            {"kind": "park", "labels": machine.park_labels("fetch_stale", {"age": "3h"}),
             "detail": {"reason": "fetch_stale", "stage": "prepare", "age": "3h"}},
            {"kind": "confirm", "labels": ["Yes", "No"], "detail": {"text": "Leave janus?"}},
            {"kind": "spec", "labels": list(machine.LABELS["spec"]),
             "detail": {"title": "Retry budget", "requirements": 9, "lines": 80, "path": "/x/spec.md"}},
            {"kind": "plan", "labels": list(machine.LABELS["plan"]),
             "detail": {"slice": 1, "tasks": 12, "size": "M", "path": "/x/design.md"}},
            {"kind": "slice", "labels": ["Approve and commit"] + list(machine.LABELS["slice"]),
             "detail": {"slice": 2, "tasks": ["t01", "t02"], "worktree": "/w", "branch": "feature/x"}},
            {"kind": "challenge", "labels": ["Fail closed", "Fail open", "You decide"],
             "detail": {"questions": [
                 {"header": "Q1", "question": "Redis down?", "options": ["Fail closed", "Fail open", "You decide"]},
                 {"header": "More", "question": "Six more items.", "options": [
                     "Accept all recommendations", "Go through them"]}]}},
        ]
        for rec in recs:
            doc = cards.build(rec, machine.FOLD.initial())
            render.validate(doc)
        intake = cards.build(recs[1], {})
        self.assertEqual([q["header"] for q in intake["questions"]],
                         ["Size", "Preset", "Delegation", "Where"])

    def test_fetch_stale_park_options(self):
        self.feature_in_setup()
        out, tid = self.ask()
        self.answer(tid, out.updated_input, "Approve")
        self.L.transact(lambda st: machine.prepared(st, repo="app", ok=False, reason="fetch_stale",
                                                    detail={"age": "3h"}))
        out, tid = self.ask()
        labels = [o["label"] for o in out.updated_input["questions"][0]["options"]]
        self.assertEqual(labels, ["Try again", "Use the base fetched 3h ago", "Abandon"])
        self.assertIn("Last good fetch: 3h ago.", out.updated_input["questions"][0]["question"])
        self.answer(tid, out.updated_input, "Use the base fetched 3h ago")
        st = self.state()
        self.assertEqual((st["stage"], st["park"], st["park_choice"]),
                         ("prepare", None, "Use the base fetched 3h ago"))


class DoctorTest(Base):
    def test_answer_timeout_check(self):
        cfg = self.ws.base / "cfg"
        cfg.mkdir()
        env = {"CLAUDE_CONFIG_DIR": str(cfg)}
        self.assertEqual(doctor.check_answer_timeout(env)[0], doctor.OK)
        (cfg / "settings.json").write_text(json.dumps({"askUserQuestionTimeout": 60}))
        status, text = doctor.check_answer_timeout(env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("settings.json", text)


if __name__ == "__main__":
    unittest.main()


class FeatureGateTest(Base):
    """P3-01: the spec card through the real hook; approving keeps the approved copy."""

    def test_spec_card_round_trip_keeps_the_approved_copy(self):
        workspace.start_registration(self.home, [self.ws.base / "src"], network=False)
        workspace.commit(self.home)
        L = ledger.Ledger(self.home.feature("feat"), fold=machine.FOLD)
        L.transact(lambda st: machine.intake_feature(st, feature_id="f1", slug="feat", repo="app",
                                                     preset="prototype"))
        self.r.feed(self.b.user_prompt("/janus"))
        fp = self.home.feature("feat")
        store.write_text(fp.spec, "# Retry budget\n\nR1: retries stop at 3.\nR2: a budget per key.\n")
        tok = L.view().state["authorised"]
        L.transact(lambda st: machine.release_order(st, tok, "ag"))
        L.transact(lambda st: machine.role_done(st, tok, status="done"))
        self.assertEqual(machine.pending_gate(L.view().state), "spec")
        out, tid = self.ask()
        self.assertFalse(out.denied, out.stderr)
        card = out.updated_input
        self.assertEqual(card["questions"][0]["header"], "Spec")
        self.assertIn("2 requirements", card["questions"][0]["question"])
        self.answer(tid, card, "Approve")
        st = L.view().state
        self.assertEqual(st["stage"], "design")
        self.assertIn("spec.md", st["approved"])
        kept = self.home.local("approved", "feat") / "spec.md"
        self.assertEqual(kept.read_text(), fp.spec.read_text())
