"""Spec 23.3, gate 2, through the real hooks: the design's delta and its tasks' owners
are checked at ingest, the plan card shows who owns what, the builder's order carries
the surfaces it must use, the design's challenge is about ownership, and `Replan`
sends a task back to the planner."""
import json

from janus import checks
from support.replay import git
from tests.replay.test_slices import Agent
from tests.replay.test_small_path import Base

SPEC = "# Retry budget\n\nStop retrying.\n\nR1: a fourth retry is refused.\nR2: greet asks the budget.\n"
MAP = [{"concept": "Greeting", "paths": ["src/app.py"], "does": "says hello",
        "surface": [{"name": "greet", "path": "src/app.py"}]}]
DELTA = [{"concept": "RetryBudget", "repo": "app", "change": "new", "paths": ["src/retry/"],
          "surface": ["Budget"], "does": "counts attempts, refuses past the limit",
          "not": "time or config code", "reason": "nothing counts attempts today"}]
TASKS = [{"id": "t01", "slice": 1, "title": "the budget", "requirement_ids": ["R1"],
          "owner": "RetryBudget", "new": ["src/retry/budget.py", "tests/test_budget.py"],
          "checks": ["test"]},
         {"id": "t02", "slice": 1, "title": "greet asks the budget", "requirement_ids": ["R2"],
          "owner": "Greeting", "uses": ["RetryBudget"], "checks": ["test"], "depends_on": ["t01"]}]


class Flow(Base):
    preset = "Prototype"

    def setUp(self):
        super().setUp()
        self.n = 0

    def agent(self, role):
        self.n += 1
        return Agent(self, role, self.n)

    def role(self, role, files, expect=0):
        a = self.agent(role)
        order = a.take()
        for name, text in files.items():
            a.put(name, text)
        a.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        out = self.r.feed(self.b.subagent_stop(*a.ids))
        self.assertEqual(out.exit, expect, out.stderr)
        return order, out, a

    def to_design(self):
        self.prompt("/janus refuse a fourth retry")
        self.card("Register these")
        checks.stage(self.home, "app", [checks.make("app", "test", ["node", "-e", "process.exit(0)"])])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.card("Feature", Preset=self.preset, Delegation="Ask me")
        self.role("planner", {"spec.md": SPEC})
        if self.preset == "Standard":
            self.role("reviewer", {"items.json": "[]"})
        self.card("Approve")
        blob = git(self.ws.env_git, self.app.checkout, "rev-parse", "origin/main:src/app.py").strip()
        self.role("cartographer", {"style.md": f"- plain functions [src/app.py@{blob[:12]}]\n",
                                   "owners.json": json.dumps(MAP)})

    def design(self, tasks=TASKS, delta=DELTA, expect=0):
        return self.role("planner", {
            "design.md": "A budget, then greet asks it.\n", "delta.json": json.dumps(delta),
            "slices.json": json.dumps([{"n": 1, "repo": "app", "title": "budget"}]),
            "tasks.jsonl": "".join(json.dumps(t) + "\n" for t in tasks)}, expect)


class Gate2(Flow):
    def test_each_ownership_rule_refuses_the_design_with_one_line(self):
        self.to_design()
        bad = [dict(TASKS[0], owner="Greeting"), TASKS[1]]              # t01's files are RetryBudget's
        _, out, a = self.design(tasks=bad, expect=2)
        self.assertIn("t01: path src/retry/budget.py is outside its owner Greeting (src/app.py)",
                      out.stderr)
        self.assertNotIn("tests/test_budget.py", out.stderr)            # tests are exempt
        # the one retry: a second copy of an owned concept
        a.put("tasks.jsonl", "".join(json.dumps(t) + "\n" for t in TASKS))
        a.put("delta.json", json.dumps(DELTA + [dict(DELTA[0], concept="Greeting", paths=["src/g/"])]))
        self.r.feed(self.b.subagent_stop(*a.ids, stop_hook_active=True))
        st = self.st()
        done = [e["data"] for e in self.L().events() if e["ev"] == "order_completed"][-1]
        self.assertEqual(done["status"], "wrong_output")
        self.assertIn("Greeting is already in the map of app: one concept has one owner",
                      json.dumps(done))
        self.assertIsNone(st["plan"] if "plan" in st else None)

    def test_the_plan_card_shows_the_delta_and_the_order_carries_the_surface(self):
        self.to_design()
        order, _, _ = self.design()
        self.assertIn("app: Greeting [src/app.py]: says hello; surface: greet", order)   # the map
        st = self.st()
        self.assertEqual(st["plan"], {"1": ["t01", "t02"]})
        card, _ = self.card("Approve and run this slice")
        text = card["questions"][0]["question"]
        self.assertIn("Ownership:\n  New owner   RetryBudget   src/retry/   counts attempts", text)
        self.assertIn("  Tasks in    Greeting", text)
        self.assertIn("Design: 2 tasks.", text)
        self.prepare()
        wt = self.home.worktree(self.st()["slug"], "app")
        b = self.agent("builder")
        order = b.take()
        self.assertIn("YOU MAY EDIT: src/retry/   NEW: src/retry/budget.py tests/test_budget.py", order)
        self.assertNotIn("USE, DO NOT RE-IMPLEMENT", order)             # t01 uses nobody
        b.edit(wt / "src" / "retry" / "budget.py", "class Budget:\n    def allow(self, n):\n"
                                                    "        return n < 4\n")
        b.edit(wt / "tests" / "test_budget.py", "def test_budget():\n    assert True\n")
        b.done()
        b = self.agent("builder")
        order = b.take()                                                # t02: owner Greeting
        self.assertIn("YOU MAY EDIT: src/app.py", order)
        self.assertIn("USE, DO NOT RE-IMPLEMENT (call these; write no second copy):\n"
                      "RetryBudget.Budget: class Budget  [src/retry/budget.py:1]", order)
        out = b.actor.write(wt / "src" / "retry" / "budget.py", "x = 1\n")[0]
        self.assertTrue(out.denied)                                     # another owner's file


class Gate2Standard(Flow):
    preset = "Standard"

    def test_the_designs_challenge_is_about_ownership_and_replan_goes_back_to_the_planner(self):
        self.to_design()
        self.design()
        order, _, _ = self.role("reviewer", {"items.json": "[]"})
        self.assertIn("on one question: ownership", order)
        self.assertIn("--- ownership map", order)
        self.card("Approve and run this slice")
        self.prepare()
        wt = self.home.worktree(self.st()["slug"], "app")
        b = self.agent("builder")
        b.take()
        b.edit(wt / "src" / "retry" / "budget.py", "class Budget:\n    pass\n")
        pre, _ = b.actor.bash(f"cd '{wt}' && echo 'x = 1' >> src/app.py")   # outside its owner
        b.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        self.r.feed(self.b.subagent_stop(*b.ids))
        self.r.feed(self.b.subagent_stop(*b.ids, stop_hook_active=True))
        self.assertEqual(self.st()["park"]["reason"], "outside_ownership")
        card, _ = self.card("Replan")
        self.assertEqual([o["label"] for o in card["questions"][0]["options"]],
                         ["Retry with a note", "Accept the paths into this task", "Replan", "Abandon"])
        st = self.st()
        tok = st["authorised"]
        self.assertEqual((st["stage"], st["orders"][tok]["kind"]), ("design", "design_delta"))
        p = self.agent("planner")
        order = p.take()
        self.assertIn("Why: task t01 cannot be built as designed (outside ownership: src/app.py)", order)
