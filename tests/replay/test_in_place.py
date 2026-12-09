"""P2-12 replay: in-place mode for the small path, with a fake operator who edits
elsewhere, runs an install and switches branch. A dirty or default-branch checkout
is never offered; operator edits never count toward S caps, never reach the diff
as the builder's and are never staged; a builder `git checkout --` or `git clean`
is denied; the branch switch parks; every operator edit is recoverable from a
rollback_point; `Commit for me` is withheld while an operator edit is present."""
import json
import os
import sys
import unittest

from janus import (checks, gitx, inplace, ledger, machine, orders, paths, provision, stop, store,
                   workspace)
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace, git, inventory, \
    footprint_violations

BUILDER = ("a1111111111111111", "janus:builder")


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app",))
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        self.saved = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
        os.environ.update(GIT_CONFIG_GLOBAL=self.env["GIT_CONFIG_GLOBAL"], GIT_CONFIG_NOSYSTEM="1")
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in self.saved.items()])
        self.app = self.ws.repos["app"]
        self.c = self.app.checkout
        self.home = paths.state_home("default", self.env)
        workspace.start_registration(self.home, [self.ws.base / "src"], network=False)
        ws = workspace.commit(self.home)
        ws["repos"][0]["fetch"]["enabled"] = False
        store.write_json(self.home.workspace_json, "workspace", ws)
        checks.stage(self.home, "app", [checks.make("app", "unit", [sys.executable, "-c", "pass"])])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.c)

    def g(self, *a):
        return git(self.ws.env_git, self.c, *a)

    def go_in_place(self):
        (self.c / "scratch.txt").unlink()
        self.g("switch", "-q", "-c", "work")
        branch, why = provision.in_place_eligible(self.home, "app")
        self.assertEqual((branch, why), ("work", None))
        self.L = ledger.Ledger(self.home.feature("fix"), fold=machine.FOLD)
        self.L.transact(lambda s: machine.intake_small(
            s, feature_id="f1", slug="fix", repo="app", checks_approved=True, text="greet hello",
            check_ids=["unit"], mode="in_place", in_place_branch="work"))
        provision.provision(self.env, self.home, self.L, "app", None)
        st = self.st()
        self.assertEqual(st["stage"], "build", st["park"])
        self.assertEqual(st["bases"]["app"]["mode"], "in_place")
        self.r.feed(self.b.user_prompt("/janus"))
        self.agent = FakeActor(self.r, self.b, agent=BUILDER)

    def st(self):
        return self.L.view().state

    def order(self):
        tok = self.st()["authorised"]
        pre, _ = self.agent.bash("janus order " + tok)
        return tok, pre

    def stop_with(self, tok, status="done"):
        self.agent.write(orders.draft_dir(self.home, tok) / "status.json",
                         json.dumps({"status": status, "note": "n"}))
        return self.r.feed(self.b.subagent_stop(*BUILDER))


class Offer(Base):
    def test_dirty_or_default_branch_is_never_offered(self):
        branch, why = provision.in_place_eligible(self.home, "app")
        self.assertIsNone(branch)  # on main, the default branch
        self.g("switch", "-q", "-c", "work")
        branch, why = provision.in_place_eligible(self.home, "app")
        self.assertEqual((branch, why), (None, "uncommitted"))  # scratch.txt is untracked
        (self.c / "scratch.txt").unlink()
        self.assertEqual(provision.in_place_eligible(self.home, "app"), ("work", None))


