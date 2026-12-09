"""P1-20 replay "one-file fix": three operator touches on a set-up repo; first use
adds exactly the register and setup cards; the footprint holds; a 200-line diff
parks resize. Also: Request changes (typed and clicked), `set` staging, and
`janus prepare` reading a default branch during registration.

Everything goes through hooks/shim.sh, as the platform would send it. A touch is
an operator prompt or a card answer."""
import json
import os
import unittest

from janus import checks, ledger, machine, orders, paths, session, store, workspace
from support.replay import MODEL_Q, FakeActor, PayloadBuilder, Replay, Workspace, answer_card, git, \
    show_card, use_git_env

AGENT = ("a2222222222222222", "janus:builder")
CHECK = ("node -e \"process.exit(require('fs').readFileSync('src/app.py','utf8')"
         ".includes('bad') ? 1 : 0)\"")
FILES = {
    "README.md": "# app\n",
    "src/app.py": "def greet():\n    return 'hi'\n",
    "package.json": json.dumps({"name": "app", "private": True, "scripts": {"test": CHECK}}),
    ".gitignore": "build/\n*.log\nnode_modules/\n",
}


class Base(unittest.TestCase):
    files = FILES

    def setUp(self):
        self.ws = Workspace(("app",), files=self.files)
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        use_git_env(self, self.env)
        self.app = self.ws.repos["app"]
        self.home = paths.state_home("default", self.env)
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.main = FakeActor(self.r, self.b)
        self.touches, self.cards_seen = 0, []
        self.before = self.ws.inventory()

    # --- the operator ----------------------------------------------------------------
    def prompt(self, text):
        self.touches += 1
        out = self.r.feed(self.b.user_prompt(text))
        self.assertEqual(out.exit, 0, out.stderr)
        return out

    def card(self, option, **by_header):
        """The main session calls AskUserQuestion; janus shows its card; the operator
        answers the first question with `option` (and others by header)."""
        card, tid, out = show_card(self.r, self.b)
        self.assertFalse(out.denied, out.stderr)
        self.cards_seen.append(card["questions"][0]["header"])
        self.touches += 1
        post = answer_card(self.r, self.b, card, tid, option, **by_header)
        self.assertEqual(post.exit, 0, post.stderr)
        return card, post

    def set_line(self, text):
        """`set ...` raises a confirm card (7.5; operator's decision 2026-12-08); the
        operator confirms. Returns what was said: the prompt's context and the answer's
        status line."""
        out = self.prompt(text)
        said = self.context(out)
        if "confirmation on a card" in said:
            card, post = self.card("Yes, do it")
            self.assertEqual(card["questions"][0]["header"], "Confirm")
            said += " confirmed"
        return said

    # --- the main session and the builder ---------------------------------------------
    def context(self, out):
        return out.output.get("hookSpecificOutput", {}).get("additionalContext", "")

    def lease(self):
        return session.read_lease(paths.PluginData(self.ws.plugin_data), self.b.session_id)

    def L(self):
        return ledger.Ledger(self.home.feature(self.lease()["feature"]), fold=machine.FOLD)

    def st(self):
        return self.L().view().state

    def prepare(self):
        slug = self.lease()["feature"]
        pre, resp = self.main.bash("janus prepare " + slug)
        self.assertFalse(pre.denied, pre.stderr)
        return pre

    def close(self):
        """23.6: the main session closes a built slice (`janus close`)."""
        pre, _ = self.main.bash("janus close " + self.lease()["feature"])
        self.assertFalse(pre.denied, pre.stderr)
        return pre

    def build(self, text, *, status="done"):
        """Spawn the authorised builder; it takes its order, writes, reports, stops."""
        tok = self.st()["authorised"]
        out = self.r.feed(self.b.pre_tool("Agent", {"subagent_type": "janus:builder", "prompt": tok,
                                                    "description": "build"}))
        self.assertEqual(out.decision, "allow", out.stderr)
        self.r.feed(self.b.subagent_start(*AGENT))
        agent = FakeActor(self.r, self.b, agent=AGENT)
        pre, _ = agent.bash("janus order " + tok)
        self.assertFalse(pre.denied, pre.stderr)
        wt = self.home.worktree(self.st()["slug"], "app")
        agent.write(wt / "src" / "app.py", text)
        agent.write(orders.draft_dir(self.home, tok) / "status.json",
                    json.dumps({"status": status, "note": "changed greet"}))
        out = self.r.feed(self.b.subagent_stop(*AGENT))
        self.assertEqual(out.exit, 0, out.stderr)
        return tok

    def first_use_to_build(self, text="/janus make greet say hello"):
        self.prompt(text)                                            # touch 1
        self.card("Register these")                                  # first use on a machine
        self.card("Small fix", Preset="Standard", Delegation="Ask me")  # touch 2
        self.assertEqual(self.st()["stage"], "setup")
        self.card("Approve")                                         # first use of the repo
        self.assertEqual(self.st()["stage"], "prepare")
        self.prepare()
        self.assertEqual(self.st()["stage"], "build")


