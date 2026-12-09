"""P5-01 replay: a two-slice feature walks table 6.2 through the real hooks: intake,
spec, cartographer, design (with the plan recorded and pointers stamped), plan card,
prepare, each task's builder (its own owns and its code inlined), the slice card, the
second slice's plan card, the last slice card with Approve and commit, ship prep."""
import json

from janus import checks, decisions, machine, orders
from support.replay import APP_MAP, FakeActor, git, with_examples
from tests.replay.test_small_path import Base



class Agent:
    def __init__(self, t, role, n):
        self.t, self.ids = t, (f"a{n:015d}{len(role)}", "janus:" + role)
        self.actor = FakeActor(t.r, t.b, agent=self.ids)

    def take(self):
        tok = self.t.st()["authorised"]
        self.t.r.feed(self.t.b.subagent_start(*self.ids))
        pre, _ = self.actor.bash("janus order " + tok)
        self.t.assertFalse(pre.denied, pre.stderr)
        self.tok = tok
        return orders.order_file(self.t.home, tok).read_text()

    def put(self, name, text):
        pre, _ = self.actor.write(orders.draft_dir(self.t.home, self.tok) / name, text)
        self.t.assertFalse(pre.denied, pre.stderr)

    def edit(self, path, text):
        pre, _ = self.actor.write(path, text)
        self.t.assertFalse(pre.denied, pre.stderr)

    def done(self):
        self.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        out = self.t.r.feed(self.t.b.subagent_stop(*self.ids))
        self.t.assertEqual(out.exit, 0, out.stderr)


