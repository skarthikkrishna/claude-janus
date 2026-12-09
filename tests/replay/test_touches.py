"""P5-08: a 12-task, two-slice M feature under one one-shot grant, happy path, through
the real hooks, to a commit janus makes; operator touches counted (target: 12-15)."""
import json

from janus import checks, machine
from support.replay import APP_MAP, git, with_examples
from tests.replay.test_slices import TwoSlices

ITEM = {"topic": "bye-word", "severity": "P1", "kind": "fork", "anchor": "R2",
        "outcomes": ["says bye", "says goodbye"], "question": "Which word?", "why": "users see it",
        "options": [{"label": "bye"}, {"label": "goodbye"}], "recommend": 0, "reversible": True}


class TwelveTasks(TwoSlices):
    def role(self, role, files, status="done"):
        a = self.agent(role)
        a.take()
        for name, text in files.items():
            a.put(name, text)
        a.put("status.json", json.dumps({"status": status, "note": "ok"}))
        out = self.r.feed(self.b.subagent_stop(*a.ids))
        self.assertEqual(out.exit, 0, out.stderr)

    def test_one_shot_m_feature_touches(self):
        self.prompt("/janus add twelve greetings")                              # touch
        self.card("Register these")                                            # first use: not counted
        checks.stage(self.home, "app", [checks.make("app", "test", ["node", "-e", "process.exit(0)"])])
        checks.approve(self.home, "app", checks.proposal_hash(self.home, "app"))
        base_touches = self.touches
        self.card("Feature", Preset="Standard", Delegation="Ask me")           # touch
        self.role("planner", {"spec.md": with_examples("# Greetings\n\nMany.\n\nR1: hello.\nR2: bye.\n")})
        self.role("reviewer", {"items.json": json.dumps([ITEM])})
        self.card("bye")                                                       # touch: challenge
        self.role("planner", {"spec.md": with_examples("# Greetings\n\nMany.\n\nR1: hello.\nR2: bye (not goodbye).\n")})
        self.card("Approve")                                                   # touch: spec
        blob = git(self.ws.env_git, self.app.checkout, "rev-parse", "origin/main:src/app.py").strip()
        self.role("cartographer", {"style.md": f"- returns strings [src/app.py@{blob[:12]}]\n", "owners.json": APP_MAP})
        tasks = [{"id": f"t{i:02d}", "slice": 1 if i <= 6 else 2, "title": f"greeting {i}",
                  "requirement_ids": ["R1" if i <= 6 else "R2"], "owner": "App", "new": [f"src/g{i:02d}.py"], "checks": ["test"]}
                 for i in range(1, 13)]
        self.role("planner", {"design.md": "Twelve files.\n", "delta.json": "[]",
                              "slices.json": json.dumps([{"n": 1, "repo": "app", "title": "a"},
                                                         {"n": 2, "repo": "app", "title": "b"}]),
                              "tasks.jsonl": "".join(json.dumps(t) + "\n" for t in tasks)})
        self.role("reviewer", {"items.json": "[]"})                            # design challenge: nothing
        self.card("Approve and run to ship prep")                              # touch: plan
        self.prepare()
        wt = self.home.worktree(self.st()["slug"], "app")
        for n in range(1, 13):
            tok = self.st()["authorised"]
            self.assertEqual(tok, f"f1.s{(1 if n <= 6 else 2)}.t{n:02d}.b1")
            b = self.agent("builder")
            b.take()
            b.edit(wt / "src" / (f"g{n:02d}.py"), f"def g():\n    return 'hi {n}'\n")
            b.done()
            self.role("judge", {}, status="approve")
            if n in (6, 12):
                self.close()                                                    # 23.6: in code
            if n == 12:
                self.role("reviewer", {"findings.json": "[]"})                  # nothing unrequested
        st = self.st()
        self.assertEqual((st["stage"], machine.current_gate(st)), ("ship_prep", "ship"))
        self.assertNotIn("Slice", self.cards_seen)                             # one-shot: no slice cards
        self.card("Commit for me")                                             # touch: ship
        pre, _ = self.main.bash("janus commit {} app".format(st["slug"]))
        self.assertFalse(pre.denied, pre.stderr)
        self.assertEqual(self.st()["stage"], "done")
        touches = self.touches - base_touches + 1                              # + the first prompt
        self.assertLessEqual(touches, 15)
        print(f"\n[12-task M feature, one-shot: {touches} operator touches]")
        self.assertEqual(self.ws.violations(self.before), [])
