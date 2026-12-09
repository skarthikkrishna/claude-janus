"""P1-05: the small-path machine. Unit tests per row, and the property test:
random cause sequences never reach a stage with no legal next action, never pass
a gate without card_shown and card_answered, never have two released orders,
and every transition is a row of TABLE."""
import copy
import random
import tempfile
import unittest

from janus import decisions, ledger, machine, parks, paths, tokens
from janus.machine import Refused



# Tables 6.1 and 6.2 as data: (stage, cause) -> stages it may lead to. "parked" means
# a park wrapping the stage; a park's Resume returns to the stage it wrapped. This is
# the specification the property test holds machine.py's guards to: every transition
# they produce is a row here, and every row is reached.
TABLE = {
    (None, "intake"): {"setup", "prepare"},
    ("setup", "card:Approve"): {"prepare"},
    ("setup", "card:Not now"): {"parked"},
    # a slice opened with nothing left to build ends at once (its card, or ship prep)
    ("prepare", "prepared"): {"build", "parked", "slice_ready", "ship_prep", "unrequested"},
    ("build", "release"): {"build"},
    ("build", "order_done"): {"diff_review", "parked", "build", "slice_ready", "ship_prep"},
    ("build", "judge_done"): {"diff_review", "build", "parked", "slice_ready", "ship_prep"},
    ("build", "go"): {"build", "slice_ready", "ship_prep", "parked"},
    # 23.6: a slice is closed in code: its card, ship prep, the next slice, a delta, or
    # (still in build) the reviewer's one pass for what nobody asked for
    ("build", "closed"): {"build", "prepare", "slice_ready", "ship_prep", "design"},
    ("ship_prep", "card:Commit for me"): {"ship_prep"},
    ("ship_prep", "card:I'll commit"): {"ship_prep"},
    ("ship_prep", "card:Park"): {"parked"},
    # stays in diff_review (card re-issued) while a main-checkout change is unacknowledged
    ("diff_review", "card:Approve"): {"ship_prep", "diff_review"},
    ("diff_review", "card:Approve and commit"): {"ship_prep", "diff_review"},
    ("diff_review", "card:Request changes"): {"build"},
    ("diff_review", "card:Park"): {"parked"},
    # 23.3: the next slice builds at once (prepare first when its repo is new)
    ("ship_prep", "commit_seen"): {"done", "parked", "build", "prepare", "awaiting_external",
                                   "slice_ready", "unrequested"},
    # provider first (6.2, P6-05)
    # 13.5: the answer waits for a later fetch (`janus prepare`), then the next slice opens
    ("awaiting_external", "card:Released"): {"awaiting_external"},
    ("awaiting_external", "card:Released, no pin change needed"): {"awaiting_external"},
    ("awaiting_external", "release_fetched"): {"build", "prepare", "slice_ready", "unrequested"},
    ("awaiting_external", "card:Park"): {"parked"},
    ("awaiting_external", "release_seen"): {"build", "prepare", "slice_ready", "unrequested"},
    ("ship_prep", "commit_failed"): {"parked"},
    ("ship_prep", "commit_blocked"): {"parked"},
    ("ship_prep", "commit_detected"): {"ship_prep"},
    ("ship_prep", "message_changed"): {"diff_review"},
    ("parked", "commit_seen"): {"done", "parked", "design", "awaiting_external"},
    ("parked", "commit_detected"): {"ship_prep"},
    ("parked", "card:Resume"): {"setup", "prepare", "build", "diff_review", "ship_prep",
                                "spec", "design", "slice_ready", "awaiting_external"},
    ("parked", "card:Abandon"): {"abandoned"},
    ("parked", "card:Edit the recipe"): {"setup"},
    ("parked", "card:" + parks.RAISE_CAP): {"diff_review"},
    ("parked", "card:Accept as is"): {"diff_review"},
    ("parked", "card:Raise the time box"): {"setup"},
    ("parked", "card:Re-size to a feature"): {"spec"},
    ("parked", "card:Add pointers"): {"design"},
    ("parked", "card:Split the task"): {"design"},
    ("build", "reevaluated"): {"diff_review", "parked", "build", "slice_ready", "ship_prep"},
    ("build", "retry_builder"): {"build"},
    ("build", "hand_edit"): {"build"},
    ("build", "card:Adopt my edit"): {"build"},
    ("build", "card:Exclude it"): {"build"},
    ("build", "change_note"): {"build"},
    ("build", "card:challenge"): {"build"},  # a needs_decision ruled: builder n+1
    # feature path (6.2) through the plan card
    (None, "intake_feature"): {"spec"},
    # a role's result recorded while parked, or in build (the judge's goes through
    # judge_done): nothing moves but a turn cap or wrong output parking
    ("parked", "role_done"): {"parked"},
    ("build", "role_done"): {"build", "parked", "slice_ready", "design", "ship_prep"},  # unrequested
    ("spec", "release"): {"spec"},
    ("spec", "role_done"): {"spec", "parked"},
    ("spec", "card:challenge"): {"spec"},
    ("spec", "card:Approve"): {"design"},
    ("spec", "card:Request changes"): {"spec"},
    ("spec", "card:Park"): {"parked"},
    ("spec", "change_note"): {"spec"},
    ("design", "release"): {"design"},
    ("design", "role_done"): {"design", "parked"},
    ("design", "card:challenge"): {"design"},
    ("design", "card:Approve and run to ship prep"): {"build", "prepare"},
    ("design", "card:Approve and run this slice"): {"build", "prepare"},
    ("design", "card:Approve, stepwise"): {"build", "prepare"},
    # slices (6.2, P5-01)
    ("slice_ready", "card:Approve"): {"build", "prepare", "ship_prep", "slice_ready", "unrequested"},
    ("slice_ready", "card:Approve and commit"): {"ship_prep"},
    ("slice_ready", "card:Request changes"): {"design"},
    ("slice_ready", "card:Park"): {"parked"},
    ("design", "card:Request changes"): {"design"},
    ("design", "change_note"): {"design"},
    # `scope: <text>` confirmed (7.5): back to the spec with a planner delta
    ("spec", "scope"): {"spec"},
    ("design", "scope"): {"spec"},
    ("build", "scope"): {"spec"},
    ("parked", "scope"): {"spec"},
    ("prepare", "scope"): {"spec"},
    ("slice_ready", "scope"): {"spec"},
    ("ship_prep", "scope"): {"spec"},
}


def grant_tokens(args):
    """The tokens slice.js asks for, from grant_args' compact form (tests and doctor)."""
    out = []
    for st in args["steps"]:
        built, judged = st.startswith("="), st.endswith("-")
        tid, n = st.strip("=-").rsplit(".", 1)
        t, n = "{}.{}".format(args["scope"], tid), int(n)
        out.append({"b": None if built else f"{t}.b{n}",
                    "j": f"{t}.j{n}" if args["judge"] and not judged else None,
                    "rb": f"{t}.b{n + 1}" if args["judge"] else None,
                    "rj": f"{t}.j{n + 1}" if args["judge"] else None})
    return out


def answer_cause(gate, option):
    """The TABLE cause for a card answer: every park option but Abandon resumes."""
    if gate == "park" and parks.PARK_OPTIONS.get(option) != "redirect":
        return "card:Resume"
    if gate == "challenge":
        return "card:challenge"
    return f"card:{option}"

class Sim:
    """In-memory ledger: apply guard output with sequence numbers, keep the log."""

    def __init__(self):
        self.state, self.log = machine.FOLD.initial(), []

    def do(self, guard, *a, **kw):
        evs = guard(copy.deepcopy(self.state), *a, **kw)
        for e in evs:
            e = dict(e, seq=len(self.log) + 1)
            self.log.append(e)
            self.state = machine.apply(self.state, e)
        return evs

    def answer(self, option, tid="tu1"):
        self.do(machine.show_card, tid)
        return self.do(machine.answer_card, tid, option)

    def names(self, evs):
        return [e["ev"] for e in evs]


def start(checks=True, preset="standard"):
    s = Sim()
    s.do(machine.intake_small, feature_id="f1", slug="fix", repo="app", checks_approved=checks,
         preset=preset)
    return s


def to_diff(s):
    s.do(machine.prepared, repo="app", ok=True)
    tok = s.state["authorised"]
    s.do(machine.release_order, tok, "ag1")
    s.do(machine.order_done, tok, status="done", checks_green=True, reconciled=True, files=1, lines=3)
    return s


