"""P6-01: a feature across two repos: each slice works in its repo's own work tree,
created when that repo first enters build; each repo has its own ship record; a
builder that changes the feature's other work tree is caught by reconciliation."""
import json
import os

from janus import checks
from support.replay import FakeActor, PayloadBuilder, Replay, Workspace, git
from tests.replay.test_slices import Agent
from tests.replay.test_small_path import Base, FILES


class TwoRepos(Base):
    def setUp(self):
        super().setUp()
        self.ws.close()
        self.ws = Workspace(("app", "lib"), files=FILES)
        self.addCleanup(self.ws.close)
        self.env = self.ws.env()
        os.environ.update(GIT_CONFIG_GLOBAL=self.env["GIT_CONFIG_GLOBAL"])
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
        self.prompt("set repo: app")
        self.card("Feature", Preset="Prototype", Delegation="Ask me")
        self.role("planner", {"spec.md": "# Bye\n\nBoth.\n\nR1: lib says bye.\nR2: app says bye.\n"})
        self.card("Approve")
        blob = git(self.ws.env_git, self.app.checkout, "rev-parse", "origin/main:src/app.py").strip()
        self.role("cartographer", {"style.md": "- strings [src/app.py@%s]\n" % blob[:12]})
        tasks = [{"id": "t01", "slice": 1, "title": "lib bye", "requirement_ids": ["R1"],
                  "owns": ["src/app.py"], "checks": ["test"]},
                 {"id": "t02", "slice": 2, "title": "app bye", "requirement_ids": ["R2"],
                  "owns": ["src/app.py"], "checks": ["test"]}]
        self.role("planner", {"design.md": "Lib first.\n",
                              "slices.json": json.dumps([{"n": 1, "repo": "lib", "title": "lib"},
                                                         {"n": 2, "repo": "app", "title": "app"}]),
                              "tasks.jsonl": "".join(json.dumps(t) + "\n" for t in tasks)})
        st = self.st()
        self.assertEqual((st["size"], st["repo"]), ("L", "lib"))          # two repos: L
        self.card("Approve and run this slice")
        self.prepare()
        lib_wt = self.home.worktree(st["slug"], "lib")
        self.assertTrue((lib_wt / ".git").exists())
        self.assertFalse(self.home.worktree(st["slug"], "app").exists())  # lazy: not yet
        b = self.agent("builder")
        b.take()
        b.edit(lib_wt / "src" / "app.py", "def greet():\n    return 'bye'\n")
        b.done()
        card, _ = self.card("Approve")                                    # lib's last slice
        self.assertEqual(card["questions"][0]["options"][0]["label"], "Approve and commit")
        self.assertEqual(self.st()["stage"], "ship_prep")
        git(self.ws.env_git, lib_wt, "add", "-A")
        git(self.ws.env_git, lib_wt, "commit", "-qm", "lib says bye")      # the operator commits
        self.prompt("committed")
        st = self.st()
        self.assertEqual((st["ship"], st["slice"], st["repo"]),
                         ({"app": "none", "lib": "committed"}, 2, "app"))
        self.card("Approve and run this slice")
        self.prepare()
        app_wt = self.home.worktree(st["slug"], "app")
        b = self.agent("builder")
        b.take()
        b.edit(app_wt / "src" / "app.py", "def greet():\n    return 'bye'\n")
        pre, _ = b.actor.bash("cd '%s' && echo x >> ../lib/src/app.py" % app_wt)
        self.assertFalse(pre.denied, pre.stderr)                          # the shell is not parsed
        b.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        self.r.feed(self.b.subagent_stop(*b.ids))
        self.assertEqual(self.st()["park"]["reason"], "foreign_change")
