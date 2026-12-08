"""P1-21 replay: ship prep, commit for me, commit detection, abandon, clean.

`Approve and commit` yields exactly one commit whose tree is the evaluated tree,
with no trailer and no push, and the repo's pre-commit hook ran; a hook that
reformats forces a check re-run; a failing hook parks commit_failed with its
excerpt; an edit after evaluation refuses the commit; abandon returns the main
checkout's inventory to baseline; `janus clean` asks, then removes the work tree.

Everything goes through hooks/shim.sh. The repo's fetch is off after
registration: these tests move refs, and a background fetch must not race them."""
import json
import os
import shutil
import time
import unittest
from unittest import mock

from janus import fresh, gitx, intake, ledger, machine, orders, requests, ship, stop, store
from support.replay import FakeActor, git
from tests.replay.test_small_path import AGENT, Base

FIXED = "def greet():\n    return 'hello'\n"


class ShipBase(Base):
    def setUp(self):
        super().setUp()
        self.marker = self.ws.base / "hook-ran"
        self.install_hook("exit 0\n")

    def install_hook(self, body):
        """The repo's own pre-commit hook (in the main checkout's .git/hooks, which
        its work trees share). It leaves a marker outside the checkout."""
        p = self.app.checkout / ".git" / "hooks" / "pre-commit"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("#!/bin/sh\necho ran >> '%s'\n%s" % (self.marker, body))
        p.chmod(0o755)
        self.before = self.ws.inventory()

    def gitc(self, *args, cwd=None):
        return git(self.ws.env_git, cwd or self.app.checkout, *args)

    def to_diff(self, text=FIXED):
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        ws = store.read_json(self.home.workspace_json, "workspace")
        ws["repos"][0]["fetch"]["enabled"] = False  # these tests move refs
        store.write_json(self.home.workspace_json, "workspace", ws)
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.card("Approve")  # setup
        self.prepare()
        self.build(text)
        self.assertEqual(self.st()["stage"], "diff_review")
        self.slug = self.st()["slug"]
        self.wt = self.home.worktree(self.slug, "app")
        self.branch = "feature/" + self.slug
        self.base = self.st()["bases"]["app"]["commit"]

    def build_with(self, text, during):
        """Base.build, with `during()` run while the builder holds its order."""
        tok = self.st()["authorised"]
        out = self.r.feed(self.b.pre_tool("Agent", {"subagent_type": "janus:builder", "prompt": tok,
                                                    "description": "build"}))
        self.assertEqual(out.decision, "allow", out.stderr)
        self.r.feed(self.b.subagent_start(*AGENT))
        agent = FakeActor(self.r, self.b, agent=AGENT)
        pre, _ = agent.bash("janus order " + tok)
        self.assertFalse(pre.denied, pre.stderr)
        agent.write(self.home.worktree(self.st()["slug"], "app") / "src" / "app.py", text)
        during()
        agent.write(orders.draft_dir(self.home, tok) / "status.json",
                    json.dumps({"status": "done", "note": "changed greet"}))
        self.r.feed(self.b.subagent_stop(*AGENT))

    def set_repo(self, **fields):
        ws = store.read_json(self.home.workspace_json, "workspace")
        ws["repos"][0].update(fields)
        store.write_json(self.home.workspace_json, "workspace", ws)

    def hand_commit(self):
        """The operator commits the work tree by hand with the drafted message."""
        self.gitc("add", "-A", cwd=self.wt)
        self.gitc("commit", "-q", "-F", str(self.home.ship_message(self.slug, "app")), cwd=self.wt)

    def clean(self):
        pre, _ = self.main.bash("janus clean " + self.slug)
        self.assertFalse(pre.denied, pre.stderr)
        return requests.read_out(self.env, "clean", [self.slug])[1]

    def commit(self):
        pre, _ = self.main.bash("janus commit %s app" % self.slug)
        self.assertFalse(pre.denied, pre.stderr)
        return requests.read_out(self.env, "commit", [self.slug, "app"])[1]

    def evs(self, name):
        return [e["data"] for e in self.L().events() if e["ev"] == name]

    def commits(self):
        return self.gitc("rev-list", "%s..refs/heads/%s" % (self.base, self.branch)).split()