class SmallPathTest(unittest.TestCase):
    def test_happy_path_with_commit_for_me(self):
        s = start(checks=False)
        self.assertEqual(s.state["stage"], "setup")
        self.assertEqual(machine.next_action(s.state).verb, "AskUserQuestion")
        s.answer("Approve")
        self.assertEqual(s.state["stage"], "prepare")
        self.assertEqual(machine.next_action(s.state).verb, "janus prepare")
        s.do(machine.prepared, repo="app", ok=True)
        self.assertEqual(s.state["authorised"], "f1.s0.t01.b1")
        self.assertEqual(machine.next_action(s.state).text, "spawn janus:builder with prompt f1.s0.t01.b1")
        s.do(machine.release_order, "f1.s0.t01.b1", "ag1")
        self.assertEqual(machine.next_action(s.state).who, "agent")
        s.do(machine.order_done, "f1.s0.t01.b1", status="done", checks_green=True, reconciled=True)
        self.assertEqual(s.state["stage"], "diff_review")
        s.answer("Approve and commit", "tu2")
        self.assertEqual((s.state["stage"], s.state["commit_requested"]), ("ship_prep", True))
        self.assertEqual(machine.next_action(s.state).verb, "janus commit")
        s.do(machine.commit_seen, repo="app", commit="abc", tree_matches=True)
        self.assertEqual(s.state["stage"], "done")
        self.assertEqual(s.log[-2]["data"]["by"], "janus")
        self.assertEqual(machine.next_action(s.state).who, "none")

    def test_operator_commits(self):
        s = to_diff(start())
        s.answer("Approve")
        self.assertEqual(machine.next_action(s.state).who, "operator")
        s.do(machine.commit_seen, repo="app", commit="abc", tree_matches=True)
        self.assertEqual(s.log[-2]["data"]["by"], "operator")

    def test_request_changes_click_waits_for_the_note_then_authorises_attempt_two(self):
        s = to_diff(start())
        s.answer("Request changes")
        self.assertEqual((s.state["stage"], s.state["authorised"]), ("build", None))
        self.assertEqual(machine.next_action(s.state).who, "operator")
        with self.assertRaises(Refused):
            s.do(machine.stage_note, "  ")
        s.do(machine.stage_note, "say hello, not hi")
        self.assertEqual((s.state["authorised"], s.state["change_note"]),
                         ("f1.s0.t01.b2", "say hello, not hi"))
        with self.assertRaises(Refused):
            s.do(machine.release_order, "f1.s0.t01.b1", "ag2")
        with self.assertRaises(Refused):
            s.do(machine.stage_note, "again")

    def test_request_changes_as_typed_text_authorises_at_once(self):
        s = to_diff(start())
        s.do(machine.show_card, "tu1")
        s.do(machine.answer_card, "tu1", "use a constant", answers={"Diff": "use a constant"})
        self.assertEqual((s.state["authorised"], s.state["change_note"]),
                         ("f1.s0.t01.b2", "use a constant"))

    def test_over_caps_parks_resize(self):
        s = start()
        s.do(machine.prepared, repo="app", ok=True)
        s.do(machine.release_order, "f1.s0.t01.b1", "ag1")
        s.do(machine.order_done, "f1.s0.t01.b1", status="done", checks_green=True,
             reconciled=True, files=2, lines=200)
        self.assertEqual(s.state["park"], {"reason": "resize", "stage": "build"})
        self.assertEqual(s.state["cards"]["park"]["labels"],
                         ["Raise the cap for this change", "Re-size to a feature", "Abandon"])
        self.assertEqual(s.state["evaluated"]["lines"], 200)  # the diff is kept
        s.answer("Raise the cap for this change")
        self.assertEqual((s.state["stage"], s.state["park"]), ("diff_review", None))
        self.assertEqual(s.state["cards"]["diff"]["status"], "issued")

    def test_needs_twice_parks_resize(self):
        s = start()
        s.do(machine.prepared, repo="app", ok=True)
        s.do(machine.release_order, "f1.s0.t01.b1", "ag1")
        s.do(machine.order_done, "f1.s0.t01.b1", status="needs_context")
        self.assertEqual(s.state["park"]["reason"], "needs_context")
        s.answer("Retry with a note")
        s.do(machine.stage_note, "look in src/")
        self.assertEqual(s.state["authorised"], "f1.s0.t01.b2")
        s.do(machine.release_order, "f1.s0.t01.b2", "ag2")
        s.do(machine.order_done, "f1.s0.t01.b2", status="needs_decision")
        self.assertEqual(s.state["park"]["reason"], "resize")

    def test_prepare_failure_and_resume(self):
        s = start()
        s.do(machine.prepared, repo="app", ok=False, reason="env_blocked")
        self.assertEqual(s.state["park"], {"reason": "env_blocked", "stage": "prepare"})
        self.assertEqual(machine.next_action(s.state).verb, "AskUserQuestion")
        self.assertEqual(s.state["cards"]["park"]["labels"], ["Re-run setup", "Edit the recipe", "Abandon"])
        s.answer("Re-run setup")
        self.assertEqual((s.state["park"], s.state["stage"]), (None, "prepare"))
        s.do(machine.prepared, repo="app", ok=False, reason="env_blocked")
        s.answer("Edit the recipe", "tu7")
        self.assertEqual((s.state["park"], s.state["stage"]), (None, "setup"))
        self.assertEqual(s.state["cards"]["setup"]["status"], "issued")
        with self.assertRaises(Refused):
            s.do(machine.prepared, repo="app", ok=False, reason="turn_cap")

    def test_abandon_from_park(self):
        s = to_diff(start())
        s.answer("Park")
        s.answer("Abandon", "tu9")
        self.assertEqual(s.state["stage"], "abandoned")
        with self.assertRaises(Refused):
            s.do(machine.park, "operator_stop")

    def test_commit_failed_parks(self):
        s = to_diff(start())
        s.answer("Approve and commit")
        s.do(machine.commit_failed, repo="app", excerpt_hash="h")
        self.assertEqual(s.state["park"]["reason"], "commit_failed")
        self.assertFalse(s.state["commit_requested"])

    def test_a_differing_committed_tree_needs_checks(self):
        s = to_diff(start())
        s.answer("Approve")
        with self.assertRaises(Refused):
            s.do(machine.commit_seen, repo="app", commit="abc", tree_matches=False)
        s.do(machine.commit_detected, repo="app", commit="abc", tree="t2")
        self.assertEqual(machine.next_action(s.state).verb, "janus commit")
        s.do(machine.commit_seen, repo="app", commit="abc", tree_matches=False, checks_green=False)
        self.assertEqual(s.state["park"]["reason"], "check_failed")
        self.assertEqual(s.state["ship"]["app"], "committed")
        s.answer("Resume", "tu5")
        self.assertIn("commit a fix", machine.next_action(s.state).text)
        s.do(machine.commit_seen, repo="app", commit="def", tree_matches=False, checks_green=True)
        self.assertEqual(s.state["stage"], "done")

    def test_commit_check_and_the_blocked_parks(self):
        s = to_diff(start())
        s.answer("Approve")
        with self.assertRaises(Refused):  # no commit requested
            s.do(machine.commit_check, "app")
        s = to_diff(start())
        s.answer("Approve and commit")
        self.assertEqual(s.do(machine.commit_check, "app"), [])
        s.do(machine.commit_blocked, repo="app", reason="changed_since_evaluation")
        self.assertEqual(s.state["cards"]["park"]["labels"],
                         ["Re-run checks on it", "Restore the evaluated tree", "Abandon"])
        s.answer("Restore the evaluated tree", "tu6")
        self.assertEqual((s.state["stage"], s.state["park_choice"], s.state["commit_requested"]),
                         ("ship_prep", "Restore the evaluated tree", True))
        s.do(machine.commit_failed, repo="app", excerpt_hash="h", detail={"text": "hook said no"})
        self.assertEqual(s.state["cards"]["park"]["labels"], ["Try again", "I'll commit", "Abandon"])
        s.answer("Try again", "tu7")
        self.assertTrue(s.state["commit_requested"])
        self.assertEqual(machine.next_action(s.state).verb, "janus commit")

    def test_main_checkout_change_must_be_acknowledged_on_the_diff_card(self):
        s = start()
        s.do(machine.prepared, repo="app", ok=True)
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag1")
        s.state = machine.apply(s.state, {"ev": "reconciled", "data": {"phase": "stop", "verdicts": [
            {"kind": "main_checkout_changed", "paths": ["notes.txt"]}]}})
        s.do(machine.order_done, tok, status="done", checks_green=True, reconciled=True)
        s.do(machine.show_card, "tu1")
        evs = s.do(machine.answer_card, "tu1", "Approve", answers={"Diff": "Approve"})
        self.assertEqual(s.names(evs), ["card_answered", "card_issued"])
        self.assertEqual((s.state["stage"], s.state["cards"]["diff"]["epoch"]), ("diff_review", 2))
        s.do(machine.show_card, "tu2")
        s.do(machine.answer_card, "tu2", "Approve", answers={"Diff": "Approve",
                                                            "Checkout": "Acknowledge"})
        self.assertEqual((s.state["stage"], s.state["checkout_changed"]), ("ship_prep", []))

    def test_a_commit_resolves_a_pending_commit_failed_park(self):
        s = to_diff(start())
        s.answer("Approve and commit")
        s.do(machine.commit_failed, repo="app", excerpt_hash="h")
        s.do(machine.commit_seen, repo="app", commit="c", tree_matches=True, by="operator")
        self.assertEqual((s.state["stage"], s.state["park"]), ("done", None))
        self.assertEqual(s.state["cards"]["park"]["status"], "voided")

    def test_a_changed_message_reissues_the_diff_card(self):
        s = to_diff(start())
        s.answer("Approve and commit")
        s.do(machine.message_changed)
        self.assertEqual((s.state["stage"], s.state["commit_requested"]), ("diff_review", False))
        self.assertEqual(s.state["cards"]["diff"]["status"], "issued")

    def test_withheld_commit_drops_the_option(self):
        s = start()
        s.do(machine.prepared, repo="app", ok=True)
        s.state = machine.apply(s.state, {"ev": "value_set", "data": {"field": "commit_withheld",
                                                                      "why": "no hooks dir"}})
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag1")
        s.do(machine.order_done, tok, status="done", checks_green=True, reconciled=True)
        self.assertNotIn("Approve and commit", s.state["cards"]["diff"]["labels"])

    def test_abandon_then_clean_and_the_done_clean_card(self):
        s = to_diff(start())
        s.state["bases"] = {"app": {"commit": "b"}}
        s.answer("Park")
        s.answer("Abandon", "tu9")
        self.assertEqual(machine.next_action(s.state).verb, "janus clean")
        s.do(machine.cleaned, repo="app", removed=True)
        self.assertEqual(machine.next_action(s.state).who, "none")
        d = to_diff(start())
        d.state["bases"] = {"app": {"commit": "b"}}
        d.answer("Approve")
        d.do(machine.commit_seen, repo="app", commit="c", tree_matches=True)
        self.assertEqual(machine.next_action(d.state).who, "none")
        with self.assertRaises(Refused):
            d.do(machine.cleaned, repo="app", removed=True)
        d.do(machine.issue_card, "clean", kind="confirm", labels=machine.CLEAN_LABELS)
        self.assertEqual(machine.next_action(d.state).verb, "AskUserQuestion")
        d.do(machine.show_card, "tc")
        d.do(machine.answer_card, "tc", "Remove the work trees")
        self.assertEqual(machine.next_action(d.state).verb, "janus clean")
        d.do(machine.cleaned, repo="app", removed=True)
        self.assertEqual(machine.next_action(d.state).who, "none")