class TwoSlices(Base):
    def setUp(self):
        super().setUp()
        self.n = 0

    def agent(self, role):
        self.n += 1
        return Agent(self, role, self.n)

    def to_plan(self, **intake):
        self.prompt("/janus add a farewell to the app")
        self.card("Register these")
        checks.stage(self.home, "app", [checks.make("app", "test", ["node", "-e", "process.exit(0)"])])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.intake_card, _ = self.card("Feature", Preset="Prototype", Delegation="Ask me", **intake)
        self.assertEqual(self.st()["stage"], "spec")
        a = self.agent("planner")
        a.take()
        a.put("spec.md", with_examples("# Farewell\n\nSay bye.\n\nR1: greet says hello.\nR2: bye says bye.\n"))
        a.done()
        self.card("Approve")                                            # spec card
        c = self.agent("cartographer")
        order = c.take()
        self.assertIn("src/app.py@", order)
        blob = git(self.ws.env_git, self.app.checkout, "rev-parse", "origin/main:src/app.py").strip()
        c.put("style.md", f"- functions return strings [src/app.py@{blob[:12]}]\n")
        c.put("owners.json", APP_MAP)
        c.done()
        p = self.agent("planner")
        order = p.take()
        self.assertIn("Design the approved spec", order)
        self.assertIn("--- ownership map", order)
        self.assertIn("app: App [src/]: the application's code", order)   # the cartographer's row
        p.put("design.md", "Two slices.\n")
        p.put("delta.json", "[]")                                         # every owner is mapped
        p.put("slices.json", json.dumps([{"n": 1, "repo": "app", "title": "hello"},
                                         {"n": 2, "repo": "app", "title": "bye"}]))
        tasks = [{"id": "t01", "slice": 1, "title": "greet says hello", "requirement_ids": ["R1"],
                  "owner": "App", "owns": ["src/app.py"], "checks": ["test"],
                  "pointers": [{"path": "src/app.py", "lines": [1, 2], "why": "greet"}]},
                 {"id": "t02", "slice": 1, "title": "add bye", "requirement_ids": ["R2"],
                  "owner": "App", "new": ["src/bye.py"], "checks": ["test"]},
                 {"id": "t03", "slice": 2, "title": "bye says bye", "requirement_ids": ["R2"],
                  "owner": "App", "owns": ["src/bye.py"], "checks": ["test"], "depends_on": ["t02"]}]
        p.put("tasks.jsonl", "".join(json.dumps(t) + "\n" for t in tasks))
        p.done()
        st = self.st()
        self.assertEqual(st["plan"], {"1": ["t01", "t02"], "2": ["t03"]})
        stamped = [json.loads(l) for l in (self.home.feature(st["slug"]).dir / "tasks.jsonl")
                   .read_text().splitlines()]
        self.assertEqual(stamped[0]["pointers"][0]["blob"], blob)
        self.assertEqual(stamped[1]["owns"], ["src/"])                    # 23.3: its owner's paths
        return blob

    def test_two_slice_feature_walks_the_table(self):
        self.to_plan()
        self.card("Approve and run this slice")                         # plan card, slice 1
        self.assertEqual(self.st()["stage"], "prepare")
        self.prepare()
        self.assertEqual(self.st()["authorised"], "f1.s1.t01.b1")
        wt = self.home.worktree(self.st()["slug"], "app")
        b = self.agent("builder")
        order = b.take()
        self.assertIn("greet says hello Requirements: R1: greet says hello", order)
        self.assertIn("    1  def greet():", order)                    # code inlined
        self.assertIn("YOU MAY EDIT: src/app.py", order)
        self.assertIn("functions return strings", order)               # the card's rule
        out = b.actor.write(wt / "src" / "bye.py", "x = 1\n")[0]
        self.assertTrue(out.denied)                                    # not t01's file
        b.edit(wt / "src" / "app.py", "def greet():\n    return 'hello'\n")
        b.done()
        self.assertEqual(self.st()["authorised"], "f1.s1.t02.b1")
        b = self.agent("builder")
        b.take()
        b.edit(wt / "src" / "bye.py", "def bye():\n    return 'bye'\n")
        b.done()
        st = self.st()
        self.assertEqual((st["stage"], st["tasks_done"]), ("build", ["t01", "t02"]))
        self.assertEqual(machine.next_action(st).verb, "janus close")     # 23.6
        self.close()
        self.assertEqual(self.st()["stage"], "slice_ready")
        card, _ = self.card("Approve")                                  # slice card
        self.assertEqual([o["label"] for o in card["questions"][0]["options"]],
                         ["Approve", "Request changes", "Park"])
        # 23.3: no second design and no second plan card; slice 2 builds under a new
        # grant of the kind the plan card chose
        st = self.st()
        self.assertEqual((st["stage"], st["slice"], st["grant"]["kind"]), ("build", 2, "slice"))
        self.assertEqual(sum(1 for e in self.L().events() if e["ev"] == "card_issued"
                             and e["data"]["gate"] == "plan"), 1)
        b = self.agent("builder")
        b.take()
        b.edit(wt / "src" / "bye.py", "def bye():\n    return 'bye!'\n")
        b.done()
        self.close()
        trace = json.loads((self.home.feature(self.st()["slug"]).dir / "trace.json").read_text())
        self.assertEqual({r: v["status"] for r, v in trace["requirements"].items()},
                         {"R1": "by eye", "R2": "by eye"})
        card, _ = self.card("Approve and commit")                       # the last slice
        self.assertIn("Requirements: 0 met, 2 by eye, 0 failed, 0 untested.\nCheck by eye, R1: read it.",
                      card["questions"][0]["question"])
        self.assertEqual(card["questions"][0]["options"][0]["label"], "Approve and commit")
        st = self.st()
        self.assertEqual((st["stage"], st["commit_requested"]), ("ship_prep", True))
        self.assertEqual(self.ws.violations(self.before), [])


class ClickedRequestChanges(TwoSlices):
    """A click on `Request changes` waits for the next prompt on every card that has
    it, not only the diff card: the text goes to the planner as a delta order."""

    def spec_card(self):
        self.prompt("/janus add a farewell to the app")
        self.card("Register these")
        checks.stage(self.home, "app", [checks.make("app", "test", ["node", "-e", "process.exit(0)"])])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        self.card("Feature", Preset="Prototype", Delegation="Ask me")
        a = self.agent("planner")
        a.take()
        a.put("spec.md", with_examples("# Farewell\n\nSay bye.\n\nR1: greet says hello.\nR2: bye says bye.\n"))
        a.done()

    def staged(self, text, kind):
        self.assertTrue(self.st()["awaiting_note"])
        out = self.prompt(text)
        st = self.st()
        tok = st["authorised"]
        self.assertIn(f"change text staged for {tok}", self.context(out))
        self.assertEqual((st["orders"][tok]["kind"], st["change_note"], st["awaiting_note"]),
                         (kind, text, False))
        self.assertIn("spawn janus:planner", self.context(out))

    def test_on_the_spec_card(self):
        self.spec_card()
        self.card("Request changes")
        self.staged("also say goodnight", "spec_delta")

    def test_on_the_plan_card(self):
        self.to_plan()
        self.card("Request changes")
        self.staged("one slice is enough", "design_delta")

    def test_on_the_slice_card(self):
        self.to_plan()
        self.card("Approve and run this slice")
        self.prepare()
        wt = self.home.worktree(self.st()["slug"], "app")
        for path, text in (("app.py", "def greet():\n    return 'hello'\n"),
                           ("bye.py", "def bye():\n    return 'bye'\n")):
            b = self.agent("builder")
            b.take()
            b.edit(wt / "src" / path, text)
            b.done()
        self.close()
        self.card("Request changes")
        self.staged("bye should take a name", "design_delta")