class CommitForMeTest(ShipBase):
    def test_one_commit_of_the_evaluated_tree_no_trailer_no_push_hook_ran(self):
        self.to_diff()
        card, _ = self.card("Approve and commit")
        q = card["questions"][0]["question"]
        self.assertIn("Commit message: make greet say hello", q)
        self.assertIn("run `janus commit %s app`" % self.slug, machine.next_action(self.st()).text)
        out = self.commit()
        self.assertIn("committed", out)
        st = self.st()
        self.assertEqual(st["stage"], "done")
        self.assertEqual(self.evs("ship_committed")[-1]["by"], "janus")
        # the eval card (P1-22): committed as <user.name> on <branch>, the push command
        branch = "feature/%s" % self.slug
        self.assertIn("janus eval, for the operator · f1 %s · repo app" % self.slug, out)
        self.assertIn("Committed as Replay Operator on %s: " % branch, out)
        self.assertIn("(by janus)", out)
        self.assertEqual(out.count("git push -u origin %s" % branch), 1)
        self.assertIn("Work tree: %s" % self.wt, out)
        self.assertIn("`janus clean %s` removes it" % self.slug, out)
        import io
        from janus import cli
        buf = io.StringIO()
        self.assertEqual(cli.main(["status"], environ=self.env, out=buf, err=io.StringIO()), 0)
        self.assertNotIn("janus eval", buf.getvalue())  # not on the loop path
        buf = io.StringIO()
        self.assertEqual(cli.main(["card", self.slug], environ=self.env, out=buf,
                                  err=io.StringIO()), 0)
        self.assertIn("Committed as Replay Operator on %s" % branch, buf.getvalue())
        commits = self.commits()
        self.assertEqual(len(commits), 1)
        tree = self.gitc("rev-parse", commits[0] + "^{tree}").strip()
        self.assertEqual(tree, st["evaluated"]["tree"])
        msg = self.gitc("log", "-1", "--format=%B", commits[0])
        self.assertEqual(msg.strip(), "make greet say hello")  # the subject alone: no trailer
        self.assertNotIn("janus", msg.lower())
        self.assertEqual(self.marker.read_text(), "ran\n")  # the repo's hook ran, once
        remote_refs = git(self.ws.env_git, self.app.remote, "for-each-ref", "--format=%(refname)")
        self.assertEqual(remote_refs.split(), ["refs/heads/main"])  # nothing pushed
        self.assertEqual(self.ws.violations(self.before), [])
        self.assertEqual(self.evs("rollback_point")[-1]["tree"], st["evaluated"]["tree"])

    def test_set_message_reissues_the_diff_card_and_is_used(self):
        self.to_diff()
        out = self.prompt("set message: Say hello instead of hi")
        self.assertIn("staged the commit message", self.context(out))
        card, _ = self.card("Approve and commit")
        self.assertIn("Commit message: Say hello instead of hi", card["questions"][0]["question"])
        self.commit()
        self.assertEqual(self.gitc("log", "-1", "--format=%s", self.branch).strip(),
                         "Say hello instead of hi")

    def test_a_reformatting_hook_forces_a_check_rerun(self):
        self.install_hook("if grep -q FORMAT src/app.py; then\n"
                          "  sed 's/FORMAT/formatted/' src/app.py > src/app.tmp && "
                          "mv src/app.tmp src/app.py && git add src/app.py\nfi\n")
        self.to_diff("def greet():\n    return 'hello'  # FORMAT\n")
        self.card("Approve and commit")
        out = self.commit()
        self.assertIn("the checks re-ran on it: green", out)
        st = self.st()
        self.assertEqual(st["stage"], "done")
        commit = self.commits()[0]
        tree = self.gitc("rev-parse", commit + "^{tree}").strip()
        self.assertNotEqual(tree, st["evaluated"]["tree"])
        reruns = [r for r in self.evs("check_run") if r.get("phase") == "ship"]
        self.assertEqual([(r["id"], r["tree"], r["exit"]) for r in reruns], [("test", tree, 0)])
        self.assertIn("formatted", self.gitc("show", commit + ":src/app.py"))

    def test_a_hook_that_breaks_the_checks_parks_after_the_rerun(self):
        self.install_hook("sed 's/hello/bad/' src/app.py > src/app.tmp && mv src/app.tmp src/app.py "
                          "&& git add src/app.py\n")
        self.to_diff()
        self.card("Approve and commit")
        out = self.commit()
        self.assertIn("red", out)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "check_failed")
        self.assertEqual(st["ship"]["app"], "committed")
        self.assertEqual(len(self.commits()), 1)


