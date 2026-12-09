"""P1-18 replay: a failing check blocks once with at most 600 characters, then
parks; a missing status.json blocks once; a handler killed after check_run is
finished by the next run without re-running the builder."""
import json
import os
import sys
import unittest
from unittest import mock

from janus import checks, fresh, gitx, ledger, machine, orders, paths, provision, stop, store, workspace
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace, git

TOK = "f1.s0.t01.b1"
AGENT = ("a1111111111111111", "janus:builder")
CHECK = ("import sys; t = open('src/app.py').read(); "
         "print('FAILED test_greet: ' + 'x' * 2000) if 'bad' in t else None; "
         "sys.exit(1 if 'bad' in t else 0)")


class Base(unittest.TestCase):
    check = CHECK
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
        ws["repos"][0]["fetch"]["enabled"] = False  # no background fetch racing the test
        store.write_json(self.home.workspace_json, "workspace", ws)
        checks.stage(self.home, "app", [checks.make("app", "test", [sys.executable, "-c", self.check],
                                                    timeout_s=self.timeout_s)])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_small(st, feature_id="f1", slug="fix", repo="app",
                                                       checks_approved=True, text="greet hello"))
        base = gitx.rev(self.app.checkout, "refs/remotes/origin/main")
        provision.provision(self.env, self.home, self.L, "app", base)
        self.assertEqual(self.st()["stage"], "build")
        self.wt = self.home.worktree("fix", "app")
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.r.feed(self.b.user_prompt("/janus"))
        self.agent = FakeActor(self.r, self.b, agent=AGENT)
        pre, _ = self.agent.bash("janus order " + TOK)
        self.assertFalse(pre.denied, pre.stderr)
        self.draft = orders.draft_dir(self.home, TOK)

    def st(self):
        return self.L.view().state

    def edit(self, text):
        self.agent.write(self.wt / "src" / "app.py", text)

    def status(self, s="done"):
        self.agent.write(self.draft / "status.json", json.dumps({"status": s, "note": "n"}))

    def stop(self, active=False):
        return self.r.feed(self.b.subagent_stop(*AGENT, stop_hook_active=active))

    def evs(self, name):
        return [e["data"] for e in self.L.events() if e["ev"] == name]


class HappyTest(Base):
    def test_done_goes_to_the_diff_card(self):
        self.edit("def greet():\n    return 'hello'\n")
        self.status()
        out = self.stop()
        self.assertEqual(out.exit, 0, out.stderr)
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        self.assertEqual(st["cards"]["diff"]["status"], "issued")
        self.assertEqual(st["evaluated"]["files"], 1)
        self.assertEqual(st["evaluated"]["tree"], fresh.snapshot_tree(self.home, "fix", "app", self.wt))
        self.assertEqual([d["phase"] for d in self.evs("reconciled")], ["stop", "after_checks"])
        self.assertEqual([d["id"] for d in self.evs("check_run") if d.get("phase") == "stop"], ["test"])

    def test_operator_edit_in_main_checkout_is_recorded_not_parked(self):
        (self.app.checkout / "scratch.txt").write_text("operator again\n")
        (self.app.checkout / "new-op-file").write_text("x")
        self.edit("def greet():\n    return 'hello'\n")
        self.status()
        self.assertEqual(self.stop().exit, 0)
        self.assertEqual(self.st()["stage"], "diff_review")
        kinds = [v["kind"] for v in self.evs("reconciled")[0]["verdicts"]]
        self.assertEqual(kinds, ["main_checkout_changed"])

    def test_spend_is_summed_by_message_id(self):
        tr = self.ws.base / "agent.jsonl"
        row = {"message": {"id": "m1", "usage": {"input_tokens": 10, "output_tokens": 5,
                                                 "cache_read_input_tokens": 100}}}
        tr.write_text("\n".join(json.dumps(r) for r in (row, row, dict(row, message=dict(
            row["message"], id="m2"))) ) + "\n")
        self.status()
        p = self.b.subagent_stop(*AGENT)
        p["agent_transcript_path"] = str(tr)
        stop.run(self.env, self.home, self.L, TOK, p)
        u = self.evs("usage_recorded")[0]
        self.assertEqual((u["messages"], u["input"], u["output"], u["cache_read"]), (2, 20, 10, 200))


class BlockTest(Base):
    def test_missing_status_blocks_once_then_wrong_output(self):
        out = self.stop()
        self.assertEqual(out.exit, 2)
        self.assertIn('"status": "done | needs_decision', out.stderr)
        out = self.stop(active=True)
        self.assertEqual(out.exit, 0)
        self.assertEqual(self.st()["park"]["reason"], "wrong_output")
        self.assertEqual(len(self.evs("stop_blocked")), 1)

    def test_failing_check_blocks_once_with_600_chars_then_parks(self):
        self.edit("bad\n")
        self.status()
        out = self.stop()
        self.assertEqual(out.exit, 2)
        excerpt = out.stderr.split("\n", 1)[1]
        self.assertLessEqual(len(excerpt.rstrip("\n")), 600)
        self.assertIn("check test exited 1", excerpt)
        self.assertEqual(self.st()["stage"], "build")
        out = self.stop(active=True)  # the builder did not fix it
        self.assertEqual(out.exit, 0)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "check_failed")
        self.assertIn("exited 1", st["cards"]["park"]["detail"]["text"])
        self.assertEqual(st["orders"][TOK]["status"], "completed")

    def test_fixed_after_the_block_passes(self):
        self.edit("bad\n")
        self.status()
        self.assertEqual(self.stop().exit, 2)
        self.edit("def greet():\n    return 'hello'\n")
        self.assertEqual(self.stop(active=True).exit, 0)
        self.assertEqual(self.st()["stage"], "diff_review")

    def test_builder_commit_parks_head_moved_at_once(self):
        self.edit("x = 1\n")
        git(self.ws.env_git, self.wt, "commit", "-q", "-am", "sneaky")  # past the word list
        self.status()
        self.assertEqual(self.stop().exit, 0)
        self.assertEqual(self.st()["park"]["reason"], "head_moved")
        self.assertEqual(self.evs("stop_blocked"), [])