class ScopeChange(TwoSlices):
    """7.5: a spec delta marks the tasks whose requirements it changed; the ones already
    built are named as stale."""

    def test_a_changed_requirement_marks_its_tasks_stale(self):
        self.to_plan()
        self.card("Approve and run this slice")
        self.prepare()
        wt = self.home.worktree(self.st()["slug"], "app")
        for path, text in (("app.py", "def greet():\n    return 'hello'\n"),
                           ("bye.py", "def bye():\n    return 'bye'\n")):
            b = self.agent("builder")
            b.take()
            b.edit(wt / "src" / path, text)
            b.done()
        self.prompt("scope: bye should say farewell")
        self.card("Yes, do it")
        st = self.st()
        self.assertEqual((st["stage"], st["orders"][st["authorised"]]["kind"]), ("spec", "spec_delta"))
        p = self.agent("planner")
        p.take()
        p.put("spec.md", with_examples("# Farewell\n\nSay bye.\n\nR1: greet says hello.\nR2: bye says farewell.\n"))
        p.done()
        st = self.st()
        self.assertEqual(st["stale_tasks"], ["t02", "t03"])        # R2's tasks; R1's is untouched
        self.assertEqual(decisions.stale_done(st), ["t02"])          # t03 is not built yet
        stale = [e["data"] for e in self.L().events() if e["ev"] == "tasks_stale"]
        self.assertEqual(stale[0]["requirements"], ["R2"])


class Resize(TwoSlices):
    """6.3: a small fix over its caps goes on as a feature. The work already built
    stays in the work tree, and the feature's first task is judged on its own change."""

    def role(self, role, files):
        a = self.agent(role)
        order = a.take()
        for name, text in files.items():
            a.put(name, text)
        a.done()
        return order

    def test_a_small_fix_over_its_caps_goes_on_as_a_feature(self):
        self.first_use_to_build()
        big = "def greet():\n    return 'hello'\n" + "".join(f"x{i} = {i}\n" for i in range(198))
        self.build(big)
        self.assertEqual(self.st()["park"]["reason"], "resize")
        card, _ = self.card("Re-size to a feature")
        self.assertEqual([o["label"] for o in card["questions"][0]["options"]],
                         ["Raise the cap for this change", "Re-size to a feature", "Abandon"])
        st = self.st()
        self.assertEqual((st["stage"], st["size"], st["park"]), ("spec", "feature", None))
        order = self.role("planner", {"spec.md": with_examples("# Greeting\n\nSay hello.\n\nR1: greet says hello.\n")})
        self.assertIn("began as a small fix", order)
        self.assertIn("1 files, 200 changed lines", order)
        self.role("reviewer", {"items.json": "[]"})
        self.card("Approve")                                           # the spec card
        check = checks.runnable(self.home, "app")[0]["id"]
        task = {"id": "t01", "slice": 1, "title": "greet says hello", "requirement_ids": ["R1"],
                "owner": "App", "owns": ["src/app.py"], "checks": [check]}
        # a resized small fix has had no cartographer: the planner maps what it touches
        delta = [{"concept": "App", "repo": "app", "change": "mapped", "paths": ["src/"],
                  "does": "the application"}]
        self.role("planner", {"design.md": "One task.\n", "delta.json": json.dumps(delta),
                              "slices.json": json.dumps([{"n": 1, "repo": "app", "title": "hello"}]),
                              "tasks.jsonl": json.dumps(task) + "\n"})
        self.role("reviewer", {"items.json": "[]"})
        self.card("Approve and run this slice")
        st = self.st()
        self.assertEqual((st["stage"], st["size"]), ("build", "feature"))    # prepared already
        wt = self.home.worktree(st["slug"], "app")
        self.assertIn("x197 = 197", (wt / "src" / "app.py").read_text())  # the first attempt is kept
        b = self.agent("builder")
        b.take()
        b.edit(wt / "src" / "app.py", big + "y = 1\n")
        b.done()
        j = self.agent("judge")
        order = j.take()
        self.assertIn("y = 1", order)
        self.assertNotIn("+x100 = 100", order)                         # judged on its own change
        j.put("status.json", json.dumps({"status": "approve", "note": "ok"}))
        self.r.feed(self.b.subagent_stop(*j.ids))
        self.close()                                                    # 23.6, then what nobody asked for
        order = self.role("reviewer", {"findings.json": "[]"})
        self.assertIn("what was built that no requirement asked for", order)
        self.assertEqual(self.st()["stage"], "slice_ready")