class Scenario(Base):
    def test_operator_edits_stay_the_operators(self):
        self.go_in_place()
        before = inventory(self.app, self.ws.env_git)
        (self.c / "README.md").write_text("# app, edited by the operator before the order\n")
        tok, pre = self.order()
        self.assertFalse(pre.denied, pre.stderr)
        # every operator edit is recoverable: the release took a rollback point of the checkout
        rp = [e["data"] for e in self.L.events() if e["ev"] == "rollback_point"
              and e["data"].get("why") == "release"]
        self.assertEqual(len(rp), 1)
        objdir, index = self.home.objects("app"), self.home.local("snap") / "fix-app.index"
        blob = gitx.blob_in_tree(self.c, objdir, index, rp[0]["tree"], "README.md")
        want = git(self.ws.env_git, self.c, "hash-object", "README.md").strip()
        self.assertEqual(blob, want)
        # the builder writes its change; it may not undo or move anything
        pre, _ = self.agent.write(self.c / "src" / "app.py", "def greet():\n    return 'hello'\n")
        self.assertFalse(pre.denied, pre.stderr)
        for cmd in ("git checkout -- README.md", "git clean -fd", "rm README.md",
                    "git stash", "git restore README.md"):
            pre, _ = self.agent.bash("cd '%s' && %s" % (self.c, cmd))
            self.assertTrue(pre.denied, cmd)
        # meanwhile the operator edits elsewhere and runs an install
        (self.c / "notes.md").write_text("operator's own notes\n")
        (self.c / "package-lock.json").write_text("{}\n")
        out = self.stop_with(tok)
        self.assertEqual(out.exit, 0, out.stderr)
        st = self.st()
        self.assertEqual(st["stage"], "diff_review", st["park"])
        # only the builder's path counts toward the caps and the diff
        self.assertEqual(st["evaluated"]["files"], 1)
        self.assertEqual([r[0] for r in st["evaluated"]["diff"]], ["src/app.py"])
        self.assertEqual(sorted(st["foreign"]), ["README.md", "notes.md", "package-lock.json"])
        # Commit for me is withheld while operator edits are present
        self.assertNotIn("Approve and commit", st["cards"]["diff"]["labels"])
        # nothing was staged in the operator's index
        self.assertEqual(gitx.staged_changes(self.c), [])
        # the footprint holds apart from the owned path
        after = inventory(self.app, self.ws.env_git)
        v = footprint_violations(before, after, self.app)
        v_in_place = [x for x in v if not any(p in x for p in ("README.md", "notes.md",
                                                               "package-lock.json"))]
        self.assertEqual([x for x in v_in_place if "src/app.py" not in x], [])
        from janus import footprint
        self.assertEqual([x for x in footprint.violations(
            before, after, branch_pattern=self.app.branch_pattern, remote_name="origin",
            default_branch="main", in_place=["src/app.py", "README.md", "notes.md",
                                             "package-lock.json"]) if "ref " not in x], [])

    def test_status_line_says_the_builder_is_editing_here(self):
        self.go_in_place()
        tok, pre = self.order()
        self.assertFalse(pre.denied, pre.stderr)
        out = self.r.feed(self.b.user_prompt("how is it going?"))
        status = json.dumps(out.output)
        self.assertIn("builder editing %s on work, don't switch branch here" % self.c, status)

    def test_default_branch_moves_the_work_to_a_worktree(self):
        self.go_in_place()
        tok, pre = self.order()
        self.assertFalse(pre.denied, pre.stderr)
        self.agent.write(self.c / "src" / "app.py", "def greet():\n    return 'hello'\n")
        self.g("switch", "-q", "main")                                     # carries the edit
        self.stop_with(tok)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "default_branch")
        self.assertEqual(st["cards"]["park"]["labels"],
                         ["Re-check", "Move the work to a worktree", "Abandon"])
        self.L.transact(lambda s: machine.show_card(s, "tu1"))
        self.L.transact(lambda s: machine.answer_card(s, "tu1", "Move the work to a worktree"))
        main = FakeActor(self.r, self.b)
        pre, resp = main.bash("janus recover fix")
        self.assertFalse(pre.denied, pre.stderr)
        st = self.st()
        wt = self.home.worktree("fix", "app")
        self.assertEqual((st["mode"], st["bases"]["app"]["mode"], st["park"]), ("worktree", "worktree", None))
        self.assertEqual((wt / "src" / "app.py").read_text(), "def greet():\n    return 'hello'\n")
        self.assertEqual(git(self.ws.env_git, wt, "rev-parse", "--abbrev-ref", "HEAD").strip(), "feature/fix")
        self.assertEqual(self.g("rev-parse", "--abbrev-ref", "HEAD").strip(), "main")  # left alone
        self.assertIn("hello", (self.c / "src" / "app.py").read_text())
        self.assertTrue(st["authorised"].endswith(".b2"), st["authorised"])
        said = paths.request_out(self.env, "recover", ["fix"]).read_text()
        self.assertIn("restore --staged --worktree -- src/app.py", said)

    def test_branch_switch_parks(self):
        self.go_in_place()
        tok, pre = self.order()
        self.assertFalse(pre.denied, pre.stderr)
        self.agent.write(self.c / "src" / "app.py", "def greet():\n    return 'hello'\n")
        self.g("switch", "-q", "-c", "other")
        out = self.stop_with(tok)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "in_place_moved")
        self.assertEqual(st["cards"]["park"]["labels"], ["Adopt the new HEAD", "Re-check", "Abandon"])

    def test_foreign_paths_still_there_at_the_next_release_ask_and_exclude(self):
        self.go_in_place()
        tok, _ = self.order()
        self.agent.write(self.c / "src" / "app.py", "def greet():\n    return 'bad'\n")
        (self.c / "notes.md").write_text("mine\n")
        self.stop_with(tok)
        self.L.transact(lambda s: machine.show_card(s, "tu1"))
        self.L.transact(lambda s: machine.answer_card(s, "tu1", "Request changes"))
        self.r.feed(self.b.user_prompt("say hello"))
        tok, pre = self.order()
        self.assertTrue(pre.denied)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "in_place_foreign")
        self.L.transact(lambda s: machine.show_card(s, "tu2"))
        self.L.transact(lambda s: machine.answer_card(s, "tu2", "They are mine: leave them out"))
        main = FakeActor(self.r, self.b)
        main.bash("janus recover fix")
        self.assertIn("notes.md", inplace.excluded(self.home, self.st()))
        tok, pre = self.order()
        self.assertFalse(pre.denied, pre.stderr)
        pre, _ = self.agent.write(self.c / "notes.md", "builder")
        self.assertTrue(pre.denied)  # excluded paths are the operator's

    def test_abandon_in_place_rolls_back_only_the_builders_paths(self):
        self.go_in_place()
        tok, _ = self.order()
        self.agent.write(self.c / "src" / "app.py", "def greet():\n    return 'hello'\n")
        (self.c / "notes.md").write_text("mine\n")
        self.stop_with(tok)
        self.L.transact(lambda s: machine.show_card(s, "tu1"))
        self.L.transact(lambda s: machine.answer_card(s, "tu1", "Park"))
        self.L.transact(lambda s: machine.show_card(s, "tu2"))
        self.L.transact(lambda s: machine.answer_card(s, "tu2", "Abandon"))
        main = FakeActor(self.r, self.b)
        main.bash("janus clean fix")
        self.L.transact(lambda s: machine.show_card(s, "tu3", gate="abandon_in_place"))
        self.L.transact(lambda s: machine.answer_card(s, "tu3", "Roll back the change"))
        main.bash("janus clean fix")
        self.assertEqual((self.c / "src" / "app.py").read_text(), "def greet():\n    return 'hi'\n")
        self.assertEqual((self.c / "notes.md").read_text(), "mine\n")
        self.assertEqual(git(self.ws.env_git, self.c, "branch", "--show-current").strip(), "work")


