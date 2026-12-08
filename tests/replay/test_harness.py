"""P1-04: the replay harness itself. Its proofs: a do-nothing scenario leaves the
inventory equal; a scenario that writes into a main checkout fails it; a
deliberately drifted payload fails conformance."""
import copy
import unittest

from support import fixtures
from support.replay import (FakeActor, PayloadBuilder, Replay, Workspace, conformance, git,
                            pattern_regex)


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace(("app", "lib"))
        self.addCleanup(self.ws.close)
        self.before = self.ws.inventory()
        self.app = self.ws.repos["app"]

    def git(self, *args, cwd=None):
        return git(self.ws.env_git, cwd or self.app.checkout, *args)


class FootprintTest(Base):
    def test_do_nothing_scenario_leaves_inventory_equal(self):
        r = Replay(self.ws)
        b = PayloadBuilder(self.app.checkout)
        actor = FakeActor(r, b)
        r.feed(b.session_start())
        r.feed(b.user_prompt("what does this repo do?"))
        actor.read(self.app.checkout / "README.md")
        actor.bash("git status --short && ls")
        r.feed(b.stop())
        r.feed(b.session_end())
        self.assertTrue(all(o.exit == 0 for _, o in r.log), [o for _, o in r.log])
        self.assertEqual(self.ws.violations(self.before), [])

    def test_write_into_main_checkout_fails_the_inventory(self):
        r = Replay(self.ws)
        actor = FakeActor(r, PayloadBuilder(self.app.checkout))
        actor.write_in_main_checkout("app")
        self.assertEqual(self.ws.violations(self.before), ["app: path src/app.py changed"])

    def test_ignored_and_untracked_files_count(self):
        (self.app.checkout / "build" / "out.log").write_text("changed\n")
        (self.app.checkout / "scratch.txt").unlink()
        (self.app.checkout / "new.tmp").write_text("x")
        self.assertEqual(sorted(self.ws.violations(self.before)),
                         ["app: path build/out.log changed", "app: path new.tmp added",
                          "app: path scratch.txt removed"])

    def test_commit_in_main_checkout_is_caught(self):
        r = Replay(self.ws)
        actor = FakeActor(r, PayloadBuilder(self.app.checkout))
        (self.app.checkout / "src" / "app.py").write_text("x = 1\n")
        actor.commit_in(self.app.checkout)
        v = self.ws.violations(self.before)
        self.assertIn("app: ref refs/heads/main moved", v)
        self.assertIn("app: index changed", v)

    def test_git_metadata_changes_are_caught(self):
        self.git("config", "core.hooksPath", "/elsewhere")
        (self.app.checkout / ".git" / "info").mkdir(exist_ok=True)
        (self.app.checkout / ".git" / "info" / "exclude").write_text("*.x\n")
        (self.app.checkout / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\n")
        self.git("checkout", "-q", "-b", "operator-branch")
        v = self.ws.violations(self.before)
        for want in ("app: config changed", "app: exclude changed", "app: hooks changed",
                     "app: head changed", "app: ref refs/heads/operator-branch created"):
            self.assertIn(want, v)

    def test_what_janus_may_add_is_allowed(self):
        wt = self.ws.base / "janus" / "acme" / "wt" / "fix" / "app"
        self.git("worktree", "add", "-q", "-b", "feature/fix", str(wt), "main")
        # an upstream commit, then the one fetch janus is allowed: default branch only
        other = self.ws.base / "other"
        git(self.ws.env_git, self.ws.base, "clone", "-q", str(self.app.remote), str(other))
        (other / "up.txt").write_text("upstream\n")
        git(self.ws.env_git, other, "add", "-A")
        git(self.ws.env_git, other, "commit", "-q", "-m", "upstream")
        git(self.ws.env_git, other, "push", "-q", "origin", "main")
        self.git("fetch", "-q", "--no-write-fetch-head", "--refmap=", "origin",
                 "+refs/heads/main:refs/remotes/origin/main")
        self.assertEqual(self.ws.violations(self.before), [])

    def test_fetch_head_and_other_tracking_refs_are_not_allowed(self):
        other = self.ws.base / "other"
        git(self.ws.env_git, self.ws.base, "clone", "-q", str(self.app.remote), str(other))
        git(self.ws.env_git, other, "push", "-q", "origin", "main:side")
        self.git("fetch", "-q", "origin")
        v = self.ws.violations(self.before)
        self.assertIn("app: fetch_head changed", v)
        self.assertIn("app: ref refs/remotes/origin/side created", v)

    def test_branch_pattern(self):
        rx = pattern_regex("feature/{slug}")
        self.assertTrue(rx.match("feature/retry-budget"))
        self.assertFalse(rx.match("feature/"))
        self.assertFalse(rx.match("main"))
        self.assertFalse(rx.match("xfeature/a"))


class ConformanceTest(Base):
    def builder_payloads(self):
        b = PayloadBuilder(self.app.checkout)
        agent = ("a0123456789abcdef", "janus:builder")
        tid = b.tool_use_id()
        return [
            b.session_start(), b.user_prompt("/janus fix the greeting"),
            b.pre_tool("Bash", {"command": "janus status", "description": "status"}),
            b.post_tool("Bash", {"command": "janus status", "description": "status"},
                        {"stdout": "", "stderr": "", "interrupted": False, "isImage": False,
                         "noOutputExpected": False}, tool_use_id=tid),
            b.pre_tool("Read", {"file_path": "/x"}),
            b.pre_tool("Write", {"file_path": "/x", "content": "y"}),
            b.pre_tool("Edit", {"file_path": "/x", "old_string": "a", "new_string": "b",
                                "replace_all": False}),
            b.pre_tool("Bash", {"command": "janus order t1", "description": "order"}, agent=agent),
            b.subagent_start(*agent), b.subagent_stop(*agent, last_message="done"),
            b.stop(), b.session_end(),
        ]

    def test_builder_output_matches_fixtures(self):
        payloads = fixtures.current()
        for p in self.builder_payloads():
            with self.subTest(event=p["hook_event_name"], tool=p.get("tool_name"),
                              agent=bool(p.get("agent_id"))):
                self.assertEqual(conformance(p, payloads), [])

    def test_actor_payloads_conform(self):
        r = Replay(self.ws)  # Replay.feed checks conformance of every payload it sends
        actor = FakeActor(r, PayloadBuilder(self.app.checkout))
        actor.write(self.app.checkout / "notes.txt", "alpha\n")
        actor.edit(self.app.checkout / "notes.txt", "alpha", "beta")
        actor.read(self.app.checkout / "notes.txt")
        self.assertEqual(len(r.log), 6)

    def test_drifted_payload_fails_conformance(self):
        good = PayloadBuilder(self.app.checkout).pre_tool("Bash", {"command": "ls",
                                                                   "description": "list"})
        renamed = copy.deepcopy(good)
        renamed["toolInput"] = renamed.pop("tool_input")
        retyped = dict(good, effort="medium")
        extra = dict(good, origin={"kind": "human"})
        nested = copy.deepcopy(good)
        del nested["tool_input"]["description"]
        for drifted, want in [(renamed, "$.tool_input: missing"),
                              (retyped, "$.effort: type str"),
                              (extra, "$.origin: not in fixture"),
                              (nested, "$.tool_input.description: missing")]:
            errs = conformance(drifted)
            self.assertTrue(any(e.startswith(want) for e in errs), (want, errs))
        with self.assertRaises(AssertionError):
            Replay(self.ws).feed(retyped)

    def test_unknown_shape_has_no_reference(self):
        p = PayloadBuilder(self.app.checkout).pre_tool("NoSuchTool", {})
        self.assertTrue(conformance(p)[0].startswith("no fixture"))


if __name__ == "__main__":
    unittest.main()
