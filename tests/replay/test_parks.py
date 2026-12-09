"""P2-06 replay: failure typing and the park cards of 6.3 that exist by Phase 2.
One scenario per builder status and per park option."""
import json
import os
import shutil
import sys
import unittest

from janus import checks, gitx, ledger, machine, orders, paths, provision, stop, store, workspace
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace, git

BUILDER = ("a1111111111111111", "janus:builder")
# fails when app.py says "bad"; hangs when it says "slow"
CHECK = ("import sys, time; t = open('src/app.py').read(); "
         "time.sleep(5) if 'slow' in t else None; "
         "print('FAILED: bad') if 'bad' in t else None; sys.exit(1 if 'bad' in t else 0)")


class Base(unittest.TestCase):
    timeout_s = 60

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
        checks.stage(self.home, "app", [checks.make("app", "unit", [sys.executable, "-c", CHECK],
                                                    timeout_s=self.timeout_s)])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(
            st, feature_id="f1", slug="fix", repo="app", checks_approved=True, text="greet hello",
            check_ids=["unit"]))
        provision.provision(self.env, self.home, self.L, "app",
                            gitx.rev(self.app.checkout, "refs/remotes/origin/main"))
        self.wt = self.home.worktree("fix", "app")
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.r.feed(self.b.user_prompt("/janus"))
        self.main = FakeActor(self.r, self.b)
        self.n = 0

    def st(self):
        return self.L.view().state

    def builder(self, text="def greet():\n    return 'hello'\n", status="done", extra=None,
                before_stop=None, stops=1):
        tok = self.st()["authorised"]
        agent = FakeActor(self.r, self.b, agent=BUILDER)
        pre, _ = agent.bash("janus order " + tok)
        self.assertFalse(pre.denied, pre.stderr)
        if text is not None:
            agent.write(self.wt / "src" / "app.py", text)
        for rel, body in (extra or {}).items():
            agent.write(self.wt / rel, body)
        agent.write(orders.draft_dir(self.home, tok) / "status.json",
                    json.dumps({"status": status, "note": "n"}))
        if before_stop:
            before_stop()
        out = None
        for i in range(stops):
            out = self.r.feed(self.b.subagent_stop(*BUILDER, stop_hook_active=i > 0))
        return tok, out

    def answer(self, option):
        self.n += 1
        tid = "tu%d" % self.n
        st = self.st()
        self.assertIn(option, st["cards"]["park"]["labels"])
        self.L.transact(lambda s: machine.show_card(s, tid))
        self.L.transact(lambda s: machine.answer_card(s, tid, option))
        return self.st()

    def recover(self):
        pre, _ = self.main.bash("janus recover fix")
        self.assertFalse(pre.denied, pre.stderr)
        return self.st()

    def labels(self):
        return self.st()["cards"]["park"]["labels"]


class Statuses(Base):
    def test_each_builder_status_parks_with_its_card(self):
        want = {"needs_context": ["Retry with a note", "Abandon"],
                "test_defect": ["Unlock the named tests for this task", "Retry with a note", "Abandon"],
                "env_blocked": ["Retry with a note", "Re-run setup", "Edit the recipe", "Abandon"]}
        for status, labels in want.items():
            with self.subTest(status=status):
                self.setUp()
                self.builder(status=status)
                st = self.st()
                self.assertEqual(st["park"]["reason"], status)
                self.assertEqual(self.labels(), labels)


    def test_needs_decision_goes_to_a_reviewer_item(self):
        """P3-05 (spec 6.3, 10): no park; a reviewer order turns the note into one item."""
        self.builder(status="needs_decision")
        st = self.st()
        self.assertIsNone(st["park"])
        tok = st["authorised"]
        self.assertEqual((tok.rsplit(".", 1)[1][:1], st["orders"][tok]["kind"]), ("r", "decision"))


class CheckFailed(Base):
    def park(self):
        self.builder(text="def greet():\n    return 'bad'\n", stops=2)
        self.assertEqual(self.st()["park"]["reason"], "check_failed")
        self.assertEqual(self.labels(), ["Retry with a note", "I fixed it", "Abandon"])

    def test_retry_with_a_note(self):
        self.park()
        st = self.answer("Retry with a note")
        self.assertTrue(st["awaiting_note"])
        self.r.feed(self.b.user_prompt("use the word hello"))
        st = self.st()
        self.assertEqual(st["authorised"], "f1.s0.t01.b2")
        tok, out = self.builder()
        self.assertIn("use the word hello", orders.order_file(self.home, tok).read_text())
        self.assertEqual(self.st()["stage"], "diff_review")

    def test_i_fixed_it(self):
        self.park()
        self.answer("I fixed it")
        self.assertEqual(machine.next_action(self.st()).verb, "janus recover")
        (self.wt / "src" / "app.py").write_text("def greet():\n    return 'hello'\n")
        st = self.recover()
        self.assertEqual(st["stage"], "diff_review")
        self.assertEqual(st["evaluated"]["files"], 1)

    def test_i_fixed_it_but_still_failing_parks_again(self):
        self.park()
        self.answer("I fixed it")
        st = self.recover()
        self.assertEqual(st["park"]["reason"], "check_failed")


