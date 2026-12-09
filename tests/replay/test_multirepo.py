"""P6-01: a feature across two repos: each slice works in its repo's own work tree,
created when that repo first enters build; each repo has its own ship record; a
builder that changes the feature's other work tree is caught by reconciliation."""
import json

from janus import checks, machine
from support.replay import APP_MAP, FakeActor, git, PayloadBuilder, Replay, use_git_env, with_examples, Workspace
from tests.replay.test_slices import Agent
from tests.replay.test_small_path import Base, FILES


LIB_DELTA = [{"concept": "Lib", "repo": "lib", "change": "mapped", "paths": ["src/"],
              "does": "the library"}]


class TwoRepos(Base):
    def setUp(self):
        super().setUp()
        self.ws.close()
        self.ws = Workspace(("app", "lib"), files=FILES)
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        use_git_env(self, self.env)
        self.app = self.ws.repos["app"]
        from janus import paths
        self.home = paths.state_home("default", self.env)
        self.r = Replay(self.ws)
        self.b = PayloadBuilder(self.app.checkout)
        self.main = FakeActor(self.r, self.b)
        self.before = self.ws.inventory()
        self.n = 0

    def agent(self, role):
        self.n += 1
        return Agent(self, role, self.n)

    def role(self, role, files):
        a = self.agent(role)
        a.take()
        for k, v in files.items():
            a.put(k, v)
        a.done()

    def test_slices_per_repo_and_the_other_work_tree_guarded(self):
        self.prompt("/janus make lib and app say bye")
        self.card("Register these")
        for r in ("app", "lib"):
            checks.stage(self.home, r, [checks.make(r, "test", ["node", "-e", "process.exit(0)"])])
            checks.approve(self.home, r, checks.proposal_hash(self.home, r))
        self.set_line("set repo: app")
        self.card("Feature", Preset="Prototype", Delegation="Ask me")
        self.role("planner", {"spec.md": with_examples("# Bye\n\nBoth.\n\nR1: lib says bye.\nR2: app says bye.\n")})
        self.card("Approve")
        blob = git(self.ws.env_git, self.app.checkout, "rev-parse", "origin/main:src/app.py").strip()
        self.role("cartographer", {"style.md": f"- strings [src/app.py@{blob[:12]}]\n", "owners.json": APP_MAP})
        tasks = [{"id": "t01", "slice": 1, "title": "lib bye", "requirement_ids": ["R1"],
                  "owner": "Lib", "owns": ["src/app.py"], "checks": ["test"]},
                 {"id": "t02", "slice": 2, "title": "app bye", "requirement_ids": ["R2"],
                  "owner": "App", "owns": ["src/app.py"], "checks": ["test"]}]
        # the cartographer mapped the feature's repo; the planner maps the other one
        self.role("planner", {"design.md": "Lib first.\n", "delta.json": json.dumps(LIB_DELTA),
                              "slices.json": json.dumps([{"n": 1, "repo": "lib", "title": "lib"},
                                                         {"n": 2, "repo": "app", "title": "app"}]),
                              "tasks.jsonl": "".join(json.dumps(t) + "\n" for t in tasks)})
        st = self.st()
        self.assertEqual((st["size"], st["repo"]), ("feature", "lib"))
        card, _ = self.card("Approve and run this slice")                 # the one plan card
        self.assertIn("Mapped      Lib   src/", card["questions"][0]["question"])
        self.prepare()
        lib_wt = self.home.worktree(st["slug"], "lib")
        self.assertTrue((lib_wt / ".git").exists())
        self.assertFalse(self.home.worktree(st["slug"], "app").exists())  # lazy: not yet
        b = self.agent("builder")
        b.take()
        b.edit(lib_wt / "src" / "app.py", "def greet():\n    return 'bye'\n")
        b.done()
        self.close()
        card, _ = self.card("Approve")                                    # lib's last slice
        self.assertEqual(card["questions"][0]["options"][0]["label"], "Approve and commit")
        self.assertEqual(self.st()["stage"], "ship_prep")
        git(self.ws.env_git, lib_wt, "add", "-A")
        git(self.ws.env_git, lib_wt, "commit", "-qm", "lib says bye")      # the operator commits
        self.prompt("committed")
        st = self.st()
        self.assertEqual((st["ship"], st["slice"], st["repo"], st["stage"]),
                         ({"app": "none", "lib": "committed"}, 2, "app", "prepare"))
        self.assertEqual(st["grant"]["kind"], "slice")                    # no second plan card
        self.prepare()
        app_wt = self.home.worktree(st["slug"], "app")
        b = self.agent("builder")
        b.take()
        b.edit(app_wt / "src" / "app.py", "def greet():\n    return 'bye'\n")
        pre, _ = b.actor.bash(f"cd '{app_wt}' && echo x >> ../lib/src/app.py")
        self.assertFalse(pre.denied, pre.stderr)                          # the shell is not parsed
        b.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        self.r.feed(self.b.subagent_stop(*b.ids))
        self.assertEqual(self.st()["park"]["reason"], "foreign_change")