class OneFileFixTest(Base):
    def test_first_use_three_touches_plus_register_and_setup(self):
        self.first_use_to_build()
        self.build("def greet():\n    return 'hello'\n")
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        card, _ = self.card("Approve")                               # touch 3
        self.assertIn("src/app.py", card["questions"][0]["question"])
        self.assertIn("feature/make-greet-say-hello", card["questions"][0]["question"])
        self.assertEqual(self.st()["stage"], "ship_prep")
        self.assertEqual(self.cards_seen, ["Register", "Size", "Setup", "Diff"])
        extra = {"Register", "Setup"}
        self.assertEqual(self.touches - len(extra), 3)
        self.assertEqual(self.ws.violations(self.before), [])
        # what was created
        fj = store.read_json(self.home.feature("make-greet-say-hello").dir / "feature.json", "feature")
        self.assertEqual((fj["id"], fj["size"], fj["preset"]), ("f1", "S", "standard"))
        self.assertEqual(fj["repos"]["app"]["branch"], "feature/make-greet-say-hello")
        self.assertEqual(st["task"]["owns"], ["."])
        self.assertEqual(st["task"]["checks"], ["test"])
        self.assertEqual(st["bases"]["app"]["commit"],
                         git(self.ws.env_git, self.app.checkout, "rev-parse", "origin/main").strip())

    def test_status_names_the_pending_workspace_card(self):
        """Found by the P1-24 live run: after the register card, `janus status` said
        only "no open feature", so the model guessed `janus next` with no feature and
        was denied. The intake card pending in the workspace ledger is the next action."""
        import io
        from janus import cli
        self.prompt("/janus make greet say hello")
        out = io.StringIO()
        cli.main(["status"], environ=self.env, out=out, err=io.StringIO())
        self.assertIn("next: call AskUserQuestion (janus shows the register card)", out.getvalue())
        self.card("Register these")
        out = io.StringIO()
        cli.main(["status"], environ=self.env, out=out, err=io.StringIO())
        self.assertIn("next: call AskUserQuestion (janus shows the intake card)", out.getvalue())

    def test_set_up_repo_takes_exactly_three_touches(self):
        self.first_use_to_build()
        self.build("def greet():\n    return 'hello'\n")
        self.card("Approve")
        # a second change in the same, now set-up, repo
        self.cards_seen, self.touches = [], 0
        out = self.prompt("/janus new greet with a name")
        self.assertIn("call AskUserQuestion", self.context(out))
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.assertEqual(self.st()["stage"], "prepare")  # checks approved: no setup card
        self.assertEqual(self.st()["feature"], "f2")
        self.prepare()
        self.build("def greet(name='you'):\n    return 'hi ' + name\n")
        self.card("Approve and commit")
        self.assertEqual(self.cards_seen, ["Size", "Diff"])
        self.assertEqual(self.touches, 3)
        self.assertTrue(self.st()["commit_requested"])
        self.assertEqual(self.ws.violations(self.before), [])