class CardTest(unittest.TestCase):
    def test_answer_without_show_is_refused(self):
        s = start(checks=False)
        with self.assertRaises(Refused):
            s.do(machine.answer_card, "tu1", "Approve")
        s.do(machine.show_card, "tu1")
        with self.assertRaises(Refused):
            s.do(machine.answer_card, "tu-other", "Approve")
        with self.assertRaises(Refused):
            s.do(machine.show_card, "tu2")

    def test_no_answer_leaves_the_gate_pending_and_nothing_reasks(self):
        s = start(checks=False)
        for no_answer in (None, "[No preference]"):
            s.do(machine.show_card, "tu1")
            self.assertEqual(s.names(s.do(machine.answer_card, "tu1", no_answer)), ["card_unanswered"])
            self.assertEqual(s.state["stage"], "setup")
            self.assertEqual(machine.next_action(s.state).who, "operator")
            with self.assertRaises(Refused):
                s.do(machine.show_card, "tu1")
            s.do(machine.reissue_card)
        self.assertEqual(s.state["cards"]["setup"]["epoch"], 3)

    def test_free_text_is_request_changes_or_no_answer(self):
        s = to_diff(start())
        s.do(machine.show_card, "tu1")
        evs = s.do(machine.answer_card, "tu1", "please also rename it")
        self.assertEqual(evs[0]["data"]["option"], "Request changes")
        s2 = start(checks=False)
        s2.do(machine.show_card, "tu1")
        self.assertEqual(s2.names(s2.do(machine.answer_card, "tu1", "yes please")), ["card_unanswered"])

    def test_epoch_change_voids(self):
        s = start(checks=False)
        s.do(machine.show_card, "tu1")
        s.state["cards"]["setup"]["epoch"] += 1  # an artifact edit (bumped by P1-13)
        self.assertEqual(s.names(s.do(machine.answer_card, "tu1", "Approve")), ["card_voided"])
        self.assertEqual(s.state["stage"], "setup")
        self.assertEqual(machine.next_action(s.state).who, "operator")


class OrderTest(unittest.TestCase):
    def test_single_authorised_order_released_once(self):
        s = start()
        s.do(machine.prepared, repo="app", ok=True)
        with self.assertRaises(Refused):
            s.do(machine.release_order, "f1.s0.t01.b9", "ag1")
        s.do(machine.release_order, "f1.s0.t01.b1", "ag1")
        with self.assertRaises(Refused):
            s.do(machine.release_order, "f1.s0.t01.b1", "ag2")

    def test_through_the_real_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            L = ledger.Ledger(paths.StateHome(d).feature("fix"), fold=machine.FOLD)
            L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                                       checks_approved=True))
            L.transact(lambda st: machine.prepared(st, repo="app", ok=True))
            L.transact(lambda st: machine.release_order(st, "f1.s0.t01.b1", "ag1"))
            with self.assertRaises(Refused):
                L.transact(lambda st: machine.release_order(st, "f1.s0.t01.b1", "ag2"))
            v = L.view()
            self.assertEqual(machine.live_orders(v.state), ["f1.s0.t01.b1"])
            self.assertEqual(v.seq, 4)


class FeaturePath(unittest.TestCase):
    """P3-01: table 6.2 through the plan card."""

    def start(self, preset="standard"):
        s = Sim()
        s.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app", preset=preset)
        return s

    def run_role(self, s, status="done", data=None):
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        return tok, s.do(machine.role_done, tok, status=status, data=data)

    def test_spec_to_plan_to_grant(self):
        s = self.start()
        self.assertEqual(s.state["stage"], "spec")
        self.assertEqual(s.state["authorised"], "f1.s0.t00.p1")
        self.assertIn("spawn janus:planner", machine.next_action(s.state).text)
        self.run_role(s)  # spec drafted: the reviewer challenges it
        self.assertEqual(s.state["authorised"], "f1.s0.t00.r1")
        self.run_role(s, data={"card": {"labels": ["Fail closed", "Fail open", "You decide"]}})
        self.assertEqual(machine.current_gate(s.state), "challenge")
        s.answer("Fail closed")  # rulings: the planner writes them in
        self.assertEqual(s.state["authorised"], "f1.s0.t00.p2")
        self.assertEqual(s.state["orders"]["f1.s0.t00.p2"]["kind"], "spec_delta")
        self.run_role(s)
        self.assertEqual(machine.current_gate(s.state), "spec")
        s.answer("Approve", tid="tu2")
        self.assertEqual((s.state["stage"], s.state["slice"]), ("design", 1))
        self.assertEqual(s.state["authorised"], "f1.s1.t00.p1")
        self.run_role(s, data={"plan": {"1": ["t%02d" % i for i in range(1, 13)]}})
        self.assertEqual(s.state["size"], "feature")  # 23.3: one feature size
        self.assertEqual(s.state["authorised"], "f1.s1.t00.r1")  # the design's one challenge
        self.run_role(s, data={})  # nothing admitted: straight to the plan card
        self.assertEqual(machine.current_gate(s.state), "plan")
        self.assertIn("Approve and run to ship prep", s.state["cards"]["plan"]["labels"])
        s.answer("Approve and run this slice", tid="tu3")
        self.assertEqual(s.state["stage"], "prepare")  # the repo's first slice (17.3)
        self.assertEqual(s.state["grant"], {"kind": "slice", "slice": 1, "id": "g1"})
        self.assertEqual(machine.next_action(s.state).verb, "janus prepare")

    def test_prototype_skips_the_challenge_and_a_long_design_has_no_one_shot(self):
        s = self.start("prototype")
        self.run_role(s)
        self.assertEqual(machine.current_gate(s.state), "spec")
        s.answer("Approve")
        self.run_role(s, data={"plan": {"1": ["t%02d" % i for i in range(1, 17)]}})  # 16 tasks
        self.assertNotIn("Approve and run to ship prep", s.state["cards"]["plan"]["labels"])
        s.do(machine.show_card, "tu9")
        evs = s.do(machine.answer_card, "tu9", "Approve and run to ship prep")
        self.assertIn("changes_requested", s.names(evs))  # free text is Request changes

    def test_request_changes_click_then_note_and_typed(self):
        s = self.start("prototype")
        self.run_role(s)
        s.answer("Request changes")
        self.assertTrue(s.state["awaiting_note"])
        self.assertIn("planner", machine.next_action(s.state).text)
        s.do(machine.stage_note, "name the retry limit")
        self.assertEqual(s.state["orders"][s.state["authorised"]]["kind"], "spec_delta")
        self.assertEqual(s.state["authorised"], "f1.s0.t00.p2")
        self.run_role(s)
        s.do(machine.show_card, "tu5")
        s.do(machine.answer_card, "tu5", "Request changes",
             answers={"Spec": "Request changes"})
        self.assertTrue(s.state["awaiting_note"])
        # typed text on the card goes to the planner at once
        s.do(machine.stage_note, "x")
        self.run_role(s)
        s.do(machine.show_card, "tu6")
        s.do(machine.answer_card, "tu6", "drop R4", answers={"Spec": "drop R4"})
        self.assertEqual(s.state["authorised"], "f1.s0.t00.p4")
        self.assertEqual(s.state["change_note"], "drop R4")

    def test_needs_context_parks_and_resume_reauthorises(self):
        s = self.start()
        tok, _ = self.run_role(s, status="needs_context")
        self.assertEqual(s.state["park"]["reason"], "needs_context")
        s.answer("Resume")
        self.assertEqual(s.state["stage"], "spec")
        self.assertEqual(s.state["authorised"], "f1.s0.t00.p2")

    def test_park_on_the_spec_card_resumes_to_the_card(self):
        s = self.start("prototype")
        self.run_role(s)
        s.answer("Park")
        self.assertEqual(s.state["park"]["reason"], "operator_stop")
        s.answer("Resume", tid="tu2")
        self.assertEqual(machine.current_gate(s.state), "spec")
        self.assertEqual(s.state["cards"]["spec"]["status"], "issued")

    def test_resume_after_a_challenge_goes_to_the_newest_step(self):
        s = self.start()
        self.run_role(s)
        self.run_role(s, data={"card": {"labels": ["A", "B"]}})
        s.answer("A")  # challenge passed; planner delta p2 authorised
        self.run_role(s, status="needs_context")
        s.answer("Resume", tid="tu2")
        self.assertEqual(s.state["orders"][s.state["authorised"]]["kind"], "spec_delta")
        self.run_role(s)
        s.answer("Park", tid="tu3")  # on the spec card
        s.answer("Resume", tid="tu4")
        self.assertEqual(machine.current_gate(s.state), "spec")  # not the old challenge
        self.assertEqual(s.state["cards"]["challenge"]["status"], "passed")

    def test_a_redraft_resumed_keeps_the_change_text(self):
        s = self.start("prototype")
        self.run_role(s)
        s.answer("Request changes")
        s.do(machine.stage_note, "cap retries at 3")
        self.run_role(s, status="needs_context")
        s.answer("Resume", tid="tu2")
        tok = s.state["authorised"]
        self.assertEqual(s.state["orders"][tok]["kind"], "spec_delta")
        self.assertEqual(s.state["change_note"], "cap retries at 3")

    def test_a_challenge_finished_while_parked_still_shows_its_card(self):
        s = self.start()
        self.run_role(s)
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.park, "operator_stop")
        s.do(machine.role_done, tok, status="done", data={"card": {"labels": ["A", "B"]}})
        s.answer("Resume")
        self.assertEqual(machine.current_gate(s.state), "challenge")

    def test_challenge_follow_ups_then_the_delta_with_rulings(self):
        from janus import pushback
        it = {"topic": "t", "severity": "P1", "kind": "fork", "anchor": "R1",
              "outcomes": ["a", "b"], "question": "Q?", "why": "w",
              "options": [{"label": "A"}, {"label": "B"}], "recommend": 0, "reversible": True}
        items = [dict(it, topic=f"t{i}") for i in range(5)]
        card, _ = pushback.compose(items)
        s = self.start()
        self.run_role(s)
        self.run_role(s, data={"card": card})
        s.do(machine.show_card, "tu1")
        s.do(machine.answer_card, "tu1", "A", answers={"Q2": "B", "Q3": "You decide",
                                                       "More": "Go through them"})
        self.assertEqual(machine.current_gate(s.state), "challenge")  # the two behind
        self.assertIsNone(s.state["authorised"])
        self.assertEqual(len(s.state["rulings"]), 3)
        s.do(machine.show_card, "tu2")
        s.do(machine.answer_card, "tu2", "B", answers={"Q2": "A"})
        self.assertEqual(s.state["orders"][s.state["authorised"]]["kind"], "spec_delta")
        self.assertEqual([r["answer"] for r in s.state["rulings"]], ["A", "B", "A", "B", "A"])
        self.assertEqual({r["scope"] for r in s.state["rulings"]}, {"s0"})

    def test_two_repos_do_not_withhold_the_one_shot_grant(self):
        """23.3: the M/L split is gone; only the task count caps the one-shot grant."""
        s = self.start("prototype")
        self.run_role(s)
        s.answer("Approve")
        self.run_role(s, data={"plan": {"1": ["t01"], "2": ["t02"]},
                               "slice_repo": {"1": "lib", "2": "app"}})
        self.assertIn("Approve and run to ship prep", s.state["cards"]["plan"]["labels"])
        self.assertEqual(machine.task_count(s.state), 2)


