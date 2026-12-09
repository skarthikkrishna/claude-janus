"""Spec 23.3, gate 2, through the real hooks: the design's delta and its tasks' owners
are checked at ingest, the plan card shows who owns what, the builder's order carries
the surfaces it must use, the design's challenge is about ownership, and `Replan`
sends a task back to the planner."""
import json
import os
import stat
import sys

from janus import checks
from support.replay import git, with_examples
from tests.replay.test_slices import Agent
from tests.replay.test_small_path import FILES, Base

SPEC = with_examples("# Retry budget\n\nStop retrying.\n\nR1: a fourth retry is refused.\n"
                     "R2: greet asks the budget.\n")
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
    spec = SPEC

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
        self.role("planner", {"spec.md": self.spec})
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


# --- gate 3a (23.4) -----------------------------------------------------------------

CLOCK = [{"concept": "Clock", "repo": "app", "change": "new", "paths": ["src/clock.py", "src/clock.rb"],
          "surface": ["now"], "does": "tells the time", "reason": "nothing tells the time today"},
         {"concept": "App", "repo": "app", "change": "mapped", "paths": ["src/"], "does": "the app"}]
CLOCK_TASKS = [{"id": "t01", "slice": 1, "title": "a clock", "requirement_ids": ["R1"], "owner": "Clock",
                "new": ["src/clock.py"], "checks": ["test"]},
               {"id": "t02", "slice": 1, "title": "greet tells the time", "requirement_ids": ["R2"],
                "owner": "App", "uses": ["Clock"], "checks": ["test"], "depends_on": ["t01"]}]
FAKE_CTAGS = """#!{python}
import json, os, re
for d, _, fs in os.walk("."):
    for f in sorted(fs):
        for n, line in enumerate(open(os.path.join(d, f)), 1):
            m = re.match(r"def (\\w+)", line)
            if m:
                print(json.dumps({{"_type": "tag", "name": m.group(1), "path": os.path.join(d, f),
                                  "line": n, "kind": "method", "pattern": "/^" + line.strip() + "$/"}}))
"""