class CheckHung(Base):
    timeout_s = 1

    def test_rerun_and_raise_the_time_box(self):
        self.builder(text="def greet():\n    return 'slow'\n")
        self.assertEqual(self.st()["park"]["reason"], "check_hung")
        self.assertEqual(self.labels(), ["Re-run", "Raise the time box", "Abandon"])
        self.answer("Re-run")
        (self.wt / "src" / "app.py").write_text("def greet():\n    return 'hello'\n")
        self.assertEqual(self.recover()["stage"], "diff_review")

    def test_raise_the_time_box_goes_to_setup_with_doubled_boxes(self):
        self.builder(text="def greet():\n    return 'slow'\n")
        st = self.answer("Raise the time box")
        self.assertEqual(st["stage"], "setup")
        from janus import cards
        d = cards._setup_detail(self.env, self.home, st)
        self.assertEqual(d["timeouts"], [2])
        cards._setup_detail(self.env, self.home, st)  # a second show does not double again
        self.assertEqual(checks.staged(self.home, "app")["checks"][0]["timeout_s"], 2)


class Simple(Base):
    def test_turn_cap_and_wrong_output_retry(self):
        tok, _ = self.builder(text=None, status="done", before_stop=lambda: (
            orders.draft_dir(self.home, self.st()["authorised"]) / "status.json").unlink(), stops=2)
        self.assertEqual(self.st()["park"]["reason"], "wrong_output")
        self.assertEqual(self.labels(), ["Retry", "Abandon"])
        st = self.answer("Retry")
        self.assertEqual(st["authorised"], "f1.s0.t01.b2")

    def test_unlock_the_named_tests(self):
        self.L.transact(lambda s: [ledger.event("tests_locked", {
            "repo": "app", "task": "t00", "paths": {"tests/test_app.py": "0" * 40}})])
        self.builder(status="test_defect")
        self.answer("Unlock the named tests for this task")
        st = self.recover()
        self.assertEqual(st["authorised"], "f1.s0.t01.b2")
        self.assertEqual(st["unlocked"], {"t01": ["tests/test_app.py"]})
        self.builder(extra={"tests/test_app.py": "def test_greet():\n    assert True\n"})
        self.assertEqual(self.st()["stage"], "diff_review")


class Reconcile(Base):
    def test_accept_the_paths_into_this_task(self):
        self.L.transact(lambda s: [ledger.event("tests_locked", {
            "repo": "app", "task": "t00", "paths": {"tests/test_app.py": "0" * 40}})])
        self.builder(extra={"tests/test_app.py": "def test_greet():\n    assert True\n"}, stops=2)
        self.assertEqual(self.st()["park"]["reason"], "test_edited")
        self.answer("Accept the paths into this task")
        st = self.recover()
        self.assertEqual(st["stage"], "diff_review")
        self.assertTrue([e for e in self.L.events() if e["ev"] == "scope_changed"
                         and e["data"].get("override")])

    def test_head_moved_adopt_and_roll_back(self):
        def commit():
            git(self.ws.env_git, self.wt, "commit", "-qam", "operator commit")
        self.builder(before_stop=commit)
        self.assertEqual(self.st()["park"]["reason"], "head_moved")
        self.assertEqual(self.labels(), ["Adopt the new HEAD", "Roll back to the base", "Abandon"])
        head = gitx.rev(self.wt, "HEAD")
        self.answer("Adopt the new HEAD")
        st = self.recover()
        self.assertEqual(st["bases"]["app"]["commit"], head)
        self.assertEqual(st["stage"], "diff_review")

    def test_roll_back_to_the_base(self):
        base = self.st()["bases"]["app"]["commit"]
        self.builder(before_stop=lambda: git(self.ws.env_git, self.wt, "commit", "-qam", "x"))
        self.answer("Roll back to the base")
        st = self.recover()
        self.assertEqual(gitx.rev(self.wt, "HEAD"), base)
        self.assertEqual(st["authorised"], "f1.s0.t01.b2")
        self.assertEqual((self.wt / "src" / "app.py").read_text(), "def greet():\n    return 'hi'\n")
        self.assertTrue([e for e in self.L.events() if e["ev"] == "rollback_point"])

    def test_foreign_change_adopt_it(self):
        self.builder(before_stop=lambda: git(self.ws.env_git, self.app.checkout, "config",
                                             "branch.feature/fix.description", "x"))
        self.assertEqual(self.st()["park"]["reason"], "foreign_change")
        self.answer("Adopt it")
        self.assertEqual(self.recover()["stage"], "diff_review")

    def test_foreign_change_recheck_after_it_is_put_back(self):
        self.builder(before_stop=lambda: git(self.ws.env_git, self.app.checkout, "config",
                                             "branch.feature/fix.description", "x"))
        git(self.ws.env_git, self.app.checkout, "config", "--unset", "branch.feature/fix.description")
        self.answer("Re-check")
        self.assertEqual(self.recover()["stage"], "diff_review")

    def test_irreversible_roll_back_the_task(self):
        def push():
            git(self.ws.env_git, self.app.checkout, "update-ref", "refs/remotes/origin/feature/fix",
                gitx.rev(self.wt, "HEAD"))
        self.builder(before_stop=push)
        self.assertEqual(self.st()["park"]["reason"], "irreversible")
        self.assertEqual(self.labels(), ["Acknowledge", "Roll back the task", "Abandon"])
        self.answer("Roll back the task")
        st = self.recover()
        self.assertEqual(st["authorised"], "f1.s0.t01.b2")
        self.assertEqual((self.wt / "src" / "app.py").read_text(), "def greet():\n    return 'hi'\n")

    def test_irreversible_acknowledge(self):
        self.builder(before_stop=lambda: git(
            self.ws.env_git, self.app.checkout, "update-ref", "refs/remotes/origin/feature/fix",
            gitx.rev(self.wt, "HEAD")))
        self.answer("Acknowledge")
        self.assertEqual(self.recover()["stage"], "diff_review")

    def test_worktree_missing_recreate(self):
        self.builder(before_stop=lambda: shutil.rmtree(self.wt))
        self.assertEqual(self.st()["park"]["reason"], "worktree_missing")
        self.answer("Re-create at the last snapshot")
        st = self.recover()
        self.assertTrue((self.wt / ".git").exists())
        self.assertEqual(st["authorised"], "f1.s0.t01.b2")