class Decisions(unittest.TestCase):
    """P3-05: needs_decision through a reviewer item; decision records; undo; blocking."""

    def to_build(self):
        s = start()
        s.do(machine.prepared, repo="app", ok=True)
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag1")
        return s, tok

    def test_needs_decision_becomes_a_question_then_builder_two(self):
        s, tok = self.to_build()
        s.do(machine.order_done, tok, status="needs_decision", note="which date format?")
        r = s.state["authorised"]
        self.assertEqual((r, s.state["orders"][r]["kind"]), ("f1.s0.t01.r1", "decision"))
        self.assertEqual(s.state["decision_note"], "which date format?")
        s.do(machine.release_order, r, "ag2")
        q = {"header": "Q1", "question": "Date format?", "options": ["ISO", "US", "You decide"],
             "topic": "date-format", "anchor": "src/a.py:3", "recommended": "ISO", "reversible": True}
        s.do(machine.role_done, r, status="done",
             data={"card": {"labels": q["options"], "detail": {"questions": [q]}}})
        self.assertEqual(machine.current_gate(s.state), "challenge")
        self.assertEqual(decisions.open_topics(s.state), {"date-format"})
        s.answer("You decide")
        self.assertEqual(s.state["authorised"], "f1.s0.t01.b2")
        self.assertIn("date-format: ISO", s.state["change_note"])
        self.assertEqual(s.state["rulings"][0]["origin"], "delegated")
        self.assertEqual(decisions.open_topics(s.state), set())

    def test_supersession_undo_and_blocking(self):
        s = Sim()
        s.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app")
        s.do(lambda st: [ledger.event("rulings_recorded", {"scope": "s0", "rulings": [
            {"topic": "retry", "answer": "3"}, {"topic": "auth", "answer": "jwt"}]})])
        s.do(lambda st: [ledger.event("rulings_recorded", {"scope": "s1", "rulings": [
            {"topic": "retry", "answer": "5"}]})])
        rs = s.state["rulings"]
        self.assertEqual([r["id"] for r in rs], ["d1", "d2", "d3"])
        self.assertEqual((rs[0]["superseded_by"], rs[2]["supersedes"]), ("d3", "d1"))
        with self.assertRaises(Refused):
            s.do(machine.undo_decision, "d1")  # superseded: undo the newer one
        tasks = [{"id": "t01", "consumes_topics": ["retry"]}, {"id": "t02", "consumes_topics": ["auth"]},
                 {"id": "t03"}]
        consumers = [t["id"] for t in tasks if "retry" in t.get("consumes_topics", [])]
        s.do(machine.undo_decision, "d3", consumers)
        self.assertEqual(s.state["stale_tasks"], ["t01"])  # exactly the consumers
        self.assertEqual(decisions.stale_done(s.state), [])   # not built yet: nothing to name
        built = machine.apply(dict(s.state, tasks_done=["t01"]), {"ev": "noop", "data": {}})
        self.assertEqual(decisions.stale_done(built), ["t01"])
        again = machine.apply(built, {"ev": "task_started", "data": {"id": "t01", "slice": 1}})
        self.assertEqual(again["stale_tasks"], [])          # built again
        self.assertEqual(decisions.open_topics(s.state), {"retry"})  # blocks t01, its consumer
        with self.assertRaises(Refused):
            s.do(machine.undo_decision, "d3")