class CommitFailedTest(ShipBase):
    def test_a_failing_hook_parks_with_its_excerpt_and_try_again_commits(self):
        self.install_hook("echo 'lint: line 2 is too long' >&2\nexit 1\n")
        self.to_diff()
        self.card("Approve and commit")
        out = self.commit()
        self.assertIn("did not go through", out)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "commit_failed")
        self.assertEqual(self.commits(), [])
        card, _ = self.card("Try again")
        self.assertIn("lint: line 2 is too long", card["questions"][0]["question"])
        self.assertEqual([o["label"] for o in card["questions"][0]["options"]],
                         ["Try again", "I'll commit", "Abandon"])
        self.install_hook("exit 0\n")  # the operator fixed what the hook objected to
        self.commit()
        self.assertEqual(self.st()["stage"], "done")
        self.assertEqual(len(self.commits()), 1)
        self.assertEqual(self.ws.violations(self.before), [])


class ChangedSinceEvaluationTest(ShipBase):
    def test_an_edit_after_evaluation_refuses_the_commit_then_restore_commits(self):
        self.to_diff()
        self.card("Approve and commit")
        (self.wt / "src" / "app.py").write_text("def greet():\n    return 'edited later'\n")
        out = self.commit()
        self.assertIn("nothing committed", out)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "changed_since_evaluation")
        self.assertEqual(self.commits(), [])
        card, _ = self.card("Restore the evaluated tree")
        self.assertIn("src/app.py", card["questions"][0]["question"])
        out = self.commit()
        self.assertIn("restored the evaluated tree", out)
        st = self.st()
        self.assertEqual(st["stage"], "done")
        tree = self.gitc("rev-parse", self.commits()[0] + "^{tree}").strip()
        self.assertEqual(tree, st["evaluated"]["tree"])

    def test_rerun_checks_on_the_edit_adopts_it(self):
        self.to_diff()
        self.card("Approve and commit")
        (self.wt / "src" / "app.py").write_text("def greet():\n    return 'hello there'\n")
        self.commit()
        self.card("Re-run checks on it")
        self.commit()
        st = self.st()
        self.assertEqual(st["stage"], "done")
        self.assertIn("hello there", self.gitc("show", self.branch + ":src/app.py"))