BLOCK = """    total = 0
    for item in items:
        if item.price > 0 and item.quantity > 0:
            total += item.price * item.quantity
        else:
            total += 0
    return round(total, 2)
"""


class HygieneTest(Base):
    """The built-in scan: a copy of code the task also added sends the builder back once;
    left as it is, it is recorded with the evidence and shown on the diff card."""
    check = "pass"

    def copies(self):
        self.edit("def greet():\n    return 'hi'\n\n\ndef cart_total(items):\n" + BLOCK)
        self.agent.write(self.wt / "src" / "invoice.py", "def invoice_total(items):\n" + BLOCK)
        self.status()

    def test_a_copy_blocks_once_and_a_fix_passes_clean(self):
        self.copies()
        out = self.stop()
        self.assertEqual(out.exit, 2)
        self.assertIn("already in this repository: src/invoice.py:2-7 repeats src/app.py:6", out.stderr)
        self.assertEqual([b["step"] for b in self.evs("stop_blocked")], ["hygiene"])
        self.agent.write(self.wt / "src" / "invoice.py",
                         "from src.app import cart_total\n\n\ndef invoice_total(items):\n"
                         "    return cart_total(items)\n")
        self.assertEqual(self.stop(active=True).exit, 0)
        st = self.st()
        self.assertEqual((st["stage"], st["evaluated"]["hygiene"]["duplicates"]), ("diff_review", []))

    def test_a_copy_left_in_place_reaches_the_diff_card(self):
        self.copies()
        self.assertEqual(self.stop().exit, 2)
        self.assertEqual(self.stop(active=True).exit, 0)
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        self.assertEqual(len(st["evaluated"]["hygiene"]["duplicates"]), 1)
        out = self.r.feed(self.b.pre_tool("AskUserQuestion", {"questions": [
            {"question": "q", "header": "janus", "multiSelect": False,
             "options": [{"label": "OK", "description": "x"}, {"label": "Wait", "description": "y"}]}]}))
        self.assertIn("Hygiene: duplicated code: src/invoice.py:2-7 repeats src/app.py:6",
                      out.updated_input["questions"][0]["question"])

    def test_the_repos_own_duplication_check_stands_in_for_the_scan(self):
        checks.stage(self.home, "app", [
            checks.make("app", "test", [sys.executable, "-c", "pass"]),
            checks.make("app", "duplication", [sys.executable, "-c", "pass"])])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.copies()
        self.assertEqual(self.stop().exit, 0)                    # its verdict, not the scan's
        self.assertEqual(self.evs("hygiene_checked"), [])
        self.assertEqual([c["id"] for c in self.evs("check_run") if c["phase"] == "stop"],
                         ["test", "duplication"])

    def test_a_repo_can_turn_the_scan_off(self):
        ws = store.read_json(self.home.workspace_json, "workspace")
        ws["repos"][0]["hygiene"] = False
        store.write_json(self.home.workspace_json, "workspace", ws)
        self.copies()
        self.assertEqual(self.stop().exit, 0)
        self.assertEqual(self.evs("hygiene_checked"), [])


class HungTest(Base):
    # hangs only once the builder has written the marker (provisioning runs the
    # first check once, and a check hung there is env_blocked, not check_hung)
    check = "import os, time; time.sleep(30) if os.path.exists('src/hang') else None"
    timeout_s = 1

    def test_hung_check_parks_check_hung_without_retry(self):
        self.agent.write(self.wt / "src" / "hang", "")
        self.status()
        self.assertEqual(self.stop().exit, 0)
        self.assertEqual(self.st()["park"]["reason"], "check_hung")
        self.assertEqual(self.evs("stop_blocked"), [])


class ResumeTest(Base):
    def test_killed_after_check_run_is_finished_without_rerunning(self):
        self.edit("def greet():\n    return 'hello'\n")
        self.status()
        payload = self.b.subagent_stop(*AGENT)
        with mock.patch.object(fresh, "snapshot_tree", side_effect=SystemExit("killed")):
            with self.assertRaises(SystemExit):
                stop.run(self.env, self.home, self.L, TOK, payload)  # dies at step 5
        self.assertEqual(len([d for d in self.evs("check_run") if d.get("phase") == "stop"]), 1)
        self.assertEqual(self.st()["stage"], "build")
        with mock.patch.object(checks, "run", side_effect=AssertionError("check re-run")):
            d = stop.run(self.env, self.home, self.L, TOK, payload)
        self.assertEqual(d.kind, "pass")
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        self.assertEqual(len(self.evs("order_released")), 1)    # the builder was not re-run
        self.assertEqual(len(self.evs("usage_recorded")), 1)    # spend not double-counted
        self.assertEqual(len([d for d in self.evs("reconciled") if d["phase"] == "stop"]), 1)


if __name__ == "__main__":
    unittest.main()