class Grants(unittest.TestCase):
    """P5-02: grant record and args, stop conditions end the grant, one-shot auto-pass."""

    def build(self, grant="Approve and run this slice", plan=None, preset="standard"):
        s = Sim()
        s.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app", preset=preset)
        for data in ({}, {}):
            tok = s.state["authorised"]
            s.do(machine.release_order, tok, "ag")
            s.do(machine.role_done, tok, status="done", data=data)
        s.answer("Approve")
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.role_done, tok, status="done",
             data={"tasks": 3, "repos": 1, "plan": plan or {"1": ["t01", "t02"], "2": ["t03"]},
                   "consumes": {}})
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.role_done, tok, status="done", data={})
        s.do(lambda st: [ledger.event("base_taken", {"repo": "app", "commit": "c0", "mode": "worktree"})])
        s.answer(grant, tid="tuG")
        return s

    def done(self, s, judge=True):
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.order_done, tok, status="done", checks_green=True, reconciled=True, files=1, lines=2)
        if judge:
            j = s.state["authorised"]
            s.do(machine.release_order, j, "ag")
            s.do(machine.judge_done, j, verdict="approve")

    def conv(self, s, data=None):
        """23.6: the slice is closed. `janus close` reports what it found (`data`), or
        nothing; after a clean close of the feature's last slice the reviewer's one
        pass (what nobody asked for) follows, where the preset has it."""
        self.assertTrue(machine.closing_due(s.state))
        self.assertEqual(machine.next_action(s.state).verb, "janus close")
        found = [data["summary"]] if (data or {}).get("remaining") else []
        s.do(machine.closed, findings=found)
        tok = s.state["authorised"]
        if not found and tok and s.state["orders"][tok].get("kind") == "unrequested":
            s.do(machine.release_order, tok, "ag")
            s.do(machine.role_done, tok, status="done", data={})

    def test_args_from_the_ledger(self):
        s = self.build()
        args = machine.grant_args(s.state)
        self.assertEqual(args, {"grant": "g1", "scope": "f1.s1", "judge": True,
                                "steps": ["t01.1", "t02.1"]})          # 23.6: no reviewer in a grant
        self.assertEqual(grant_tokens(args), [
            {"b": "f1.s1.t01.b1", "j": "f1.s1.t01.j1", "rb": "f1.s1.t01.b2", "rj": "f1.s1.t01.j2"},
            {"b": "f1.s1.t02.b1", "j": "f1.s1.t02.j1", "rb": "f1.s1.t02.b2", "rj": "f1.s1.t02.j2"}])
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.order_done, tok, status="done", checks_green=True, reconciled=True, files=1, lines=2)
        self.assertEqual(machine.grant_args(s.state)["steps"][0], "=t01.1")  # restart at the judge

    def test_every_stop_condition_ends_the_grant_with_its_reason(self):
        for reason in ("check_failed", "check_hung", "irreversible", "budget_80", "budget_100",
                       "denials", "obligation_armed", "operator_stop"):
            with self.subTest(reason=reason):
                s = self.build()
                evs = s.do(machine.park, reason)
                ended = [e["data"] for e in evs if e["ev"] == "grant_ended"]
                self.assertEqual([e["reason"] for e in ended], [reason])
                self.assertIsNone(s.state["grant"])
        # an open question on a consumed topic stops the grant before the task starts
        s = self.build(plan={"1": ["t01", "t02"]})
        s.do(lambda st: [ledger.event("plan_recorded", {"plan": {"1": ["t01", "t02"]},
                                                         "consumes": {"t02": ["retry"]}})])
        s.do(lambda st: [ledger.event("rulings_recorded", {"scope": "s0", "rulings": [
            {"topic": "retry", "answer": "3"}]})])
        s.do(machine.undo_decision, "d1", ["t02"])
        self.done(s)
        self.assertEqual(s.state["park"]["reason"], "needs_decision")
        self.assertIsNone(s.state["grant"])

    def test_a_resumed_grant_lists_no_finished_task(self):
        s = self.build()
        self.done(s)
        s.do(machine.park, "denials")
        s.answer("Resume", tid="tuR")
        self.assertEqual(s.state["grant"]["kind"], "slice")
        self.assertEqual(machine.grant_args(s.state)["steps"], ["t02.1"])

    def test_one_shot_m_feature_needs_no_slice_cards(self):
        s = self.build(grant="Approve and run to ship prep")
        self.done(s)
        self.done(s)
        self.conv(s)
        self.done(s)
        self.conv(s)
        issued = [e["data"]["gate"] for e in s.log if e["ev"] == "card_issued"]
        self.assertNotIn("slice", issued)
        self.assertEqual(s.state["stage"], "ship_prep")
        self.assertEqual(machine.current_gate(s.state), "ship")
        self.assertEqual(s.state["cards"]["ship"]["labels"], ["Commit for me", "I'll commit", "Park"])

    def test_a_slice_grant_ends_at_its_slice_card(self):
        s = self.build()
        self.done(s)
        self.done(s)
        self.conv(s)
        self.assertEqual((s.state["stage"], s.state["grant"]), ("slice_ready", None))
        ended = [e["data"]["reason"] for e in s.log if e["ev"] == "grant_ended"]
        self.assertEqual(ended, ["slice_ready"])

    def test_close_remaining_work_goes_to_a_delta_plan_card(self):
        s = self.build()
        self.done(s)
        self.done(s)
        self.conv(s, {"remaining": 1, "summary": "partial R2: bye is missing its punctuation"})
        st = s.state
        self.assertEqual((st["stage"], st["grant"]), ("design", None))
        tok = st["authorised"]
        self.assertEqual(st["orders"][tok]["kind"], "design_delta")
        s.do(machine.release_order, tok, "ag")
        s.do(machine.role_done, tok, status="done",
             data={"plan": {"1": ["t01", "t02", "t04"], "2": ["t03"]}})
        self.assertEqual(machine.current_gate(s.state), "plan")   # always a card
        s.answer("Approve and run this slice", tid="tuD")
        self.assertEqual(s.state["task"]["id"], "t04")            # the finding's task
        self.done(s)
        self.conv(s)
        self.assertEqual(s.state["stage"], "slice_ready")

    def test_close_redesign_without_a_task_goes_to_the_slice_card(self):
        """Live P6-07: a redesign that adds no task for the close's finding loops forever
        through the close; it goes to the slice card with the finding instead."""
        s = self.build()
        self.done(s)
        self.done(s)
        self.conv(s, {"remaining": 1, "summary": "R10: tests still say greet"})
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.role_done, tok, status="done", data={"plan": {"1": ["t01", "t02"], "2": ["t03"]}})
        self.assertEqual(s.state["stage"], "slice_ready")
        self.assertEqual(s.state["unresolved"], "R10: tests still say greet")
        self.assertEqual(machine.current_gate(s.state), "slice")

    def test_a_task_short_of_context_can_go_back_to_the_planner(self):
        """6.3: on the feature path needs_context offers Add pointers and turn_cap offers
        Split the task; both send the task to a design delta behind a plan card."""
        for status, option in (("needs_context", "Add pointers"), ("turn_cap", "Split the task")):
            with self.subTest(status=status):
                s = self.build()
                tok = s.state["authorised"]
                s.do(machine.release_order, tok, "ag")
                s.do(machine.order_done, tok, status=status, note="where is the retry helper?")
                self.assertEqual(s.state["cards"]["park"]["labels"][-2:], [option, "Abandon"])
                s.answer(option, tid="tuP")
                st = s.state
                self.assertEqual((st["stage"], st["park"], st["task"]), ("design", None, None))
                delta = st["orders"][st["authorised"]]
                self.assertEqual(delta["kind"], "design_delta")
                s.do(machine.release_order, st["authorised"], "ag2")
                s.do(machine.role_done, st["authorised"], status="done",
                     data={"plan": {"1": ["t01a", "t01b", "t02"], "2": ["t03"]}})
                self.assertEqual(machine.current_gate(s.state), "plan")
                s.answer("Approve and run this slice", tid="tuQ")
                self.assertEqual(s.state["task"]["id"], "t01a")

    def test_a_feature_task_that_asks_twice_parks_with_its_note_and_replan(self):
        """Live gates run: on a feature, needs_* twice is not "bigger than a small fix"."""
        s = self.build()
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.order_done, tok, status="needs_context", note="where is the config?")
        s.answer("Retry with a note")
        s.do(machine.stage_note, "look in src/")
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.order_done, tok, status="needs_context", note="app/main.py is outside my task")
        card = s.state["cards"]["park"]
        self.assertEqual((s.state["park"]["reason"], card["detail"].get("text")),
                         ("needs_context", "app/main.py is outside my task"))
        self.assertIn("Add pointers", card["labels"])                      # the planner's option

    def test_close_runs_at_most_twice_per_slice(self):
        """15: two closes may send work back to design; after the second
        redesign is built the slice card shows what is still open instead of a third."""
        s = self.build()
        self.done(s)
        self.done(s)
        for n, new in ((1, "t04"), (2, "t05")):
            self.conv(s, {"remaining": 1, "summary": f"round {n}"})
            tok = s.state["authorised"]
            s.do(machine.release_order, tok, "ag")
            plan = ["t01", "t02", "t04"] + (["t05"] if n == 2 else [])
            s.do(machine.role_done, tok, status="done", data={"plan": {"1": plan, "2": ["t03"]}})
            s.answer("Approve and run this slice", tid=f"tuR{n}")
            self.assertEqual(s.state["task"]["id"], new)
            self.done(s)
        self.conv(s, {"remaining": 1, "summary": "round 3"})           # still not clean
        self.assertEqual(s.state["stage"], "slice_ready")              # no third redesign
        self.assertEqual(s.state["unresolved"], "round 3")
        self.assertEqual(sum(1 for o in s.state["orders"].values() if o.get("kind") == "design_delta"), 2)

    def test_the_last_slice_gets_the_reviewers_one_pass_and_its_findings_go_to_the_planner(self):
        s = self.build(plan={"1": ["t01"]})
        self.done(s)
        self.assertEqual(machine.next_action(s.state).verb, "janus close")
        s.do(machine.closed, findings=[])
        tok = s.state["authorised"]
        self.assertEqual(s.state["orders"][tok]["kind"], "unrequested")          # unrequested
        s.do(machine.release_order, tok, "ag")
        s.do(machine.role_done, tok, status="done",
             data={"remaining": 1, "summary": "unrequested src/x.py:3: a debug flag"})
        st = s.state
        self.assertEqual((st["stage"], st["orders"][st["authorised"]]["kind"]), ("design", "design_delta"))
        self.assertIn("a debug flag", st["orders"][st["authorised"]]["note"])
        with self.assertRaises(Refused):
            s.do(machine.closed, findings=[])                                # nothing waits to be closed

    def test_the_next_slice_builds_without_a_second_plan_card(self):
        """23.3: one design and one plan card per feature. Approving a slice card opens
        the next slice's build under a new grant of the kind the plan card chose."""
        s = self.build(plan={"1": ["t01"], "2": ["t02"]})
        s.do(lambda st: [ledger.event("plan_recorded", {"plan": {"1": ["t01"], "2": ["t02"]},
                                                         "slice_repo": {"1": "app", "2": "app"}})])
        self.done(s)
        self.conv(s)
        self.assertIsNone(s.state["grant"])                                   # ended at the slice card
        s.answer("Approve", tid="tuA")
        self.assertEqual((s.state["stage"], s.state["slice"]), ("build", 2))
        self.assertEqual(s.state["grant"], {"kind": "slice", "slice": 2, "id": "g2"})
        self.assertEqual(s.state["authorised"], "f1.s2.t02.b1")
        self.assertNotIn("plan", [e["data"].get("gate") for e in s.log[-6:] if e["ev"] == "card_issued"])

    def test_a_slice_in_a_new_repo_is_prepared_first(self):
        s = self.build(plan={"1": ["t01"], "2": ["t02"]})
        s.do(lambda st: [ledger.event("plan_recorded", {"plan": {"1": ["t01"], "2": ["t02"]},
                                                         "slice_repo": {"1": "app", "2": "lib"}})])
        self.done(s)
        self.conv(s)
        s.answer("Approve", tid="tuA")                                        # app's last slice
        s.do(machine.commit_seen, repo="app", commit="c1", tree_matches=True)
        self.assertEqual((s.state["stage"], s.state["slice"], s.state["repo"]), ("prepare", 2, "lib"))
        self.assertEqual(machine.next_action(s.state).verb, "janus prepare")
        s.do(machine.prepared, repo="lib", ok=True)
        self.assertEqual(s.state["authorised"], "f1.s2.t02.b1")

    def test_review_fixes(self):
        # a second `go` while the task it started runs is refused
        s = self.build(grant="Approve, stepwise")
        self.done(s)
        s.do(machine.go)
        with self.assertRaises(Refused):
            s.do(machine.go)
        # `stop` ends the grant for good: Resume does not re-grant
        s.do(machine.stop_grant)
        self.assertEqual([e["data"]["reason"] for e in s.log if e["ev"] == "grant_ended"], ["stop"])
        s.answer("Resume", tid="tuS")
        self.assertIsNone(s.state["grant"])
        # a park's other resume options keep the grant too (budget_80 Continue)
        s = self.build(grant="Approve, stepwise")
        s.do(machine.park, "budget_80", {"month": "2026-12"})
        s.answer("Continue", tid="tuB")
        self.assertEqual(s.state["grant"]["kind"], "stepwise")
        # one-shot: a later slice with no tasks is designed before the plan card
        # (OneShotCoversEverySlice), so the one-shot grant never meets one
        # the ship card comes back after Park and Resume
        s = self.build(grant="Approve and run to ship prep", plan={"1": ["t01"]})
        self.done(s)
        self.conv(s)
        s.answer("Park", tid="tuP")
        s.answer("Resume", tid="tuQ")
        self.assertEqual(machine.current_gate(s.state), "ship")