class DetectionTest(ShipBase):
    def test_the_operators_commit_is_seen_on_the_next_prompt(self):
        self.to_diff()
        self.card("Approve")
        pre, _ = self.main.bash("janus ship " + self.slug)
        self.assertFalse(pre.denied, pre.stderr)
        text = requests.read_out(self.env, "ship", [self.slug])[1]
        self.assertIn("make greet say hello", text)
        self.assertIn("git commit -F", text)
        msg = str(self.home.ship_message(self.slug, "app"))
        self.gitc("add", "-A", cwd=self.wt)
        self.gitc("commit", "-q", "-F", msg, cwd=self.wt)
        out = self.prompt("committed it")
        self.assertIn("holds the evaluated tree", self.context(out))
        self.assertEqual(self.st()["stage"], "done")
        self.assertEqual(self.evs("ship_committed")[-1]["by"], "operator")
        from janus import ship
        card = ship.eval_text(self.home, self.st())
        self.assertIn("(by operator)", card)
        self.assertIn("Committed as Replay Operator", card)

    def test_a_different_committed_tree_reruns_the_checks(self):
        self.to_diff()
        self.card("Approve")
        (self.wt / "src" / "app.py").write_text("def greet():\n    return 'hello!'\n")
        self.gitc("commit", "-q", "-am", "greet louder", cwd=self.wt)
        out = self.prompt("done")
        self.assertIn("run `janus commit %s app`" % self.slug, self.context(out))
        self.commit()
        self.assertEqual(self.st()["stage"], "done")
        self.assertTrue([r for r in self.evs("check_run") if r.get("phase") == "ship"])


class AbandonAndCleanTest(ShipBase):
    def test_abandon_returns_the_inventory_to_baseline(self):
        self.to_diff()
        pre, _ = self.main.bash("janus clean " + self.slug)
        self.assertTrue(pre.denied)  # not done or abandoned
        self.card("Park")
        self.card("Abandon")
        self.assertEqual(machine.next_action(self.st()).verb, "janus clean")
        pre, _ = self.main.bash("janus clean " + self.slug)
        self.assertFalse(pre.denied, pre.stderr)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.ws.inventory(), self.before)
        self.assertEqual(self.ws.violations(self.before), [])
        self.assertTrue((self.home.path / "features" / ".archive" / self.slug / "ledger.jsonl").exists())
        self.assertFalse(self.home.feature(self.slug).dir.exists())
        self.assertIsNone(self.lease()["feature"])
        out = self.prompt("/janus make greet say hi again")  # a new change is possible
        self.assertIn("call AskUserQuestion", self.context(out))

    def test_clean_after_done_asks_then_removes_the_work_tree_and_keeps_the_branch(self):
        self.to_diff()
        self.card("Approve and commit")
        self.commit()
        self.assertEqual(self.st()["stage"], "done")
        tip = self.gitc("rev-parse", self.branch).strip()
        pre, _ = self.main.bash("janus clean " + self.slug)
        self.assertFalse(pre.denied, pre.stderr)
        self.assertTrue(self.wt.exists())  # nothing removed before the card
        card, _ = self.card("Remove the work trees")
        self.assertIn(self.branch, card["questions"][0]["question"])
        self.main.bash("janus clean " + self.slug)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.gitc("rev-parse", self.branch).strip(), tip)
        self.assertTrue(self.st()["cleaned"])
        self.assertEqual(self.ws.violations(self.before), [])

    def test_a_done_feature_can_be_cleaned_after_the_session_moved_on(self):
        """Found by the P1-24 live run: once a second change was abandoned (which
        unbinds the session), `janus clean <done slug>` was refused as not bound, and
        `/janus <done slug>` did not bind, since done features are not open: the
        done feature's work tree could never be removed through janus."""
        self.to_diff()
        self.card("Approve and commit")
        self.commit()
        done, wt, branch = self.slug, self.wt, self.branch
        tip = self.gitc("rev-parse", branch).strip()
        self.prompt("/janus make greet say hi")  # a second change, then abandoned
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.prepare()
        self.build("def greet():\n    return 'hi'\n")
        self.slug = self.st()["slug"]
        self.card("Park")
        self.card("Abandon")
        self.clean()
        self.assertIsNone(self.lease()["feature"])
        self.assertTrue(wt.exists())
        out = self.prompt("/janus " + done)  # the operator names the done feature
        self.assertEqual(self.lease()["feature"], done, self.context(out))
        self.slug = done
        self.clean()
        self.card("Remove the work trees")
        self.clean()
        self.assertFalse(wt.exists())
        self.assertEqual(self.gitc("rev-parse", branch).strip(), tip)
        self.assertEqual(self.ws.violations(self.before), [])
        out = self.prompt("/janus " + done)  # cleaned: nothing left to bind to
        self.assertIsNone(self.lease()["feature"])


