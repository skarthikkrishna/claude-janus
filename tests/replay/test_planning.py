"""P3-02: planner orders for spec and design. The order carries scouting hits at the
base; a planner reads more with `janus grep` and `janus show` (git objects at the
base, never the checkout); an over-cap spec is rejected; a design sizes the feature."""
import json
import os
import unittest

from janus import drafts, ledger, machine, orders, paths, requests, store, workspace
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace


class Base(unittest.TestCase):
    preset = "standard"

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
        self.L = ledger.Ledger(self.home.feature("feat"), fold=machine.FOLD)
        self.L.transact(lambda st: machine.intake_feature(
            st, feature_id="f1", slug="feat", repo="app", preset=self.preset,
            text="Add a farewell next to greeting in the app"))
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.r.feed(self.b.user_prompt("/janus"))

    def take(self, n=1, role="planner"):
        self.agent_ids = ("a%016d" % n, "janus:" + role)
        self.agent = FakeActor(self.r, self.b, agent=self.agent_ids)
        self.tok = self.st()["authorised"]
        pre, out = self.agent.bash("janus order " + self.tok)
        self.assertFalse(pre.denied, pre.stderr)
        self.draft = orders.draft_dir(self.home, self.tok)
        return orders.order_file(self.home, self.tok).read_text()

    def verb(self, verb, *args):
        pre, _ = self.agent.bash(" ".join(["janus", verb] + list(args)))
        if pre.denied:
            return pre, None
        return pre, requests.read_out(self.env, verb, list(args))[1]

    def st(self):
        return self.L.view().state

    def put(self, name, text):
        pre, _ = self.agent.write(self.draft / name, text)
        self.assertFalse(pre.denied, pre.stderr)

    def stop(self):
        return self.r.feed(self.b.subagent_stop(*self.agent_ids))


class SpecOrder(Base):
    def test_order_scouting_and_reads_at_the_base(self):
        out = self.take()
        self.assertIn("Write the spec for this feature", out)
        self.assertIn("R<n>:", out)
        self.assertIn("git grep", out)  # scouting block
        pre, grep_out = self.verb("grep", "app", "greeting")
        self.assertFalse(pre.denied, pre.stderr)
        pre, show_out = self.verb("show", "app", "README.md:1-3")
        self.assertFalse(pre.denied, pre.stderr)
        self.assertIn("    1  ", show_out)
        pre, _ = self.verb("show", "app", "../etc/passwd")
        self.assertTrue(pre.denied)

    def test_main_session_cannot_grep(self):
        out = self.r.feed(self.b.pre_tool("Bash", {"command": "janus grep app greeting",
                                                       "description": "grep"}))
        self.assertTrue(out.denied)

    def test_spec_ingested_goes_to_the_reviewer(self):
        self.take()
        self.put("spec.md", "# Farewell\n\nWhy.\n\nR1: say bye.\nR2: keep hello.\n")
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        self.stop()
        st = self.st()
        self.assertTrue(self.home.feature("feat").spec.exists())
        self.assertEqual(st["authorised"], "f1.s0.t00.r1")
        self.assertEqual(st["orders"]["f1.s0.t00.r1"]["kind"], "challenge")

    def test_over_cap_spec_rejected(self):
        self.take()
        reqs = "\n".join("R%d: thing %d." % (i, i) for i in range(1, 45))
        self.put("spec.md", "# Big\n\n" + reqs + "\n")
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        out = self.stop()
        self.assertIn("over the cap", out.stdout + out.stderr)
        self.assertFalse(self.home.feature("feat").spec.exists())


class DesignOrder(Base):
    preset = "prototype"

    def test_design_order_and_size(self):
        self.take()
        self.put("spec.md", "# Farewell\n\nWhy.\n\nR1: say bye.\n")
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        self.stop()
        self.assertEqual(machine.pending_gate(self.st()), "spec")
        # approve through the machine (the card round trip is test_cards')
        self.L.transact(lambda s: machine.show_card(s, "tu1"))
        self.L.transact(lambda s: machine.answer_card(s, "tu1", "Approve"))
        out = self.take(2)
        self.assertIn("Design slice 1", out)
        self.assertIn("tasks.jsonl", out)
        self.put("design.md", "Add bye next to hello (README.md:1-1).\n")
        self.put("slices.json", json.dumps([{"n": 1, "repo": "app", "title": "bye"}]))
        self.put("tasks.jsonl", json.dumps({"id": "t01", "slice": 1, "title": "bye",
                                            "requirement_ids": ["R1"], "owns": ["README.md"]}) + "\n")
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        out = self.stop()
        st = self.st()
        self.assertEqual(st["size"], "M", out.stdout + out.stderr)
        self.assertEqual(machine.pending_gate(st), "plan")


class ReviewerOrder(Base):
    """P3-03: the reviewer's challenge order and the ingest's admission."""

    def test_items_admitted_at_ingest(self):
        self.take()
        self.put("spec.md", "# Farewell\n\nWhy.\n\nR1: say bye.\nR2: keep hello.\n")
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        self.stop()
        order = self.take(2, role="reviewer")
        self.assertIn("Challenge the spec", order)
        self.assertIn("items.json", order)
        good = {"topic": "bye-wording", "severity": "P1", "kind": "fork", "anchor": "R1",
                "outcomes": ["says bye", "says goodbye"], "question": "Which word?", "why": "users see it",
                "options": [{"label": "bye"}, {"label": "goodbye"}], "recommend": 0, "reversible": True}
        loose = dict(good, topic="loose", anchor="src/app.py:999")
        self.put("items.json", json.dumps([good, loose]))
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        self.stop()
        kept = json.loads((self.home.feature("feat").dir / "items.json").read_text())
        self.assertEqual([i["severity"] for i in kept], ["P1", "P2"])  # past the file's end
        self.assertEqual(kept[1]["demoted_from"], "P1")
        st = self.st()  # P3-04: the P1 is asked, the demoted P2 auto-ruled
        self.assertEqual(machine.pending_gate(st), "challenge")
        from janus import cards, render
        doc = cards.build(st["cards"]["challenge"], st)
        render.validate(doc)
        self.assertEqual([q["header"] for q in doc["questions"]], ["Q1"])
        self.assertIn("You decide", [o["label"] for o in doc["questions"][0]["options"]])
        rec = json.loads((self.home.feature("feat").dir / "challenge-s0.json").read_text())
        self.assertEqual([r["topic"] for r in rec["auto"]], ["loose"])

    def test_five_options_block_once(self):
        self.take()
        self.put("spec.md", "# F\n\nR1: x.\n")
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        self.stop()
        self.take(2, role="reviewer")
        bad = {"topic": "t", "severity": "P2", "kind": "gap", "anchor": "R1", "outcomes": [],
               "question": "q", "why": "w", "options": [{"label": str(i)} for i in range(5)],
               "recommend": 0, "reversible": True}
        self.put("items.json", json.dumps([bad]))
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        out = self.stop()
        self.assertIn("5 options", out.stdout + out.stderr)


class Caps(unittest.TestCase):
    def test_caps_named(self):
        self.assertEqual(drafts.SPEC_CAPS, {"lines": 250, "requirements": 40})


if __name__ == "__main__":
    unittest.main()
