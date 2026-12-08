"""P2-05 replay: the judge on the small path under `strict`. A reject without a
failing approved check or a `file:line` inside the diff becomes a concern; a
checkable reject sends the builder round again with the evidence, and the second
parks judge_reject; tests lock at judge approval, feature-wide, and a later task
editing a locked test is caught."""
import json
import os
import shlex
import sys
import unittest

from janus import checks, gitx, ledger, machine, orders, paths, provision, store, workspace
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace

BUILDER = ("a1111111111111111", "janus:builder")
JUDGE = ("a3333333333333333", "janus:judge")
SLOT_CHECK = [sys.executable, "-c", "import sys; sys.exit(1 if sys.argv[1:] == ['app'] else 0)",
              "{slot}"]


class Base(unittest.TestCase):
    preset = "strict"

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
        checks.stage(self.home, "app", [checks.make("app", "unit", SLOT_CHECK)])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(
            st, feature_id="f1", slug="fix", repo="app", checks_approved=True,
            text="greet says hello", preset=self.preset, check_ids=["unit"]))
        provision.provision(self.env, self.home, self.L, "app",
                            gitx.rev(self.app.checkout, "refs/remotes/origin/main"))
        self.wt = self.home.worktree("fix", "app")
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.r.feed(self.b.user_prompt("/janus"))

    def st(self):
        return self.L.view().state

    def build(self, tok, text="def greet():\n    return 'hello'\n", extra=None):
        agent = FakeActor(self.r, self.b, agent=BUILDER)
        pre, _ = agent.bash("janus order " + tok)
        self.assertFalse(pre.denied, pre.stderr)
        agent.write(self.wt / "src" / "app.py", text)
        for rel, body in (extra or {}).items():
            agent.write(self.wt / rel, body)
        agent.write(orders.draft_dir(self.home, tok) / "status.json",
                    json.dumps({"status": "done", "note": "n"}))
        return self.r.feed(self.b.subagent_stop(*BUILDER))

    def judge(self, verdict, evidence=(), note="why", active=False, raw=None):
        tok = self.st()["authorised"]
        self.assertIn(".j", tok)
        agent = FakeActor(self.r, self.b, agent=JUDGE)
        pre, _ = agent.bash("janus order " + tok)
        self.assertFalse(pre.denied, pre.stderr)
        order = orders.order_file(self.home, tok).read_text()
        doc = raw if raw is not None else {"status": verdict, "evidence": list(evidence), "note": note}
        agent.write(orders.draft_dir(self.home, tok) / "status.json", json.dumps(doc))
        out = self.r.feed(self.b.subagent_stop(*JUDGE, stop_hook_active=active))
        return out, order