if __name__ == "__main__":
    unittest.main()


class HandEditAndArtifacts(Base):
    """P2-07: an edit between orders raises adopt-or-exclude; an edited approved
    artifact parks; a missing repo parks."""

    def to_second_order(self):
        self.builder(text="def greet():\n    return 'bad'\n", stops=2)
        self.answer("Retry with a note")
        self.r.feed(self.b.user_prompt("say hello"))
        self.assertEqual(self.st()["authorised"], "f1.s0.t01.b2")

    def order(self):
        agent = FakeActor(self.r, self.b, agent=BUILDER)
        pre, _ = agent.bash("janus order " + self.st()["authorised"])
        return pre

    def answer_gate(self, gate, option):
        self.n += 1
        tid = "tu%d" % self.n
        self.L.transact(lambda s: machine.show_card(s, tid, gate=gate))
        self.L.transact(lambda s: machine.answer_card(s, tid, option))
        from janus import cards
        (cards.hook(gate, "after_answer") or (lambda *a: None))(self.env, self.home, None,
                                                      self.L.view().state, option, {})

    def test_edit_between_orders_adopt(self):
        self.to_second_order()
        (self.wt / "src" / "app.py").write_text("def greet():\n    return 'mine'\n")
        pre = self.order()
        self.assertTrue(pre.denied)
        self.assertIn("hand-edit card", pre.stderr)
        st = self.st()
        self.assertEqual(machine.current_gate(st), "hand_edit")
        self.assertEqual(machine.next_action(st).verb, "AskUserQuestion")
        self.answer_gate("hand_edit", "Adopt my edit")
        self.assertFalse(self.order().denied)
        self.assertEqual((self.wt / "src" / "app.py").read_text(), "def greet():\n    return 'mine'\n")

    def test_edit_between_orders_exclude_rolls_back(self):
        self.to_second_order()
        before = (self.wt / "src" / "app.py").read_text()
        (self.wt / "src" / "app.py").write_text("def greet():\n    return 'mine'\n")
        self.assertTrue(self.order().denied)
        self.answer_gate("hand_edit", "Exclude it")
        self.assertEqual((self.wt / "src" / "app.py").read_text(), before)
        self.assertTrue([e for e in self.L.events() if e["ev"] == "rollback_point"
                         and e["data"].get("why") == "hand_edit"])
        self.assertFalse(self.order().denied)

    def test_edited_approved_artifact_parks_and_restore(self):
        from janus import cards, recover
        fdir = self.home.feature("fix").dir
        (fdir / "spec.md").write_text("R1: greet says hello\n")
        recover.keep_approved(self.home, "fix", "spec", fdir / "spec.md")
        h = store.file_sha(fdir / "spec.md")
        self.L.transact(lambda s: [ledger.event("gate_passed", {
            "gate": "spec", "approved": {"spec": {"path": "spec.md", "hash": h, "gate": "spec"}}})])
        (fdir / "spec.md").write_text("R1: greet says goodbye\n")
        pre = self.order()
        self.assertTrue(pre.denied)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "artifact_edited")
        self.assertEqual(self.labels(), ["Re-open the gate with my edit",
                                         "Restore the approved version", "Abandon"])
        self.answer("Restore the approved version")
        self.recover()
        self.assertEqual((fdir / "spec.md").read_text(), "R1: greet says hello\n")
        self.assertFalse(self.order().denied)

    def test_missing_repo_parks(self):
        shutil.move(str(self.app.checkout), str(self.app.checkout) + "-moved")
        self.addCleanup(lambda: shutil.move(str(self.app.checkout) + "-moved", str(self.app.checkout)))
        pre = self.order()
        self.assertTrue(pre.denied)
        self.assertEqual(self.st()["park"]["reason"], "repo_missing")
        self.assertEqual(self.labels(), ["Re-check", "Abandon"])