class Gate3a(Flow):
    """A task may edit under its owner's prefix; what it defines must sit in a file its
    owner has by the longest prefix. `src/clock.*` is Clock's, inside App's `src/`."""

    def to_t02(self):
        self.to_design()
        self.design(tasks=CLOCK_TASKS, delta=CLOCK)
        self.card("Approve and run this slice")
        self.prepare()
        self.wt = self.home.worktree(self.st()["slug"], "app")
        b = self.agent("builder")
        b.take()
        b.edit(self.wt / "src" / "clock.py", "def now():\n    return 0\n")
        b.done()
        b = self.agent("builder")
        order = b.take()
        self.assertIn("YOU MAY EDIT: src/", order)
        self.assertIn("Clock.now: def now()  [src/clock.py:1]", order)
        return b

    def stop(self, b, active=False):
        b.put("status.json", json.dumps({"status": "done", "note": "ok"}))
        return self.r.feed(self.b.subagent_stop(*b.ids, stop_hook_active=active))

    def test_a_definition_in_another_owners_file_blocks_once_then_parks(self):
        b = self.to_t02()
        b.edit(self.wt / "src" / "app.py", "from src.clock import now\n\ndef greet():\n    return now()\n")
        b.edit(self.wt / "src" / "clock.py", "def now():\n    return 0\n\n\ndef tick():\n    return 1\n")
        out = self.stop(b)
        self.assertEqual(out.exit, 2)
        self.assertIn("new definitions outside this task's owner App: tick in src/clock.py "
                      "(owned by Clock). Move them into this task's owner", out.stderr)
        # moved into its own owner's file: the edit to clock.py that defines nothing is fine
        b.edit(self.wt / "src" / "clock.py", "def now():\n    return 1\n")
        b.edit(self.wt / "src" / "util.py", "def tick():\n    return 1\n")   # App's, by prefix
        self.assertEqual(self.stop(b, active=True).exit, 0)
        self.close()
        self.assertEqual(self.st()["tasks_done"], ["t01", "t02"])

    def test_left_in_place_it_parks_and_the_operator_may_accept_the_path(self):
        b = self.to_t02()
        b.edit(self.wt / "src" / "clock.py", "def now():\n    return 0\n\n\ndef tick():\n    return 1\n")
        self.assertEqual(self.stop(b).exit, 2)
        self.stop(b, active=True)
        st = self.st()
        self.assertEqual(st["park"]["reason"], "outside_ownership")
        self.assertIn("tick in src/clock.py (owned by Clock)", st["cards"]["park"]["detail"]["text"])
        self.card("Accept the paths into this task")
        pre, _ = self.main.bash("janus recover " + st["slug"])
        self.assertFalse(pre.denied, pre.stderr)
        st = self.st()
        self.assertIsNone(st["park"])
        self.assertEqual(st["tasks_done"], ["t01", "t02"])

    def test_a_language_nothing_reads_is_said_and_ctags_reads_it_when_installed(self):
        b = self.to_t02()
        b.edit(self.wt / "src" / "clock.rb", "def tock\n  1\nend\n")
        self.assertEqual(self.stop(b).exit, 0)                          # not read, so not judged
        self.close()
        card, _ = self.card("Park")
        self.assertIn("ownership not checked (no reader for the language): src/clock.rb",
                      card["questions"][0]["question"])

    def test_with_ctags_on_the_path_its_definitions_are_used(self):
        bin_dir = self.ws.base / "bin"
        bin_dir.mkdir()
        (bin_dir / "ctags").write_text(FAKE_CTAGS.format(python=sys.executable))
        (bin_dir / "ctags").chmod(stat.S_IRWXU)
        self.r.env["PATH"] = f"{bin_dir}{os.pathsep}{self.r.env.get('PATH') or os.environ['PATH']}"
        b = self.to_t02()
        b.edit(self.wt / "src" / "clock.rb", "def tock\n  1\nend\n")
        out = self.stop(b)
        self.assertEqual(out.exit, 2)
        self.assertIn("tock in src/clock.rb (owned by Clock)", out.stderr)


LINT = [sys.executable, "-c",
        "import glob,sys\n"
        "bad = [f'{p}:{n}: T100 todo left in' for p in sorted(glob.glob('src/*.py'))\n"
        "       for n, l in enumerate(open(p), 1) if 'TODO' in l]\n"
        "print('\\n'.join(bad + [f'Found {len(bad)} problems.']))\nsys.exit(1 if bad else 0)"]


class Ratchet(Base):
    """23.4 (G2): a linter that already fails on the repo judges only what a change adds."""
    files = dict(FILES, **{"src/old.py": "# TODO an old debt\nx = 1\n"})

    def to_build(self):
        self.prompt("/janus make greet say hello")
        self.card("Register these")
        checks.stage(self.home, "app", [checks.make("app", "test", [sys.executable, "-c", "pass"]),
                                        checks.make("app", "lint", LINT, ratchet=True)])
        self.card("Small fix", Preset="Standard", Delegation="Ask me")
        card, _ = self.card("Approve")                                   # the setup card
        self.assertIn("(ratchet: passes when a change adds no new finding)",
                      card["questions"][0]["question"])
        self.prepare()
        st = self.st()
        self.assertEqual(st["stage"], "build", st.get("park"))           # the red linter did not block
        base = json.loads(self.home.ratchet_baseline(st["slug"], "app", "lint").read_text())
        self.assertEqual(base["origin"], {"src/old.py:#: T100 todo left in": 1, "Found # problems.": 1})

    def test_a_clean_change_passes_and_the_card_says_the_ratchet_passed(self):
        self.to_build()
        self.build("def greet():\n    return 'hello'\n")
        st = self.st()
        self.assertEqual(st["stage"], "diff_review")
        card, _ = self.card("Park")
        self.assertIn("lint passed", card["questions"][0]["question"])

    def test_a_new_finding_blocks_once_with_only_what_is_new_then_parks(self):
        self.to_build()
        tok = self.st()["authorised"]
        self.r.feed(self.b.pre_tool("Agent", {"subagent_type": "janus:builder", "prompt": tok,
                                              "description": "build"}))
        from tests.replay.test_small_path import AGENT
        from janus import orders
        from support.replay import FakeActor
        self.r.feed(self.b.subagent_start(*AGENT))
        agent = FakeActor(self.r, self.b, agent=AGENT)
        agent.bash("janus order " + tok)
        wt = self.home.worktree(self.st()["slug"], "app")
        agent.write(wt / "src" / "app.py", "def greet():\n    return 'hello'  # TODO tidy\n")
        agent.write(orders.draft_dir(self.home, tok) / "status.json", json.dumps({"status": "done"}))
        out = self.r.feed(self.b.subagent_stop(*AGENT))
        self.assertEqual(out.exit, 2)
        self.assertIn("check lint: 1 finding(s) this change adds (what was there before does not "
                      "count):\nsrc/app.py:#: T100 todo left in", out.stderr)
        self.assertNotIn("old.py", out.stderr)
        self.r.feed(self.b.subagent_stop(*AGENT, stop_hook_active=True))
        self.assertEqual(self.st()["park"]["reason"], "check_failed")