class StrictPath(Base):
    def test_builder_done_authorises_the_judge_and_its_order_carries_the_diff(self):
        out = self.build(self.st()["authorised"], extra={"tests/test_new.py": "def test_x():\n    pass\n"})
        self.assertEqual(out.exit, 0, out.stderr)
        st = self.st()
        self.assertEqual(st["stage"], "build")
        self.assertEqual(st["authorised"], "f1.s0.t01.j1")
        self.assertEqual(machine.next_action(st).text, "spawn janus:judge with prompt f1.s0.t01.j1")
        out, order = self.judge("approve")
        self.assertIn("+    return 'hello'", order)
        self.assertIn("R1: greet says hello", order)
        self.assertIn("SHELL: only `janus` commands", order)
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        self.assertIn("tests/test_new.py", st["test_lock"]["app"])

    def test_reject_without_checkable_evidence_becomes_a_concern(self):
        self.build(self.st()["authorised"])
        out, _ = self.judge("reject", [{"requirement": "R1", "file": "README.md", "line": 1},
                                       {"command": "rm -rf /"},
                                       {"requirement": "R99", "file": "src/app.py", "line": 2},
                                       {"command": shlex.join(SLOT_CHECK[:3] + ["--bogus"])},
                                       {"command": shlex.join(SLOT_CHECK[:3] + ["pass"])}],
                            note="not convinced")
        self.assertEqual(out.exit, 0, out.stderr)
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        self.assertEqual(st["judge"], {"verdict": "concern", "note": "not convinced", "demoted": True})
        from janus import cards
        rec = dict(st["cards"]["diff"], detail=cards._diff_detail(self.env, self.home, st))
        card = cards.build(rec, st)
        self.assertIn("Judge concern (a reject without checkable evidence): not convinced",
                      card["questions"][0]["question"])

    def test_checkable_reject_retries_once_then_parks_and_accept_overrides(self):
        self.build(self.st()["authorised"])
        out, _ = self.judge("reject", [{"requirement": "R1", "file": "src/app.py", "line": 2}],
                            note="wrong word")
        st = self.st()
        self.assertEqual((st["stage"], st["authorised"]), ("build", "f1.s0.t01.b2"))
        agent = FakeActor(self.r, self.b, agent=BUILDER)
        agent.bash("janus order f1.s0.t01.b2")
        order = orders.order_file(self.home, "f1.s0.t01.b2").read_text()
        self.assertIn("PREVIOUS ATTEMPT: the judge rejected it: wrong word. Evidence: R1 at "
                      "src/app.py:2", order)
        agent.write(self.wt / "src" / "app.py", "def greet():\n    return 'hello!'\n")
        agent.write(orders.draft_dir(self.home, "f1.s0.t01.b2") / "status.json",
                    json.dumps({"status": "done"}))
        self.r.feed(self.b.subagent_stop(*BUILDER))
        failing = shlex.join(SLOT_CHECK[:3] + ["app"])
        out, _ = self.judge("reject", [{"command": failing}], note="still wrong")
        st = self.st()
        self.assertEqual(st["park"]["reason"], "judge_reject")
        runs = [e["data"] for e in self.L.events() if e["ev"] == "check_run"
                and e["data"].get("phase") == "judge"]
        self.assertEqual((runs[-1]["args"], runs[-1]["exit"]), (["app"], 1))
        self.assertEqual(st["cards"]["park"]["labels"], ["Retry with a note", "Accept as is", "Abandon"])
        self.L.transact(lambda s: machine.show_card(s, "tu1"))
        self.L.transact(lambda s: machine.answer_card(s, "tu1", "Accept as is"))
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        self.assertIsNone(st["park"])

    def test_invalid_verdict_blocks_once_then_wrong_output(self):
        self.build(self.st()["authorised"])
        out, _ = self.judge(None, raw={"status": "reject", "evidence": [{"why": "bad"}]})
        self.assertEqual(out.exit, 2, out.stderr)
        self.assertIn("evidence item 1", out.stderr)
        out = self.r.feed(self.b.subagent_stop(*JUDGE, stop_hook_active=True))
        self.assertEqual(out.exit, 0, out.stderr)
        self.assertEqual(self.st()["park"]["reason"], "wrong_output")


class LockTest(Base):
    preset = "standard"

    def test_a_later_task_editing_a_locked_test_is_caught(self):
        # a test locked by an earlier task (t00) of this feature
        self.L.transact(lambda s: [ledger.event("tests_locked", {
            "repo": "app", "task": "t00", "paths": {"tests/test_app.py": "0" * 40}})])
        out = self.build(self.st()["authorised"],
                         extra={"tests/test_app.py": "def test_greet():\n    assert True\n"})
        self.assertEqual(out.exit, 2, out.stderr)
        self.assertIn("tests/test_app.py", out.stderr)
        verdicts = [e["data"] for e in self.L.events() if e["ev"] == "reconciled"][-1]["verdicts"]
        self.assertIn("test_edited", [v["kind"] for v in verdicts])

    def test_no_judge_preset_locks_at_task_done(self):
        out = self.build(self.st()["authorised"], extra={"tests/test_new.py": "def test_y():\n    pass\n"})
        self.assertEqual(out.exit, 0, out.stderr)
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        self.assertEqual(st["test_lock"]["app"]["tests/test_new.py"]["task"], "t01")


if __name__ == "__main__":
    unittest.main()