class ResizeTest(Base):
    def test_a_200_line_diff_parks_resize_and_raising_the_cap_reviews_it(self):
        self.first_use_to_build()
        body = "def greet():\n    return 'hello'\n" + "".join(f"x{i} = {i}\n" for i in range(198))
        self.build(body)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "resize")
        self.assertEqual(st["evaluated"]["lines"], 200)  # +199 -1
        card, _ = self.card("Raise the cap for this change")
        self.assertIn("150", card["questions"][0]["question"])
        self.assertEqual(self.st()["stage"], "diff_review")
        self.assertEqual(self.ws.violations(self.before), [])


class RequestChangesTest(Base):
    def test_typed_text_goes_into_the_next_order(self):
        self.first_use_to_build()
        self.build("def greet():\n    return 'hello'\n")
        self.card("Shout it: HELLO")  # free text on the diff card
        st = self.st()
        self.assertEqual((st["stage"], st["authorised"]), ("build", "f1.s0.t01.b2"))
        tok = self.build("def greet():\n    return 'HELLO'\n")
        order = orders.order_file(self.home, tok).read_text()
        self.assertIn("PREVIOUS ATTEMPT: the operator asked for changes: Shout it: HELLO", order)
        self.assertEqual(self.st()["stage"], "diff_review")

    def test_the_diff_card_is_withheld_while_the_answer_timeout_is_set(self):
        self.first_use_to_build()
        self.build("def greet():\n    return 'hello'\n")
        cfg = self.ws.base / "claude-config"
        cfg.mkdir(exist_ok=True)
        (cfg / "settings.json").write_text(json.dumps({"askUserQuestionTimeout": 60}))
        out = self.r.feed(self.b.pre_tool("AskUserQuestion", MODEL_Q))
        self.assertTrue(out.denied)
        self.assertIn("askUserQuestionTimeout", out.stderr)
        st = self.st()
        self.assertEqual((st["stage"], st["park"]["reason"]), ("diff_review", "answer_timeout"))
        (cfg / "settings.json").unlink()
        card, _ = self.card("Re-check")                               # the park card still shows
        self.assertIn("askUserQuestionTimeout", card["questions"][0]["question"])
        card, _ = self.card("Approve")                                # the diff card, again
        self.assertEqual(self.st()["stage"], "ship_prep")

    def test_a_click_waits_for_the_next_prompt(self):
        self.first_use_to_build()
        self.build("def greet():\n    return 'hello'\n")
        self.card("Request changes")
        self.assertIsNone(self.st()["authorised"])
        out = self.prompt("use double quotes")
        self.assertIn("change text staged for f1.s0.t01.b2", self.context(out))
        self.assertEqual(self.st()["change_note"], "use double quotes")
        self.assertIn("spawn janus:builder", self.context(out))


class PermissionModeParkTest(Base):
    def test_an_unprobed_mode_parks_until_the_operator_switches(self):
        self.first_use_to_build()
        self.b.permission_mode = "someNewMode"
        pre, _ = self.main.bash("janus status")
        st = self.st()
        self.assertEqual((st["park"] or {}).get("reason"), "permission_mode")
        self.assertEqual(st["cards"]["park"]["labels"], ["Re-check", "Abandon"])
        self.b.permission_mode = "default"
        self.card("Re-check")
        st = self.st()
        self.assertIsNone(st["park"])
        self.assertEqual(st["stage"], "build")
        self.assertIn("spawn janus:builder", machine.next_action(st).text)