class ResumeTest(ShipBase):
    def test_a_hand_commit_before_janus_commit_is_recognised(self):
        self.to_diff()
        self.card("Approve and commit")
        self.hand_commit()
        out = self.commit()
        self.assertIn("already on", out)
        self.assertEqual(self.st()["stage"], "done")
        self.assertEqual(self.evs("ship_committed")[-1]["by"], "operator")
        self.assertEqual(len(self.commits()), 1)
        self.assertEqual(self.evs("commit_failed"), [])

    def test_a_commit_that_landed_before_the_hook_died_is_janus_s(self):
        self.to_diff()
        self.card("Approve and commit")
        tree = self.st()["evaluated"]["tree"]  # janus took its rollback point, then died
        self.L().transact(lambda s: ledger.event("rollback_point", {"repo": "app", "tree": tree,
                                                                    "why": "commit"}))
        self.hand_commit()  # ... after git commit had landed
        self.commit()
        self.assertEqual(self.st()["stage"], "done")
        self.assertEqual(self.evs("ship_committed")[-1]["by"], "janus")
        self.assertEqual(len(self.commits()), 1)

    def test_a_commit_resolves_a_pending_commit_failed_park(self):
        self.install_hook("echo 'lint: no' >&2\nexit 1\n")
        self.to_diff()
        self.card("Approve and commit")
        self.commit()
        self.assertEqual(self.st()["park"]["reason"], "commit_failed")
        self.install_hook("exit 0\n")
        self.hand_commit()
        out = self.prompt("I committed it myself")
        self.assertIn("holds the evaluated tree", self.context(out))
        st = self.st()
        self.assertEqual((st["stage"], st["park"]), ("done", None))


class TimeBoxTest(ShipBase):
    def test_a_commit_past_its_time_box_is_killed_and_parks(self):
        self.install_hook("sleep 30\n")
        self.to_diff()
        self.set_repo(commit={"timeout_s": 2})
        self.card("Approve and commit")
        out = self.commit()
        st = self.st()
        self.assertEqual(st["park"]["reason"], "commit_failed")
        self.assertIn("timed out", st["cards"]["park"]["detail"]["text"])
        self.assertEqual(self.commits(), [])
        self.assertIn("did not go through", out)

    def test_too_little_time_stops_before_the_commit_and_the_next_run_commits(self):
        self.to_diff()
        self.card("Approve and commit")
        st = self.st()
        with self.assertRaises(ship.OutOfTime):
            ship._commit(self.env, self.home, self.L(), st, stop.repo_context(self.home, st),
                         lambda: 30.0)
        st = self.st()
        self.assertEqual((st["stage"], st["park"], self.commits()), ("ship_prep", None, []))
        self.commit()
        self.assertEqual(self.st()["stage"], "done")

    def test_checks_that_do_not_fit_after_the_commit_run_on_the_next_call(self):
        self.install_hook("sed 's/FORMAT/formatted/' src/app.py > src/app.tmp && "
                          "mv src/app.tmp src/app.py && git add src/app.py\n")
        self.to_diff("def greet():\n    return 'hello'  # FORMAT\n")
        self.card("Approve and commit")
        st = self.st()
        clock = iter([300.0, 300.0] + [5.0] * 50)  # enough to stage and commit, then nothing
        ship._commit(self.env, self.home, self.L(), st, stop.repo_context(self.home, st),
                     lambda: next(clock))
        st = self.st()
        self.assertEqual((st["stage"], st["to_verify"]["by"]), ("ship_prep", "janus"))
        self.commit()
        self.assertEqual(self.st()["stage"], "done")
        self.assertEqual(self.evs("ship_committed")[-1]["by"], "janus")