class ShipOrder(unittest.TestCase):
    """P6-06: a shared library with two consumers ships provider first; consumers wait
    for its release, not for each other."""

    def test_provider_first_then_each_consumer(self):
        s = Sim()
        s.do(machine.intake_feature, feature_id="f1", slug="feat", repo="lib", preset="prototype")

        def role(data=None):
            tok = s.state["authorised"]
            s.do(machine.release_order, tok, "ag")
            s.do(machine.role_done, tok, status="done", data=data or {})
        role()
        s.answer("Approve", tid="a1")
        role({"plan": {"1": ["t01"], "2": ["t02"], "3": ["t03"]},
              "slice_repo": {"1": "lib", "2": "app1", "3": "app2"}, "depends": {"2": [1], "3": [1]}})
        order = []
        s.answer("Approve and run this slice", tid="p1")                      # the one plan card
        for n, repo in ((1, "lib"), (2, "app1"), (3, "app2")):
            self.assertEqual((s.state["stage"], s.state["repo"]), ("prepare", repo))
            s.do(lambda st, r=repo: [ledger.event("base_taken", {"repo": r, "commit": "c0", "mode": "worktree"})])
            s.do(machine.prepared, repo=repo, ok=True)
            tok = s.state["authorised"]
            s.do(machine.release_order, tok, "ag")
            s.do(machine.order_done, tok, status="done", checks_green=True, reconciled=True, files=1, lines=2)
            s.do(machine.closed, findings=[])                                 # 23.6: `janus close`
            s.answer("Approve", tid=f"s{n}")
            self.assertEqual((s.state["stage"], s.state["repo"]), ("ship_prep", repo))
            s.do(machine.commit_seen, repo=repo, commit=f"c{n}", tree_matches=True)
            order.append(repo)
            if repo == "lib":
                self.assertEqual(s.state["stage"], "awaiting_external")  # both consumers wait
                s.answer("Released, no pin change needed", tid="r1")
                s.do(machine.release_fetched, fetched_at=1.0)               # 13.5 wait point
        self.assertEqual(order, ["lib", "app1", "app2"])
        self.assertEqual(s.state["stage"], "done")
        self.assertEqual(s.state["ship"], {"lib": "committed", "app1": "committed", "app2": "committed"})


class Replan(unittest.TestCase):
    """23.3 (G1): a park that shows the design was wrong sends the task back to the
    planner, and the work returns behind the plan card."""

    def test_outside_ownership_and_a_second_reject_offer_replan_on_the_feature_path(self):
        self.assertEqual(machine.park_labels("outside_ownership", {"feature": True}),
                         ["Retry with a note", "Accept the paths into this task", "Replan", "Abandon"])
        self.assertEqual(machine.park_labels("judge_reject", {"feature": True}),
                         ["Retry with a note", "Accept as is", "Replan", "Abandon"])
        self.assertNotIn("Replan", machine.park_labels("outside_ownership", {}))   # the small path

    def test_replan_is_a_planner_delta_and_then_the_plan_card(self):
        s = Grants().build(plan={"1": ["t01", "t02"]})
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.order_parked, tok, "outside_ownership", {"text": "new definitions outside Clock"})
        self.assertIn("Replan", s.state["cards"]["park"]["labels"])
        s.answer("Replan", tid="tuR")
        tok = s.state["authorised"]
        self.assertEqual((s.state["stage"], s.state["orders"][tok]["kind"]), ("design", "design_delta"))
        self.assertIn("cannot be built as designed", s.state["orders"][tok]["note"])
        s.do(machine.release_order, tok, "ag2")
        s.do(machine.role_done, tok, status="done", data={"plan": {"1": ["t01", "t02", "t03"]}})
        self.assertEqual(machine.pending_gate(s.state), "plan")


class KnowledgeRefresh(unittest.TestCase):
    """13.4: re-derivation is a cartographer order the operator asks for, run before the
    next design order; the design it held back follows."""

    def test_refresh_runs_the_cartographer_before_the_next_design(self):
        s = Sim()
        s.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app", preset="prototype")
        s.do(machine.request_knowledge_refresh)
        with self.assertRaises(Refused):                                     # once
            s.do(machine.request_knowledge_refresh)
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.role_done, tok, status="done", data={})                 # the spec
        s.answer("Approve", tid="a1")
        tok = s.state["authorised"]
        self.assertEqual((tokens.role_of(tok), s.state["orders"][tok]["kind"]),
                         ("cartographer", "knowledge"))
        s.do(machine.release_order, tok, "ag")
        s.do(machine.role_done, tok, status="done", data={})
        tok = s.state["authorised"]
        self.assertEqual(s.state["orders"][tok]["kind"], "design")           # held back, now
        self.assertIsNone(s.state["knowledge_refresh"])

    def test_small_path_has_no_refresh(self):
        with self.assertRaises(Refused):
            start().do(machine.request_knowledge_refresh)


