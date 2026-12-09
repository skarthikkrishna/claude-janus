"""P4-13: knowledge cards. Derived commands and tests cards; a line whose cited blob
changed is withheld and the order names the card; the cartographer's order comes once
per repo before the first design; its ingest keeps the evidence rule."""
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest

from janus import compiler, gitx, knowledge, machine, paths, store

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("ws12", os.path.join(HERE, "fixtures", "workspace12", "gen.py"))
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=dict(os.environ, **gen.ENV), check=True,
                          capture_output=True, text=True).stdout.strip()


class Cards(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="janus-know-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        gen.generate(os.path.join(self.tmp, "src"))
        self.home = paths.state_home("default", {"JANUS_HOME": os.path.join(self.tmp, "janus")})
        self.co = os.path.join(self.tmp, "src", "core-lib")
        self.base = gitx.rev(self.co, "refs/remotes/origin/main")

    def test_derived_cards_cite_blobs(self):
        written = knowledge.derive(self.home, "core-lib", self.co, self.base)
        self.assertEqual(written, {"commands": 1, "tests": 1})
        cards = knowledge.cards(self.home, "core-lib", self.co, self.base)
        self.assertEqual({c["kind"] for c in cards}, {"commands", "tests"})
        self.assertFalse(any(c["stale"] for c in cards))
        self.assertIn("src/test/", knowledge.card_path(self.home, "core-lib", "tests").read_text())

    def test_a_changed_blob_is_withheld_and_the_order_names_the_card(self):
        knowledge.derive(self.home, "core-lib", self.co, self.base)
        blob = gitx.run(["rev-parse", self.base + ":src/main/java/com/acme/core/Money.java"], self.co).strip()
        store.write_text(knowledge.card_path(self.home, "core-lib", "rules"),
                         f"- Money is final; never subclass it "
                         f"[src/main/java/com/acme/core/Money.java@{blob[:12]}]\n")
        # the base moves: Money.java changes
        with open(os.path.join(self.co, "src/main/java/com/acme/core/Money.java"), "w") as f:
            f.write("package com.acme.core;\npublic class Money {}\n")
        git(self.co, "commit", "-qam", "money open")
        git(self.co, "update-ref", "refs/remotes/origin/main", "HEAD")
        new = gitx.rev(self.co, "refs/remotes/origin/main")
        rules = knowledge.rules_for_order(self.home, "core-lib", self.co, new)
        order = compiler.compile_order({"role": "builder", "feature": "f1", "scope": "s0", "task": "t01",
                                        "attempt": 1, "worktree": "/w", "draft": "/d", "do": "x",
                                        "rules": rules})
        self.assertNotIn("Money is final", order)
        self.assertIn("RULES LEFT OUT (stale): rules.md src/main/java/com/acme/core/Money.java@", order)
        self.assertIn("Maven build", order)  # the derived command line is still current
        self.assertEqual(sum(1 for c in knowledge.cards(self.home, "core-lib", self.co, new)
                             if c["stale"]), 1)


class Cartographer(unittest.TestCase):
    def test_once_before_the_first_design(self):
        from tests.unit.test_machine import Sim
        s = Sim()
        s.do(machine.intake_feature, feature_id="f1", slug="feat", repo="app", preset="prototype",
             knowledge_missing=True)
        tok = s.state["authorised"]
        s.do(machine.release_order, tok, "ag")
        s.do(machine.role_done, tok, status="done")
        s.answer("Approve")
        c = s.state["authorised"]
        self.assertEqual((c, s.state["orders"][c]["kind"]), ("f1.s1.t00.c1", "knowledge"))
        s.do(machine.release_order, c, "ag2")
        s.do(machine.role_done, c, status="done")
        p = s.state["authorised"]
        self.assertEqual((p, s.state["orders"][p]["kind"]), ("f1.s1.t00.p1", "design"))
        self.assertFalse(s.state["knowledge_missing"])


if __name__ == "__main__":
    unittest.main()