class SetStagingTest(Base):
    def test_set_check_reissues_the_setup_card_with_the_value(self):
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.assertIn("confirmed", self.set_line("set check: lint=node -e 0"))
        card, _ = self.card("Approve")
        self.assertIn("node -e 0", card["questions"][0]["question"])
        self.assertEqual(sorted(c["id"] for c in checks.approved(self.home, "app")["checks"]),
                         ["lint", "test"])

    def test_set_recipe_stages_ignored_files_on_the_setup_card(self):
        co = self.ws.repos["app"].checkout
        (co / ".gitignore").write_text(".env.test\n")
        (co / ".env.test").write_text("A=1\n")
        (co / "tracked.txt").write_text("x\n")
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.set_line("set recipe: tracked.txt")                           # tracked: refused
        self.assertEqual(checks.staged(self.home, "app")["copy"], [])
        self.set_line("set recipe: .env.test")
        self.assertEqual(checks.staged(self.home, "app")["copy"], [".env.test"])
        card, _ = self.card("Approve")
        self.assertIn("Copied into each work tree from your checkout: .env.test",
                      card["questions"][0]["question"])
        self.assertEqual(checks.approved(self.home, "app")["copy"], [".env.test"])

    def test_set_discovery_lists_a_facts_file_through_the_set_line(self):
        rows = self.ws.base / "rows.jsonl"
        rows.write_text(json.dumps({"repo": "app", "kind": "provides", "key": "svc:x"}) + "\n")
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        self.set_line(f"set discovery: {rows}")
        ws = json.loads(self.home.workspace_json.read_text())
        self.assertEqual(ws["discovery"], [{"kind": "static", "path": str(rows)}])
        rows.write_text("{broken\n")
        self.set_line(f"set discovery: {rows}")                           # refused: unchanged
        self.assertEqual(len(json.loads(self.home.workspace_json.read_text())["discovery"]), 1)

    def test_set_on_nothing_pending_is_refused_with_the_reason(self):
        self.prompt("/janus make greet say hello")
        self.set_line("set check: npm test")  # confirmed, but nothing pending takes it
        self.assertFalse(checks.has_approved(self.home, "app"))

    def test_two_repos_need_set_repo_on_the_intake_card(self):
        self.ws.close()
        self.ws = Workspace(("app", "web"), files=FILES)
        self.addCleanup(self.ws.close)
        self.r, self.b = Replay(self.ws), PayloadBuilder(self.ws.repos["app"].checkout)
        self.env = self.ws.env()
        self.home = paths.state_home("default", self.env)
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        card, post = self.card("Small fix")
        self.assertIn("set repo:", card["questions"][0]["question"])
        self.assertIsNone(self.lease()["feature"])
        self.assertIn("confirmed", self.set_line("set repo: web"))
        card, _ = self.card("Small fix")
        self.assertEqual(self.st()["repo"], "web")


class FetchWaitTest(Base):
    def test_a_failed_fetch_parks_fetch_stale_and_the_old_base_can_be_used(self):
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        ws = store.read_json(self.home.workspace_json, "workspace")
        ws["fetch"]["max_age_s"] = 0  # no fetch is ever young enough unless it succeeds now
        store.write_json(self.home.workspace_json, "workspace", ws)
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        self.card("Approve")
        os.rename(self.app.remote, str(self.app.remote) + ".gone")  # the remote is unreachable
        self.prepare()
        st = self.st()
        self.assertEqual(st["park"]["reason"], "fetch_stale")
        labels = st["cards"]["park"]["labels"]
        self.assertEqual(labels[0], "Try again")
        self.assertTrue(labels[1].startswith("Use the base fetched"), labels)
        self.card(labels[1])
        self.assertEqual(self.st()["stage"], "prepare")
        self.prepare()
        self.assertEqual(self.st()["stage"], "build")
        self.assertEqual(self.ws.violations(self.before), [])


class RegistrationNetworkTest(Base):
    def test_prepare_reads_a_default_branch_the_local_refs_lack(self):
        git(self.ws.env_git, self.app.checkout, "remote", "set-head", "origin", "--delete")
        before = self.ws.inventory()
        out = self.prompt("/janus make greet say hello")
        self.assertIn("run `janus prepare`", self.context(out))
        pre, _ = self.main.bash("janus prepare")
        self.assertFalse(pre.denied, pre.stderr)
        self.assertEqual(workspace.load_draft(self.home)["detected"][0]["default_branch"], "main")
        card, _ = self.card("Register these")
        self.assertIn("base main", card["questions"][0]["question"])
        self.assertEqual(self.ws.violations(before), [])


if __name__ == "__main__":
    unittest.main()