class CommittedTreeTest(ShipBase):
    def test_checks_run_on_the_committed_tree_not_the_work_tree(self):
        self.to_diff()
        self.card("Approve")
        (self.wt / "README.md").write_text("# app, greeted\n")
        self.hand_commit()
        (self.wt / "src" / "app.py").write_text("def greet():\n    return 'bad'\n")  # uncommitted
        out = self.prompt("committed")
        self.assertIn("the checks re-run", self.context(out))
        self.commit()
        st = self.st()
        self.assertEqual(st["stage"], "done")  # the committed tree is green; the work tree is not
        self.assertIn("bad", (self.wt / "src" / "app.py").read_text())  # put back after


class MessageBindingTest(ShipBase):
    def test_a_message_edited_after_approval_reissues_the_diff_card(self):
        self.to_diff()
        self.card("Approve and commit")
        self.home.ship_message(self.slug, "app").write_text("something else entirely\n")
        out = self.commit()
        self.assertIn("nothing committed", out)
        self.assertEqual((self.st()["stage"], self.commits()), ("diff_review", []))
        card, _ = self.card("Approve and commit")
        self.assertIn("Commit message: something else entirely", card["questions"][0]["question"])
        self.commit()
        self.assertEqual(self.gitc("log", "-1", "--format=%s", self.branch).strip(),
                         "something else entirely")

    def test_a_missing_message_is_not_drafted_silently(self):
        self.to_diff()
        self.card("Approve and commit")
        self.home.ship_message(self.slug, "app").unlink()
        self.commit()
        self.assertEqual((self.st()["stage"], self.commits()), ("diff_review", []))


class AcknowledgeTest(ShipBase):
    def test_a_main_checkout_change_must_be_acknowledged_to_approve(self):
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        self.set_repo(fetch={"enabled": False})
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.card("Approve")
        self.prepare()
        self.build_with(FIXED, lambda: (self.app.checkout / "notes2.txt").write_text("mine\n"))
        self.assertEqual(self.st()["stage"], "diff_review")
        card, _ = self.card("Approve")
        self.assertEqual([q["header"] for q in card["questions"]], ["Diff", "Checkout"])
        self.assertIn("notes2.txt", card["questions"][1]["question"])
        self.assertEqual(self.st()["stage"], "diff_review")  # not acknowledged: card again
        card, _ = self.card("Approve", Checkout="Acknowledge")
        self.assertIn("acknowledged", card["questions"][0]["question"])
        st = self.st()
        self.assertEqual((st["stage"], st["checkout_changed"]), ("ship_prep", []))


class AbandonMoreTest(ShipBase):
    def test_abandon_keeps_a_branch_with_commits_and_names_it(self):
        self.to_diff()
        self.gitc("commit", "-q", "-am", "wip", cwd=self.wt)  # before any card drafted a message
        self.card("Park")
        self.card("Abandon")
        out = self.clean()
        self.assertIn("kept the branch %s" % self.branch, out)
        self.assertTrue(self.gitc("rev-parse", "--verify", self.branch).strip())
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.ws.violations(self.before), [])

    def test_abandon_before_prepare_archives_the_feature(self):
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.assertEqual(self.st()["stage"], "setup")
        self.slug = self.st()["slug"]
        self.card("Not now")
        self.card("Abandon")
        self.assertEqual(machine.next_action(self.st()).verb, "janus clean")
        self.clean()
        self.assertTrue((self.home.path / "features" / ".archive" / self.slug).is_dir())
        self.assertIsNone(self.lease()["feature"])
        self.assertEqual(self.ws.inventory(), self.before)

    def test_a_vanished_work_tree_leaves_no_registration_behind(self):
        self.to_diff()
        self.card("Park")
        shutil.rmtree(self.wt)
        self.card("Abandon")
        self.clean()
        self.assertEqual(self.ws.inventory(), self.before)

    def test_a_dirty_done_work_tree_is_not_removed_and_nothing_loops(self):
        self.to_diff()
        self.card("Approve and commit")
        self.commit()
        (self.wt / "stray.txt").write_text("uncommitted\n")
        self.clean()
        self.card("Remove the work trees")
        out = self.clean()
        self.assertIn("could not remove", out)
        self.assertTrue(self.wt.exists())
        st = self.st()
        self.assertEqual((st["clean_choice"], machine.next_action(st).who), (None, "none"))