class Budget(Base):
    """P2-08: the 80% and 100% gates park at release; Continue holds for the month."""

    def spend(self, usd):
        from janus import meter
        mp = self.home.meter_month(meter.month_of())
        mp.parent.mkdir(parents=True, exist_ok=True)
        store.append_jsonl(mp, {"id": "x%s" % usd, "usd": usd})

    def order(self):
        pre, _ = FakeActor(self.r, self.b, agent=BUILDER).bash("janus order " + self.st()["authorised"])
        return pre

    def test_80_parks_then_continue_releases(self):
        self.spend(0.81 * 2000)
        self.assertTrue(self.order().denied)
        self.assertEqual(self.st()["park"]["reason"], "budget_80")
        self.assertEqual(self.labels(), ["Continue", "Switch strong roles to economy", "Abandon"])
        from janus import meter
        self.assertEqual(self.st()["cards"]["park"]["detail"]["month"], meter.month_of())
        self.answer("Continue")
        self.assertFalse(self.order().denied)

    def test_80_switch_to_economy_routes_strong_roles_for_the_month(self):
        from janus import meter
        self.spend(0.81 * 2000)
        self.assertTrue(self.order().denied)
        self.assertEqual(self.labels(), ["Continue", "Switch strong roles to economy", "Abandon"])
        self.answer("Switch strong roles to economy")
        st = self.st()
        self.assertEqual((st["economy"], st["budget_ack"]), (meter.month_of(),) * 2)
        self.assertFalse(self.order().denied)                       # the builder is unchanged
        self.assertEqual(machine.routed_model(st, "builder", meter.month_of()), None)
        self.assertEqual(machine.routed_model(st, "planner", meter.month_of()), "haiku")
        self.assertEqual(machine.routed_model(st, "reviewer", "1999-01"), None)   # that month only

    def test_100_parks(self):
        self.spend(2000)
        self.assertTrue(self.order().denied)
        self.assertEqual(self.st()["park"]["reason"], "budget_100")
        self.assertEqual(self.labels(), ["Re-check", "Abandon"])


class ConductorDrift(Base):
    """P2-13: a Sonnet session warns once and does not refuse; with enforce it parks."""

    def stop_from(self, model):
        t = self.ws.base / "main.jsonl"
        t.write_text(json.dumps({"type": "assistant", "timestamp": "2026-12-08T09:00:00.000Z",
                                 "message": {"id": "m1", "model": model, "stop_reason": "end_turn",
                                             "usage": {"input_tokens": 1, "output_tokens": 1,
                                                       "cache_read_input_tokens": 30000,
                                                       "cache_creation_input_tokens": 0}}}) + "\n")
        p = self.b.stop()
        p["transcript_path"] = str(t)
        return self.r.feed(p)

    def test_warns_once_and_does_not_refuse(self):
        out = self.stop_from("claude-sonnet-5-5")
        self.assertIn(out.exit, (0, 2))  # 2: the Stop continues the session (P5-04), not a refusal
        self.assertIn("sonnet", self.st()["conductor_drift"])
        self.assertIsNone(self.st()["park"])
        self.stop_from("claude-sonnet-5-5")
        drifts = [e for e in self.L.events() if e["ev"] == "value_set"
                  and e["data"].get("field") == "conductor_drift"]
        self.assertEqual(len(drifts), 1)  # once per session

    def test_enforce_parks(self):
        ws = store.read_json(self.home.workspace_json, "workspace")
        ws["conductor"] = {"model": "opus", "effort": "medium", "enforce": True}
        store.write_json(self.home.workspace_json, "workspace", ws)
        self.stop_from("claude-sonnet-5-5")
        self.assertEqual(self.st()["park"]["reason"], "conductor_drift")
        self.assertEqual(self.labels(), ["Re-check", "Abandon"])