class PropertyTest(unittest.TestCase):
    OPTIONS = ["Approve", "Approve and commit", "Request changes", "Park", "Not now",
               "Resume", "Abandon", None, "[No preference]", "free text", "Try again",
               "I'll commit", "Re-run checks on it", "Restore the evaluated tree",
               "Accept as is", "Retry with a note", "Raise the time box", "I fixed it", "Retry",
               "Re-run", "Roll back the task", "Acknowledge", "Approve and run to ship prep",
               "Approve and run this slice", "Approve, stepwise", "Use the cache", "You decide"]
    CHALLENGE = ["Use the cache", "Fail closed", "You decide", "Accept all recommendations"]
    STATUSES = ["done", "done", "done", "needs_context", "needs_decision", "needs_decision",
                "test_defect", "turn_cap", "bogus"]

    def random_cause(self, rng, st):
        """Mostly plausible causes (the current card's labels, the live token),
        with a steady share of wrong ones: other labels, stale ids, bad tokens."""
        tok = st["authorised"] or rng.choice(list(st["orders"]) or ["f1.s0.t01.b1"])
        live = machine.live_orders(st)
        gate = machine.current_gate(st)
        labels = st["cards"].get(gate, {}).get("labels") if gate else None
        option = rng.choice(labels) if labels and rng.random() < .75 else rng.choice(self.OPTIONS)
        causes = [
            (3, ("show", machine.show_card, (f"tu{rng.randrange(2)}",), {})),
            (4, ("answer", machine.answer_card, (f"tu{rng.randrange(2)}", option), {})),
            (1, ("reissue", machine.reissue_card, (), {})),
            (2, ("prepared", machine.prepared, (), {"repo": "app", "ok": rng.random() < .8,
                 "reason": rng.choice(["env_blocked", "fetch_stale", "x"])})),
            (2, ("release", machine.release_order, (tok, f"ag{rng.randrange(9)}"), {})),
            (3, ("order_done", machine.order_done, ((live or [tok])[0],),
                 {"status": rng.choice(self.STATUSES), "checks_green": rng.random() < .9,
                  "reconciled": rng.random() < .9, "files": rng.randrange(8),
                  "lines": rng.randrange(200)})),
            (4, ("judge_done", machine.judge_done, ((live or [tok])[0],),
                 {"verdict": rng.choice(["approve", "concern", "reject", "reject", "reject", "bogus"]
                                        + ["reject"] * 4 * st.get("judge_rejects", 0)),
                  "note": "n", "evidence": [{"command": "x"}]})),
            (2, ("commit_seen", machine.commit_seen, (), {"repo": "app", "commit": f"c{rng.randrange(3)}",
                 "tree_matches": rng.random() < .6,
                 "checks_green": rng.choice([None, True, False])})),
            (1, ("commit_failed", machine.commit_failed, (), {"repo": "app", "excerpt_hash": "h"})),
            (1, ("commit_blocked", machine.commit_blocked, (), {"repo": "app", "reason": rng.choice(
                ["changed_since_evaluation", "check_failed", "x"])})),
            (1, ("message_changed", machine.message_changed, (), {})),
            (1, ("reevaluated", machine.reevaluated, (), {"ok": rng.random() < .6,
                 "files": rng.randrange(8), "lines": rng.randrange(200),
                 "park_reason": "check_failed"})),
            (2, ("order_parked", machine.order_parked, ((live or [tok])[0],
                 rng.choice(["check_failed", "check_hung", "head_moved", "test_edited",
                             "foreign_change", "irreversible"])), {})),
            (1, ("snap", lambda st: [ledger.event("reconciled", {"tree": rng.choice(["t0", "t1"])})],
                 (), {})),
            (2, ("hand_edit", machine.hand_edit, (), {"tree": rng.choice(["t0", "t1", "t2"])})),
            (1, ("retry_builder", machine.retry_builder, (), {"note": "again"})),
            (2, ("commit_detected", machine.commit_detected, (), {"repo": "app",
                 "commit": f"c{rng.randrange(3)}", "tree": "t"})),
            (1, ("change_note", machine.stage_note, (rng.choice(["fix it", ""]),), {})),
            (.5, ("scope", machine.scope_change, (rng.choice(["add retries", ""]),), {})),
            (4, ("role_done", machine.role_done, ((live or [tok])[0],),
                 {"status": rng.choice(["done", "done", "done", "needs_context", "turn_cap",
                                        "wrong_output", "bogus"]),
                  "data": dict(rng.choice([{}, {"card": {"labels": self.CHALLENGE}},
                                           {"rulings": [{"topic": "t", "answer": "A", "origin": "auto"}]},
                                           {"new_topic": True}]),
                               **({"tasks": rng.choice([3, 12, 20]), "repos": rng.choice([1, 1, 2]),
                                   "plan": {"1": ["t01", "t02"], "2": ["t03"]}}
                                  if rng.random() < .8 else {}))})),
            (.3, ("park", machine.park, (rng.choice(["operator_stop", "denials", "nope"]),), {})),
            # 23.6: `janus close`, mostly when it is due, with and without findings
            (6 if machine.closing_due(st) else .3, ("closed", machine.closed, (), {
                "findings": rng.choice([[], [], ["R2 is untested"]])})),
        ]
        if live:  # the live order's own stop is the likely next cause
            role = tokens.role_of(live[0])
            boost = {"builder": ("order_done",), "judge": ("judge_done",)}.get(role, ("role_done",))
            causes = [(w * (4 if c[0] in boost else 1), c) for w, c in causes]
        elif st["authorised"] and not st["park"]:
            causes = [(w * (3 if c[0] == "release" else 1), c) for w, c in causes]
        if st["park"] and st["park"]["reason"] in parks.SHIP_PARKS:
            causes = [(w * (4 if c[0] in ("commit_seen", "commit_detected") else 1), c)
                      for w, c in causes]
        if st.get("size") in ("feature", "M", "L"):  # the feature path's own causes
            mine = ("show", "answer", "reissue", "release", "role_done", "change_note", "park",
                    "scope", "prepared", "order_done", "judge_done", "commit_seen", "commit_detected",
                    "commit_failed")
            causes = [(w * (3 if c[0] in ("release", "role_done") else 1), c)
                      for w, c in causes if c[0] in mine]
        return rng.choices([c for _, c in causes], weights=[w for w, _ in causes])[0]

    def where(self, st):
        return "parked" if st["park"] else st["stage"]

    def test_random_sequences_keep_the_invariants(self):
        seen_rows = set()
        # 1,000 small-path runs, then 700 feature-path runs (seeds kept apart so
        # adding causes to one path does not starve the other's rows)
        for seed in range(1700):
            rng = random.Random(seed)
            if seed >= 1000:  # the feature path (6.2)
                s = Sim()
                s.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app",
                     preset=rng.choice(["standard", "strict", "prototype"]))
                seen_rows.add((None, "intake_feature"))
            else:
                s = start(checks=rng.random() < .5, preset=rng.choice(["standard", "strict"]))
                seen_rows.add((None, "intake"))
            for _ in range(150):
                name, guard, a, kw = self.random_cause(rng, s.state)
                before = copy.deepcopy(s.state)
                try:
                    evs = s.do(guard, *a, **kw)
                except Refused:
                    self.assertEqual(s.state, before, (seed, name))  # refusal appends nothing
                    continue
                self.check(seed, name, before, s, evs, seen_rows)
                if s.state["stage"] in machine.TERMINAL:
                    break
        self.directed(seen_rows)
        missing = set(TABLE) - seen_rows
        self.assertEqual(missing, set(), "rows never exercised")

    def directed(self, seen_rows):
        """Rows the random walk reaches too rarely to rely on, walked on purpose and
        checked the same way: two judge rejects under strict, then Accept as is."""
        s = start(preset="strict")

        def step(name, guard, *a, **kw):
            before = copy.deepcopy(s.state)
            self.check("directed", name, before, s, s.do(guard, *a, **kw), seen_rows)
        step("prepared", machine.prepared, repo="app", ok=True)
        for n in (1, 2):
            tok = s.state["authorised"]
            step("release", machine.release_order, tok, "ag")
            step("order_done", machine.order_done, tok, status="done", checks_green=True,
                 reconciled=True, files=1, lines=2)
            j = s.state["authorised"]
            step("release", machine.release_order, j, "ag")
            step("judge_done", machine.judge_done, j, verdict="reject", note="n",
                 evidence=[{"command": "x"}])
        self.assertEqual(s.state["park"]["reason"], "judge_reject")
        s.do(machine.show_card, "tuD")
        step("answer", machine.answer_card, "tuD", "Accept as is")
        # the feature path to a one-shot grant, then a scope change from build
        f = Sim()
        f.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app", preset="prototype")
        s = f

        def role(data=None):
            tok = s.state["authorised"]
            step("release", machine.release_order, tok, "ag")
            step("role_done", machine.role_done, tok, status="done", data=data or {})
        role()
        s.do(machine.show_card, "tuE")
        step("answer", machine.answer_card, "tuE", "Approve")
        role({"tasks": 4, "repos": 1})
        s.do(machine.show_card, "tuF")
        step("answer", machine.answer_card, "tuF", "Approve and run to ship prep")
        step("scope", machine.scope_change, "add a retry budget")
        self.assertEqual((s.state["stage"], s.state["grant"]), ("spec", None))

        # slices (P5-01): build two slices of a prototype feature, walking each row
        def to_slice_ready(two_slices=True):
            f = Sim()
            f.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app", preset="prototype")
            nonlocal s
            s = f
            role()
            s.do(machine.show_card, "tuG")
            step("answer", machine.answer_card, "tuG", "Approve")
            plan = {"1": ["t01"], "2": ["t02"]} if two_slices else {"1": ["t01"]}
            role({"tasks": 2, "repos": 1, "plan": plan})
            s.do(machine.show_card, "tuH")
            step("answer", machine.answer_card, "tuH", "Approve and run this slice")
            s.do(lambda st: [ledger.event("base_taken", {"repo": "app", "commit": "c0",
                                                         "mode": "worktree"})])
            step("prepared", machine.prepared, repo="app", ok=True)
            tok = s.state["authorised"]
            step("release", machine.release_order, tok, "ag")
            step("order_done", machine.order_done, tok, status="done", checks_green=True,
                 reconciled=True, files=1, lines=2)
            step("closed", machine.closed, findings=[])
            self.assertEqual(s.state["stage"], "slice_ready")
            return s
        for option in ("Approve", "Request changes", "Park"):
            to_slice_ready()
            s.do(machine.show_card, "tuI")
            step("answer", machine.answer_card, "tuI", option)
        to_slice_ready(two_slices=False)
        s.do(machine.show_card, "tuJ")
        step("answer", machine.answer_card, "tuJ", "Approve and commit")
        self.assertEqual(s.state["stage"], "ship_prep")
        step("scope", machine.scope_change, "one more thing")
        to_slice_ready()
        step("scope", machine.scope_change, "more")
        to_slice_ready()
        s.do(machine.show_card, "tuK")
        step("answer", machine.answer_card, "tuK", "Approve")  # 23.3: slice 2 builds at once
        self.assertEqual(s.state["stage"], "build")  # the repo is prepared already
        self.assertEqual(s.state["grant"]["kind"], "slice")  # the kind the plan card chose
        step("scope", machine.scope_change, "less")
        for grant in ("Approve, stepwise",):  # a redraft's plan card takes any grant
            to_slice_ready()
            s.do(machine.show_card, "tuK2")
            step("answer", machine.answer_card, "tuK2", "Request changes")
            step("change_note", machine.stage_note, "also say bye")
            role({"plan": {"1": ["t09"], "2": ["t02"]}})
            s.do(machine.show_card, "tuL")
            step("answer", machine.answer_card, "tuL", grant)

        # grants (P5-02): one-shot passes slice gates and ends on the ship card; stepwise `go`
        def to_build(grant, plan):
            f = Sim()
            f.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app", preset="prototype")
            nonlocal s
            s = f
            role()
            s.do(machine.show_card, "tuM")
            step("answer", machine.answer_card, "tuM", "Approve")
            role({"tasks": 3, "repos": 1, "plan": plan})
            s.do(lambda st: [ledger.event("base_taken", {"repo": "app", "commit": "c0",
                                                         "mode": "worktree"})])
            s.do(machine.show_card, "tuN")
            step("answer", machine.answer_card, "tuN", grant)

        def task():
            tok = s.state["authorised"]
            step("release", machine.release_order, tok, "ag")
            step("order_done", machine.order_done, tok, status="done", checks_green=True,
                 reconciled=True, files=1, lines=2)
        for option in ("Commit for me", "I'll commit", "Park"):
            to_build("Approve and run to ship prep", {"1": ["t01"], "2": ["t02"]})
            task()
            step("closed", machine.closed, findings=[])
            task()
            step("closed", machine.closed, findings=[])
            self.assertEqual(s.state["stage"], "ship_prep")
            s.do(machine.show_card, "tuO")
            step("answer", machine.answer_card, "tuO", option)
        # provider first (P6-05): lib ships, app waits for its release
        def to_awaiting():
            f = Sim()
            f.do(machine.intake_feature, feature_id="f1", slug="feat", repo="lib", preset="prototype")
            nonlocal s
            s = f
            role()
            s.do(machine.show_card, "tuP1")
            step("answer", machine.answer_card, "tuP1", "Approve")
            role({"tasks": 2, "repos": 2, "plan": {"1": ["t01"], "2": ["t02"]},
                  "slice_repo": {"1": "lib", "2": "app"}, "depends": {"2": [1]}})
            s.do(lambda st: [ledger.event("base_taken", {"repo": "lib", "commit": "c0", "mode": "worktree"})])
            s.do(machine.show_card, "tuP2")
            step("answer", machine.answer_card, "tuP2", "Approve and run this slice")
            task()
            step("closed", machine.closed, findings=[])
            s.do(machine.show_card, "tuP3")
            step("answer", machine.answer_card, "tuP3", "Approve")
            self.assertEqual((s.state["stage"], s.state["repo"]), ("ship_prep", "lib"))
            step("commit_seen", machine.commit_seen, repo="lib", commit="c1", tree_matches=True)
            self.assertEqual(s.state["stage"], "awaiting_external")
        for option in ("Released", "Released, no pin change needed", "Park"):
            to_awaiting()
            s.do(machine.show_card, "tuP4")
            step("answer", machine.answer_card, "tuP4", option)
            if option != "Park":
                self.assertEqual(s.state["release_wait"]["repo"], "app")    # the consumer's fetch
                self.assertIn("janus prepare", machine.next_action(s.state).text)
                step("release_fetched", machine.release_fetched, fetched_at=1.0)
                self.assertEqual((s.state["stage"], s.state["repo"]), ("prepare", "app"))
        to_awaiting()
        step("release_seen", machine.release_seen, how="ancestry")
        self.assertEqual((s.state["stage"], s.state["repo"]), ("prepare", "app"))
        to_build("Approve, stepwise", {"1": ["t01", "t02"]})
        task()
        self.assertTrue(s.state["awaiting_go"])
        step("go", machine.go)
        task()
        step("closed", machine.closed, findings=["R2 is untested"])            # a delta, then clean
        self.assertEqual(s.state["stage"], "design")
        to_build("Approve, stepwise", {"1": ["t01"]})
        task()
        step("closed", machine.closed, findings=[])
        self.assertEqual(s.state["stage"], "slice_ready")

        # 6.3: a small fix over its caps goes on as a feature, from a spec
        s = start()
        step("prepared", machine.prepared, repo="app", ok=True)
        tok = s.state["authorised"]
        step("release", machine.release_order, tok, "ag")
        step("order_done", machine.order_done, tok, status="done", checks_green=True,
             reconciled=True, files=9, lines=400, evidence={"tree": "t9"})
        self.assertEqual(s.state["cards"]["park"]["labels"],
                         ["Raise the cap for this change", "Re-size to a feature", "Abandon"])
        s.do(machine.show_card, "tuV")
        step("answer", machine.answer_card, "tuV", "Re-size to a feature")
        st = s.state
        self.assertEqual((st["stage"], st["size"], st["task"], st["park"]), ("spec", "feature", None, None))
        self.assertEqual(st["orders"][st["authorised"]]["kind"], "spec")
        self.assertEqual(st["resized"], {"tree": "t9", "files": 9, "lines": 400})
        self.assertEqual(st["task_base_tree"], {"repo": "app", "tree": "t9"})  # the next judge's base
        # 6.3: a task short of context, or out of turns, goes back to the planner
        for status, option in (("needs_context", "Add pointers"), ("turn_cap", "Split the task")):
            s = Sim()
            s.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app", preset="prototype")
            role()
            s.do(machine.show_card, "tuS")
            step("answer", machine.answer_card, "tuS", "Approve")
            role({"tasks": 1, "repos": 1, "plan": {"1": ["t01"]}})
            s.do(machine.show_card, "tuT")
            step("answer", machine.answer_card, "tuT", "Approve and run this slice")
            s.do(lambda st: [ledger.event("base_taken", {"repo": "app", "commit": "c0",
                                                         "mode": "worktree"})])
            step("prepared", machine.prepared, repo="app", ok=True)
            tok = s.state["authorised"]
            step("release", machine.release_order, tok, "ag")
            step("order_done", machine.order_done, tok, status=status)
            s.do(machine.show_card, "tuU")
            step("answer", machine.answer_card, "tuU", option)
            self.assertEqual(s.state["stage"], "design")

    def check(self, seed, name, before, s, evs, seen_rows):
        st, ctx = s.state, (seed, name, [e["ev"] for e in evs])
        # 1. a legal next action always exists
        a = machine.next_action(st)
        self.assertIn(a.who, ("main", "agent", "operator", "none"), ctx)
        if a.who == "none":
            self.assertIn(st["stage"], machine.TERMINAL, ctx)
        # 2. never two released orders
        self.assertLessEqual(len(machine.live_orders(st)), 1, ctx)
        # 3. a gate passes only after this card was shown and answered with a label
        for i, e in enumerate(evs):
            if e["ev"] == "gate_passed":
                answered = [x for x in evs[:i] if x["ev"] == "card_answered"
                            and x["data"]["gate"] == e["data"]["gate"]]
                self.assertTrue(answered, ctx)
                tid = answered[-1]["data"]["tool_use_id"]
                shown = [x for x in s.log if x["ev"] == "card_shown"
                         and x["data"]["tool_use_id"] == tid and x["data"]["gate"] == e["data"]["gate"]]
                self.assertTrue(shown, ctx)
                self.assertIn(answered[-1]["data"]["option"],
                              before["cards"][e["data"]["gate"]]["labels"], ctx)
        # 4. every move is a row of TABLE
        b, after = self.where(before), self.where(st)
        ans = next((e["data"] for e in evs if e["ev"] == "card_answered"), None)
        cause = (answer_cause(ans["gate"], ans["option"]) if ans else "card:") \
            if name == "answer" else name
        if name in ("show", "reissue", "snap") or (name == "answer" and cause == "card:"):
            self.assertEqual(b, after, ctx)
            return
        if name == "park" or (b != "parked" and after == "parked" and (b, cause) not in TABLE):
            self.assertEqual(after, "parked", ctx)  # a park may wrap any live stage
            return
        self.assertIn((b, cause), TABLE, ctx)
        self.assertIn(after, TABLE[(b, cause)], ctx)
        seen_rows.add((b, cause))


if __name__ == "__main__":
    unittest.main()