class ProviderFirst(TwoRepos):
    """P6-05: a consumer slice waits in awaiting_external for the provider's release."""

    def to_awaiting(self):
        self.prompt("/janus make lib and app say bye")
        self.card("Register these")
        for r in ("app", "lib"):
            checks.stage(self.home, r, [checks.make(r, "test", ["node", "-e", "process.exit(0)"])])
            checks.approve(self.home, r, checks.proposal_hash(self.home, r))
        self.set_line("set repo: lib")
        self.card("Feature", Preset="Prototype", Delegation="Ask me")
        self.role("planner", {"spec.md": with_examples("# Bye\n\nBoth.\n\nR1: lib says bye.\nR2: app says bye.\n")})
        self.card("Approve")
        blob = git(self.ws.env_git, self.app.checkout, "rev-parse", "origin/main:src/app.py").strip()
        self.role("cartographer", {"style.md": f"- strings [src/app.py@{blob[:12]}]\n", "owners.json": APP_MAP})
        tasks = [{"id": "t01", "slice": 1, "title": "lib bye", "requirement_ids": ["R1"],
                  "owner": "App", "owns": ["src/app.py"], "checks": ["test"]},
                 {"id": "t02", "slice": 2, "title": "app bye", "requirement_ids": ["R2"],
                  "owner": "Consumer", "owns": ["src/app.py"], "checks": ["test"]}]
        delta = [{"concept": "Consumer", "repo": "app", "change": "mapped", "paths": ["src/"]}]
        self.role("planner", {"design.md": "Lib first.\n", "delta.json": json.dumps(delta),
                              "slices.json": json.dumps([{"n": 1, "repo": "lib", "title": "lib"},
                                                         {"n": 2, "repo": "app", "title": "app",
                                                          "depends_on_release_of": [1]}]),
                              "tasks.jsonl": "".join(json.dumps(t) + "\n" for t in tasks)})
        self.card("Approve and run this slice")
        self.prepare()
        self.lib_wt = self.home.worktree(self.st()["slug"], "lib")
        b = self.agent("builder")
        b.take()
        b.edit(self.lib_wt / "src" / "app.py", "def greet():\n    return 'bye'\n")
        b.done()
        self.close()
        self.card("Approve")
        git(self.ws.env_git, self.lib_wt, "add", "-A")
        git(self.ws.env_git, self.lib_wt, "commit", "-qm", "lib says bye")
        self.shipped = git(self.ws.env_git, self.lib_wt, "rev-parse", "HEAD").strip()
        self.prompt("committed")
        st = self.st()
        self.assertEqual(st["stage"], "awaiting_external")
        self.assertEqual(machine.current_gate(st), "release")                # issued at once
        self.assertEqual(st["cards"]["release"]["status"], "issued")
        self.lib = self.ws.repos["lib"].checkout
        return st

    def land(self, how):
        """What a merge on the provider's remote looks like after janus's fetch."""
        base = git(self.ws.env_git, self.lib, "rev-parse", "origin/main").strip()
        if how == "merge":
            target = self.shipped
        else:
            git(self.ws.env_git, self.lib, "checkout", "-q", "--detach", base)
            if how == "rebase":
                (self.lib / "NOTES").write_text("someone else's change\n")
                git(self.ws.env_git, self.lib, "add", "NOTES")
                git(self.ws.env_git, self.lib, "commit", "-qm", "unrelated")
                git(self.ws.env_git, self.lib, "cherry-pick", self.shipped)
            else:  # squash: one commit with exactly the change's tree
                git(self.ws.env_git, self.lib, "read-tree", "-u", "--reset", self.shipped + "^{tree}")
                git(self.ws.env_git, self.lib, "commit", "-qm", "squashed")
            target = git(self.ws.env_git, self.lib, "rev-parse", "HEAD").strip()
            git(self.ws.env_git, self.lib, "checkout", "-q", "main")
        git(self.ws.env_git, self.lib, "push", "-q", "origin", f"{target}:refs/heads/main")

    def test_consumer_waits_and_each_merge_kind_confirms_without_a_click(self):
        for how in ("merge", "squash", "rebase"):
            with self.subTest(how=how):
                self.setUp()
                st = self.to_awaiting()
                self.assertIsNone(st["authorised"])                            # nothing builds yet
                # the operator pushes the shipped provider branch: no park (ship record is set)
                git(self.ws.env_git, self.lib_wt, "push", "-q", "origin", "HEAD:refs/heads/feature/x")
                self.land(how)
                git(self.ws.env_git, self.lib, "fetch", "-q", "origin")       # janus's fetch
                self.prompt("anything new?")
                st = self.st()
                self.assertIsNone(st["park"])
                self.assertEqual((st["stage"], st["slice"], st["repo"]), ("prepare", 2, "app"))
                self.assertIn(st["released"]["lib"]["how"],
                              {"merge": ("ancestry",), "squash": ("tree", "patch-id"),  # one commit
                               "rebase": ("patch-id",)}[how])

    def test_released_answer_then_the_consumer_base_from_a_later_fetch(self):
        self.to_awaiting()
        self.card("Released")
        st = self.st()
        self.assertEqual(st["stage"], "awaiting_external")                 # 13.5: not yet
        self.assertIn("janus prepare", machine.next_action(st).text)
        released_at = st["released"]["lib"]["at"]
        self.prepare()                                    # the wait point, then the base (23.3)
        st = self.st()
        self.assertEqual((st["stage"], st["repo"]), ("build", "app"))
        from janus import fetch
        import datetime
        at = datetime.datetime.fromisoformat(released_at.replace("Z", "+00:00")).timestamp()
        app = fetch.read_result(self.home, "app")
        self.assertGreaterEqual(app.get("finished") or 0, at)  # the consumer, after the answer
        res = fetch.read_result(self.home, "app")
        self.assertGreaterEqual(res.get("finished") or 0, at - 1)  # ledger stamps are to the second

    def test_released_answer_without_a_later_fetch_parks_fetch_stale(self):
        self.to_awaiting()
        git(self.ws.env_git, self.ws.repos["app"].checkout, "remote", "set-url", "origin",
            str(self.ws.base / "gone.git"))
        self.card("Released")
        self.prepare()
        st = self.st()
        self.assertEqual((st["park"] or {}).get("reason"), "fetch_stale")
        self.assertEqual(st["stage"], "awaiting_external")
        card, _ = self.card("Try again")                                       # still offline
        self.assertEqual(self.st()["stage"], "awaiting_external")
        self.assertIsNone(self.st()["park"])
        self.prepare()
        self.assertEqual(self.st()["park"]["reason"], "fetch_stale")
        old = next(l for l in self.st()["cards"]["park"]["labels"]
                   if l.startswith("Use the base fetched"))
        self.card(old)
        self.prepare()
        st = self.st()
        self.assertIsNone(st["park"])
        self.assertEqual((st["stage"], st["repo"]), ("build", "app"))