if __name__ == "__main__":
    unittest.main()


class ReviewFixes(Base):
    def test_builder_cannot_take_operator_files(self):
        self.go_in_place()
        (self.c / "README.md").write_text("# operator edit\n")
        tok, _ = self.order()
        pre, _ = self.agent.write(self.c / "README.md", "# builder\n")
        self.assertTrue(pre.denied)
        self.assertIn("uncommitted edits", pre.stderr)
        for cmd in ("echo x > README.md", "sed -i s/a/b/ README.md", "cp a README.md",
                    "git apply p.diff", "find . -name x -delete"):
            pre, _ = self.agent.bash("cd '%s' && %s" % (self.c, cmd))
            self.assertTrue(pre.denied, cmd)
        pre, _ = self.agent.bash("cd '%s' && python3 -m pytest -q 2>&1 >/dev/null" % self.c)
        self.assertFalse(pre.denied, pre.stderr)
        self.agent.write(self.c / "src" / "app.py", "def greet():\n    return 'hello'\n")
        (self.c / "made.txt").write_text("by a shell command\n")
        self.agent.write(orders.draft_dir(self.home, tok) / "status.json", json.dumps(
            {"status": "done", "note": "created: ., README.md, made.txt, ../x, :(top)*"}))
        self.r.feed(self.b.subagent_stop(*BUILDER))
        self.assertEqual(inplace.owned(self.home, self.st()), ["made.txt", "src/app.py"])