# --- gate 1 and gate 3b (23.5, 23.6) --------------------------------------------------

MARK_SPEC = ("# Marker\n\nThe app says which build it is.\n\nR1: the app carries its mark.\n"
             "  Observe: reading src/marker.py finds `MARK = 2`.\n"
             "R2: the greeting reads plainly.\n  By eye: the greeting text.\n\n## Out of scope\n- none\n")
SEES_MARK = [sys.executable, "-c", "import sys; sys.exit(0 if 'MARK = 2' in open('src/marker.py').read() else 1)"]
MARK_DELTA = [{"concept": "Marker", "repo": "app", "change": "new", "paths": ["src/marker.py"],
               "surface": ["MARK"], "does": "says which build this is", "reason": "nothing does"}]
MARK_TASKS = [{"id": "t01", "slice": 1, "title": "the mark", "requirement_ids": ["R1"], "owner": "Marker",
               "new": ["src/marker.py"], "checks": ["test"]},
              {"id": "t02", "slice": 1, "title": "a plain greeting", "requirement_ids": ["R2"],
               "owner": "Greeting", "checks": ["test"]}]


def accept(argv):
    return [{"requirement": "R1", "example": 1, "repo": "app", "argv": argv, "expect": {"exit": 0}}]


class Gate1And3b(Flow):
    spec = MARK_SPEC

    def design(self, acceptance, tasks=MARK_TASKS, expect=0):
        files = {"design.md": "A marker module.\n", "delta.json": json.dumps(MARK_DELTA),
                 "slices.json": json.dumps([{"n": 1, "repo": "app", "title": "mark"}]),
                 "tasks.jsonl": "".join(json.dumps(t) + "\n" for t in tasks)}
        if acceptance is not None:
            files["acceptance.json"] = json.dumps(acceptance)
        return self.role("planner", files, expect)

    def build(self, path, text):
        b = self.agent("builder")
        b.take()
        b.edit(self.home.worktree(self.st()["slug"], "app") / "src" / path, text)
        b.done()

    def test_every_observe_example_is_translated_and_must_fail_on_the_base(self):
        self.to_design()
        _, out, a = self.design(None, expect=2)
        self.assertIn("acceptance.json is missing: one entry for each `Observe:` and `Keep:` example of the spec "
                      "(R1 example 1)", out.stderr)
        a.put("acceptance.json", json.dumps(accept([sys.executable, "-c", "pass"])))  # passes today
        out = self.r.feed(self.b.subagent_stop(*a.ids, stop_hook_active=True))
        self.assertEqual(out.exit, 0, out.stderr)
        card, _ = self.card("Approve and run this slice")
        self.assertIn("Done when:\n  R1.1 `{} -c pass` exits 0\n  by eye, on the last card: R2".format(
            sys.executable), card["questions"][0]["question"])
        self.prepare()                                                  # the guard, on the pristine tree
        st = self.st()
        tok = st["authorised"]
        self.assertEqual((st["stage"], st["orders"][tok]["kind"], st["grant"]), ("design", "design_delta", None))
        self.assertIn("wrong on the tree before anything is built: R1.1", st["orders"][tok]["note"])
        self.design(accept(SEES_MARK))                                  # rewritten: fails until built
        self.card("Approve and run this slice")
        self.assertEqual(self.st()["stage"], "prepare")                 # guarded again before any build
        self.prepare()
        st = self.st()
        self.assertEqual((st["stage"], st["authorised"]), ("build", "f1.s1.t01.b1"))
        base = [e["data"] for e in self.L().events() if e["ev"] == "acceptance_checked"]
        self.assertEqual([(d["phase"], d["results"][0]["met"]) for d in base], [("base", True), ("base", False)])

    def to_built(self, mark):
        self.to_design()
        self.design(accept(SEES_MARK))
        self.card("Approve and run this slice")
        self.prepare()
        self.build("marker.py", f"MARK = {mark}\n")
        self.build("app.py", "def greet():\n    return 'hello'\n")
        self.assertEqual(self.st()["stage"], "build")

    def test_a_red_acceptance_check_goes_back_to_the_planner_and_green_closes_the_table(self):
        self.to_built(1)
        pre = self.close()
        st = self.st()
        tok = st["authorised"]
        self.assertEqual((st["stage"], st["orders"][tok]["kind"]), ("design", "design_delta"))
        self.assertIn("is red (exit 1)", st["orders"][tok]["note"])
        fdir = self.home.feature(st["slug"]).dir
        self.assertEqual(json.loads((fdir / "trace.json").read_text())["requirements"]["R1"]["status"], "failed")
        fix = {"id": "t03", "slice": 1, "title": "the right mark", "requirement_ids": ["R1"],
               "owner": "Marker", "owns": ["src/marker.py"], "checks": ["test"], "depends_on": ["t01"]}
        order, _, _ = self.design(accept(SEES_MARK), tasks=MARK_TASKS + [fix])
        self.assertIn("Why: the built feature does not yet meet its spec", order)
        self.card("Approve and run this slice")
        self.assertEqual(self.st()["authorised"], "f1.s1.t03.b1")       # the base is taken: straight to build
        self.build("marker.py", "MARK = 2\n")
        self.close()
        st = self.st()
        self.assertEqual(st["stage"], "slice_ready")
        table = json.loads((fdir / "trace.json").read_text())["requirements"]
        self.assertEqual(table["R1"], {"status": "met", "how": "acceptance check R1.1"})
        self.assertEqual(table["R2"]["status"], "by eye")
        card, _ = self.card("Approve and commit")
        self.assertIn("Requirements: 1 met, 1 by eye, 0 failed, 0 untested.\nCheck by eye, R2: the greeting text.",
                      card["questions"][0]["question"])
        pre, _ = self.main.bash("janus commit {} app".format(st["slug"]))
        self.assertFalse(pre.denied, pre.stderr)
        self.assertEqual(self.st()["stage"], "done")
        # 23.1: the delta landed in the repo's map, its surface cited from the committed tree
        from janus import knowledge
        rows = {r["concept"]: r for r in knowledge.read_map(self.home, "app")}
        self.assertEqual(sorted(rows), ["Greeting", "Marker"])
        self.assertEqual([(s["name"], s["path"], len(s["blob"])) for s in rows["Marker"]["surface"]],
                         [("MARK", "src/marker.py", 40)])

    def test_a_close_that_does_not_fit_in_one_call_resumes_where_it_stopped(self):
        from janus import closing
        self.to_built(2)
        st = self.st()
        wt = self.home.worktree(st["slug"], "app")
        with self.assertRaises(checks.OutOfTime):                      # the hook has no time left
            closing._run(dict(os.environ), self.home, self.L(), st, "app", wt,
                         st["evaluated"]["tree"], "close", remaining=lambda: 0)
        self.assertEqual(self.st()["stage"], "build")                   # nothing decided yet
        self.assertFalse([e for e in self.L().events() if e["ev"] == "acceptance_checked"
                          and e["data"]["phase"] == "close"])
        self.close()
        self.assertEqual(self.st()["stage"], "slice_ready")
        closes = [e["data"] for e in self.L().events() if e["ev"] == "acceptance_checked"
                  and e["data"]["phase"] == "close"]
        self.assertEqual([r["met"] for d in closes for r in d["results"]], [True])
        again = closing._run(dict(os.environ), self.home, self.L(), st, "app", wt,  # a resumed close
                             st["evaluated"]["tree"], "close", remaining=lambda: 0)     # runs nothing twice
        self.assertEqual([r["met"] for _, r in again], [True])

    def test_a_keep_check_must_pass_on_the_base_and_a_regression_goes_back_to_the_planner(self):
        """`Keep:` is behaviour that exists and must still hold: its check passes on the
        base (the guard), and red at close is a regression."""
        self.spec = MARK_SPEC.replace("## Out of scope", "R3: the greeting module still says hi.\n"
                                      "  Keep: src/app.py still returns 'hi'.\n\n## Out of scope")
        says_hi = [sys.executable, "-c", "import sys; sys.exit(0 if \"'hi'\" in open('src/app.py').read() else 1)"]
        keep = {"requirement": "R3", "example": 1, "repo": "app", "argv": says_hi, "expect": {"exit": 0}}
        tasks = [MARK_TASKS[0], dict(MARK_TASKS[1], requirement_ids=["R2", "R3"])]
        self.to_design()
        _, out, a = self.design(accept(SEES_MARK) + [keep], tasks=tasks, expect=2)
        self.assertIn('R3 example 1: a `Keep:` example\'s check says "keep": true', out.stderr)
        a.put("acceptance.json", json.dumps(accept(SEES_MARK) + [dict(keep, keep=True)]))
        self.assertEqual(self.r.feed(self.b.subagent_stop(*a.ids, stop_hook_active=True)).exit, 0)
        card, _ = self.card("Approve and run this slice")
        self.assertIn("(already true; must still pass)", card["questions"][0]["question"])
        self.prepare()                                                  # R1.1 fails, R3.1 passes: as they should
        self.assertEqual(self.st()["stage"], "build")
        self.build("marker.py", "MARK = 2\n")
        self.build("app.py", "def greet():\n    return 'hello'\n")   # breaks what R3 keeps
        self.close()
        st = self.st()
        self.assertEqual(st["stage"], "design")
        self.assertIn("is red (exit 1): a regression", st["orders"][st["authorised"]]["note"])

    def test_a_keep_check_that_fails_on_the_base_keeps_nothing_and_goes_back(self):
        self.spec = MARK_SPEC.replace("## Out of scope", "R3: the greeting module still says hey.\n"
                                      "  Keep: src/app.py still says hey.\n\n## Out of scope")
        says_hey = [sys.executable, "-c", "import sys; sys.exit(0 if 'hey' in open('src/app.py').read() else 1)"]
        keep = {"requirement": "R3", "example": 1, "repo": "app", "argv": says_hey, "expect": {"exit": 0}, "keep": True}
        self.to_design()
        self.design(accept(SEES_MARK) + [keep], tasks=[MARK_TASKS[0], dict(MARK_TASKS[1], requirement_ids=["R2", "R3"])])
        self.card("Approve and run this slice")
        self.prepare()
        st = self.st()
        self.assertEqual(st["stage"], "design")
        self.assertIn("R3.1", st["orders"][st["authorised"]]["note"])
        self.assertIn("(already true; must still pass) fails", st["orders"][st["authorised"]]["note"])

    def test_an_acceptance_file_changed_after_approval_does_not_run(self):
        self.to_built(2)
        fdir = self.home.feature(self.st()["slug"]).dir
        (fdir / "acceptance.json").write_text(json.dumps(accept([sys.executable, "-c", "pass"])))
        self.close()
        st = self.st()
        self.assertEqual(st["stage"], "design")                         # untested is a finding
        self.assertIn("R1 is untested: its acceptance check did not run (acceptance.json changed since "
                      "it was approved)", st["orders"][st["authorised"]]["note"])