class WorkflowRule(TwoSlices):
    """P5-03: PreToolUse(Workflow) allows janus:slice with exactly the grant's args."""

    def test_only_the_grant_args_run(self):
        self.to_plan()
        self.card("Approve and run this slice")
        self.prepare()
        st = self.st()
        args = machine.grant_args(st)
        nxt = machine.next_action(st)
        self.assertEqual(nxt.verb, "Workflow")
        self.assertIn(json.dumps(args, separators=(",", ":")), nxt.text)
        def wf(ti):
            self.r.check = "script" not in ti and "scriptPath" not in ti and "name" in ti
            ti = dict(ti, args=json.dumps(ti["args"]) if not isinstance(ti["args"], str) else ti["args"])
            out = self.r.feed(self.b.pre_tool("Workflow", ti))
            self.r.check = True
            return out
        self.assertTrue(wf({"name": "janus:slice", "args": args, "script": "agent('x')"}).denied)
        self.assertTrue(wf({"name": "janus:slice", "args": dict(args, steps=args["steps"][:1])}).denied)
        self.r.feed(self.b.user_prompt("go on"))  # three denials of one rule in a turn would park
        self.assertTrue(wf({"name": "other", "args": args}).denied)
        self.assertTrue(wf({"scriptPath": "/x.js", "resumeFromRunId": "r1", "args": args}).denied)
        self.r.feed(self.b.user_prompt("go on"))
        out = wf({"name": "janus:slice", "args": json.dumps(args)})
        self.assertEqual(out.decision, "allow", out.stderr)
        self.assertEqual(self.st()["workflow"], "g1")
        self.assertIn("wait for the workflow", machine.next_action(self.st()).text)
        self.assertTrue(wf({"name": "janus:slice", "args": args}).denied)  # one run at a time
        # the run ends early: a task notification, and janus offers it again, fresh
        self.r.feed(self.b.user_prompt("<task-notification><status>completed</status></task-notification>"))
        self.assertIsNone(self.st()["workflow"])
        self.assertEqual(machine.next_action(self.st()).verb, "Workflow")


class WherePlan(TwoSlices):
    """P5-10: the plan card asks `Where 1` for an eligible repo; `Here` prepares in place."""

    def test_here_prepares_in_place(self):
        git(self.ws.env_git, self.app.checkout, "checkout", "-q", "-b", "topic")
        (self.app.checkout / "scratch.txt").unlink(missing_ok=True)  # the fixture's own: a clean checkout
        self.to_plan()

        card, _ = self.card("Approve and run this slice", **{"Where 1": "Here, on topic"})
        self.assertEqual([q["header"] for q in card["questions"]], ["Plan", "Where 1"])
        self.assertEqual([o["label"] for o in card["questions"][1]["options"]],
                         ["New worktree", "Here, on topic"])
        st = self.st()
        self.assertEqual((st["mode"], st["in_place_branch"]), ("in_place", "topic"))
        self.prepare()
        self.assertEqual(self.st()["stage"], "build")
        self.assertEqual(self.st()["bases"]["app"]["mode"], "in_place")

    def test_the_intake_where_answer_is_the_plan_cards_default(self):
        git(self.ws.env_git, self.app.checkout, "checkout", "-q", "-b", "topic")
        (self.app.checkout / "scratch.txt").unlink(missing_ok=True)
        self.to_plan(Where="Here, on topic")
        self.assertIn("Where", [q["header"] for q in self.intake_card["questions"]])
        self.assertEqual(self.st()["where_default"], "here")
        card, _ = self.card("Approve and run this slice", **{"Where 1": "Here, on topic"})
        self.assertEqual([o["label"] for o in card["questions"][1]["options"]],
                         ["Here, on topic", "New worktree"])                   # intake's first
        self.assertEqual(self.st()["mode"], "in_place")

    def test_default_is_a_worktree(self):
        git(self.ws.env_git, self.app.checkout, "checkout", "-q", "-b", "topic")
        self.to_plan()
        self.card("Approve and run this slice", **{"Where 1": "New worktree"})
        self.assertEqual(self.st().get("mode"), "worktree")