class RerunCapsTest(ShipBase):
    def test_a_rerun_tree_over_the_caps_parks_resize(self):
        self.to_diff()
        self.card("Approve and commit")
        (self.wt / "src" / "app.py").write_text(FIXED + "".join("x%d = %d\n" % (i, i)
                                                                for i in range(200)))
        self.commit()
        self.card("Re-run checks on it")
        self.commit()
        st = self.st()
        self.assertEqual(st["park"]["reason"], "resize")
        self.assertEqual(st["cards"]["park"]["labels"][0], "Raise the cap for this change")
        self.assertEqual(self.commits(), [])


class SecondReviewTest(ShipBase):
    def upstream_commit(self):
        """Someone lands a commit on the remote's main; the checkout fetches it."""
        up = self.ws.base / "upstream-clone"
        git(self.ws.env_git, self.ws.base, "clone", "-q", str(self.app.remote), str(up))
        (up / "NEWS.md").write_text("news\n")
        git(self.ws.env_git, up, "add", "-A")
        git(self.ws.env_git, up, "commit", "-q", "-m", "upstream news")
        git(self.ws.env_git, up, "push", "-q", "origin", "main")
        self.gitc("fetch", "-q", "origin")

    def test_a_fast_forward_to_upstream_is_not_the_change_s_commit(self):
        self.to_diff()
        self.card("Approve")
        self.upstream_commit()
        self.gitc("merge", "-q", "--ff-only", "origin/main", cwd=self.wt)  # change uncommitted
        self.prompt("pulled main")
        st = self.st()
        self.assertEqual((st["stage"], st["to_verify"], st["shipped"]), ("ship_prep", None, None))
        self.hand_commit()  # now the change itself is committed, on top of upstream
        out = self.prompt("committed")
        self.assertIn("the checks re-run", self.context(out))

    def test_a_check_run_killed_on_a_committed_tree_is_put_back(self):
        self.to_diff()
        self.card("Approve")
        (self.wt / "README.md").write_text("# app, greeted\n")
        self.hand_commit()
        mine = "def greet():\n    return 'mine, uncommitted'\n"
        (self.wt / "src" / "app.py").write_text(mine)
        # a run switched the work tree to the committed tree, then was SIGKILLed
        st = self.st()
        c = stop.repo_context(self.home, st)
        cur = fresh.snapshot_tree(self.home, self.slug, "app", self.wt)
        tip_tree = self.gitc("rev-parse", self.branch + "^{tree}").strip()
        self.L().transact(lambda s: ledger.event("rollback_point", {
            "repo": "app", "tree": cur, "why": ship.VERIFY_WHY, "verify": tip_tree}))
        gitx.rollback(self.wt, c["objdir"], c["index"], tip_tree)
        self.assertNotEqual((self.wt / "src" / "app.py").read_text(), mine)
        self.prompt("anything")  # the next entry point puts it back first
        self.assertEqual((self.wt / "src" / "app.py").read_text(), mine)
        self.assertIsNone(self.st()["verify_pending"])

    def test_raise_the_cap_after_a_rerun_reviews_and_commits_the_new_tree(self):
        self.to_diff()
        self.card("Approve and commit")
        (self.wt / "src" / "app.py").write_text(FIXED + "".join("x%d = %d\n" % (i, i)
                                                                for i in range(200)))
        self.commit()
        self.card("Re-run checks on it")
        self.commit()
        self.assertEqual(self.st()["park"]["reason"], "resize")
        self.card("Raise the cap for this change")
        card, _ = self.card("Approve and commit")
        self.assertIn("+201", card["questions"][0]["question"])
        self.commit()
        st = self.st()
        self.assertEqual(st["stage"], "done")
        tree = self.gitc("rev-parse", self.branch + "^{tree}").strip()
        self.assertEqual(tree, st["evaluated"]["tree"])

    def test_the_commit_time_box_is_what_remains_after_staging(self):
        self.to_diff()
        self.card("Approve and commit")
        st = self.st()
        clock = iter([400.0, 70.0] + [400.0] * 20)  # staging took most of the time
        seen = {}
        real = gitx.commit

        def spy(*a, **kw):
            seen["timeout"] = kw["timeout"]
            return real(*a, **kw)
        with mock.patch.object(ship.gitx, "commit", spy):
            ship._commit(self.env, self.home, self.L(), st, stop.repo_context(self.home, st),
                         lambda: next(clock))
        self.assertEqual(seen["timeout"], 70 - ship.KILL_GRACE_S - ship.MARGIN_S)
        self.assertEqual(self.st()["stage"], "done")

    def test_a_stale_index_lock_parks_and_a_fresh_one_waits(self):
        self.to_diff()
        self.card("Approve and commit")
        lock = gitx.git_path(self.wt, "index.lock")
        open(lock, "w").close()
        out = self.commit()
        self.assertIn("again in a minute", out)
        self.assertIsNone(self.st()["park"])
        old = time.time() - 3600
        os.utime(lock, (old, old))
        self.commit()
        st = self.st()
        self.assertEqual(st["park"]["reason"], "commit_failed")
        self.assertIn("index lock", st["cards"]["park"]["detail"]["text"])