class LiveRunFixes(Base):
    """Found by the P2-12 live run: the diff card named the pattern branch, and an
    operator edit elsewhere voided the in-place diff card."""

    def test_diff_card_names_the_operators_branch_and_survives_edits_elsewhere(self):
        from janus import cards
        self.go_in_place()
        tok, _ = self.order()
        self.agent.write(self.c / "src" / "app.py", "def greet():\n    return 'hello'\n")
        self.stop_with(tok)
        st = self.st()
        self.assertEqual(cards._diff_detail(self.env, self.home, st)["branch"], "work")
        before = cards._diff_artifacts(self.env, self.home, st)
        (self.c / "README.md").write_text("# operator edit after the card\n")
        self.assertEqual(cards._diff_artifacts(self.env, self.home, st)["tree"], before["tree"])
        (self.c / "src" / "app.py").write_text("def greet():\n    return 'edited'\n")
        self.assertNotEqual(cards._diff_artifacts(self.env, self.home, st)["tree"], before["tree"])


MODEL_Q = {"questions": [{"question": "Go ahead?", "header": "Go", "multiSelect": False,
                          "options": [{"label": "Yes", "description": "y"},
                                      {"label": "No", "description": "n"}]}]}


class MineAtCommit(Base):
    """6.3: in place, a path the operator edited after the checks ran can be declared
    theirs on the changed_since_evaluation card. It leaves the change, the rest is
    checked again, and the commit is the operator's (17.4)."""

    def card(self, option):
        tid = self.b.tool_use_id()
        out = self.r.feed(self.b.pre_tool("AskUserQuestion", MODEL_Q, tool_use_id=tid))
        self.assertFalse(out.denied, out.stderr)
        qs = out.updated_input["questions"]
        back = {"questions": qs, "answers": {qs[0]["question"]: option}, "annotations": {}}
        self.r.feed(self.b.post_tool("AskUserQuestion", back, dict(back), tool_use_id=tid))
        return [o["label"] for o in qs[0]["options"]]

    def commit(self):
        main = FakeActor(self.r, self.b)
        pre, _ = main.bash("janus commit fix app")
        self.assertFalse(pre.denied, pre.stderr)

    def test_they_are_mine_leaves_the_paths_out_and_hands_over_the_commit(self):
        self.go_in_place()
        tok, _ = self.order()
        self.agent.write(self.c / "src" / "app.py", "def greet():\n    return 'hello'\n")
        self.agent.write(self.c / "src" / "extra.py", "X = 1\n")
        self.assertEqual(self.stop_with(tok).exit, 0)
        self.assertIn("Approve and commit", self.card("Approve and commit"))
        (self.c / "src" / "extra.py").write_text("X = 2  # the operator's own edit\n")
        self.commit()
        st = self.st()
        self.assertEqual(st["park"]["reason"], "changed_since_evaluation")
        self.assertEqual(st["cards"]["park"]["detail"]["paths"], ["src/extra.py"])
        labels = self.card("They are mine: leave them out")
        self.assertEqual(labels, ["Re-run checks on it", "Restore the evaluated tree",
                                  "They are mine: leave them out", "Abandon"])
        self.commit()
        st = self.st()
        self.assertEqual(inplace.excluded(self.home, st), ["src/extra.py"])
        self.assertEqual([r[0] for r in st["evaluated"]["diff"]], ["src/app.py"])  # checked again
        self.assertEqual(st["park"]["reason"], "commit_failed")                   # the commit is theirs
        self.assertIn("src/extra.py stay yours", st["cards"]["park"]["detail"]["text"])
        self.assertEqual(gitx.staged_changes(self.c), [])
        self.assertEqual((self.c / "src" / "extra.py").read_text(), "X = 2  # the operator's own edit\n")