class CleanEdgeTest(ShipBase):
    def test_clean_of_a_feature_with_no_repo_does_not_crash(self):
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        L = ledger.Ledger(self.home.feature("orphan"), fold=machine.FOLD)
        L.transact(lambda s: machine.intake_small(s, feature_id="f9", slug="orphan", repo=None,
                                                  checks_approved=False))
        L.transact(lambda s: machine.park(s, "operator_stop"))
        L.transact(lambda s: machine.show_card(s, "tu-orphan"))
        L.transact(lambda s: machine.answer_card(s, "tu-orphan", "Abandon"))
        intake._set_lease(self.env, self.b.session_id, self.lease(), feature="orphan")
        self.slug = "orphan"
        out = self.clean()
        self.assertIn("abandoned orphan", out)
        self.assertTrue((self.home.path / "features" / ".archive" / "orphan").is_dir())

    def abandoned(self):
        self.to_diff()
        self.card("Park")
        self.card("Abandon")
        return self.st()

    def test_a_clean_killed_before_its_event_is_finished_by_the_next(self):
        st = self.abandoned()
        lease = self.lease()
        with mock.patch.object(ship, "_repo_in_use", side_effect=SystemExit("killed")):
            with self.assertRaises(SystemExit):
                ship._clean(self.env, self.home, self.L(), st, lease, self.b.session_id)
        self.assertFalse(self.st()["cleaned"])
        self.clean()
        self.assertEqual(self.ws.inventory(), self.before)
        self.assertTrue((self.home.path / "features" / ".archive" / self.slug).is_dir())

    def test_a_clean_killed_before_the_archive_is_finished_by_the_next(self):
        st = self.abandoned()
        lease = self.lease()
        with mock.patch.object(ship.os, "rename", side_effect=SystemExit("killed")):
            with self.assertRaises(SystemExit):
                ship._clean(self.env, self.home, self.L(), st, lease, self.b.session_id)
        self.assertTrue(self.st()["cleaned"])
        self.clean()
        self.assertTrue((self.home.path / "features" / ".archive" / self.slug).is_dir())
        self.assertIsNone(self.lease()["feature"])
        self.assertEqual(self.ws.inventory(), self.before)


if __name__ == "__main__":
    unittest.main()
