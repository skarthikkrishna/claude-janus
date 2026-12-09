"""P6-04: obligations. Predicted at design ingest for a provider with a consumer; the
plan card acknowledges them with the migration note; an acknowledged change does not
stop the grant; a change beyond it parks; close discharges by consumer search,
listing hits; unknown fan-out is never discharged by search."""
import json

from janus import checks, compat
from support.replay import APP_MAP, git, with_examples
from tests.replay.test_multirepo import TwoRepos

LIB = {"README.md": "# lib\n", "pyproject.toml": '[project]\nname = "acme-lib"\n',
       "src/lib.py": "def greet(name):\n    return 'hi ' + name\n", ".gitignore": "x\n",
       "package.json": json.dumps({"name": "lib", "private": True})}
APP = {"README.md": "# app\n", "requirements.txt": "acme-lib\n",
       "src/app.py": "from lib import greet\nprint(greet('x'))\n", ".gitignore": "x\n",
       "package.json": json.dumps({"name": "app", "private": True})}


class Obligations(TwoRepos):
    def setUp(self):
        super().setUp()
        for name, files in (("lib", LIB), ("app", APP)):
            co = self.ws.repos[name].checkout
            for p, t in files.items():
                (co / p).parent.mkdir(parents=True, exist_ok=True)
                (co / p).write_text(t)
            git(self.ws.env_git, co, "add", "-A")
            git(self.ws.env_git, co, "commit", "-qm", "fixture")
            git(self.ws.env_git, co, "push", "-q", "origin", "main")
            git(self.ws.env_git, co, "fetch", "-q", "origin")
        self.before = self.ws.inventory()

    def to_build(self, preset="Prototype", grant="Approve and run this slice", note=None,
                 lib_checks=()):
        self.prompt("/janus change lib's greeting")
        self.card("Register these")
        for r in ("app", "lib"):
            extra = [checks.make(r, cid, ["node", "-e", f"process.exit({code})"])
                     for cid, code in lib_checks] if r == "lib" else []
            checks.stage(self.home, r, [checks.make(r, "test", ["node", "-e", "process.exit(0)"])]
                         + extra)
            checks.approve(self.home, r, checks.proposal_hash(self.home, r))
        self.set_line("set repo: lib")
        self.card("Feature", Preset=preset, Delegation="Ask me")
        self.role("planner", {"spec.md": with_examples("# Greeting\n\nLouder.\n\nR1: greet shouts.\n")})
        if preset == "Standard":
            self.role("reviewer", {"items.json": "[]"})
        self.card("Approve")
        blob = git(self.ws.env_git, self.ws.repos["lib"].checkout, "rev-parse", "origin/main:src/lib.py").strip()
        self.role("cartographer", {"style.md": f"- plain functions [src/lib.py@{blob[:12]}]\n", "owners.json": APP_MAP})
        tasks = [{"id": "t01", "slice": 1, "title": "shout", "requirement_ids": ["R1"],
                  "owner": "App", "owns": ["src/lib.py"], "checks": ["test"]}]
        self.role("planner", {"design.md": "One task.\n", "delta.json": "[]",
                              "slices.json": json.dumps([{"n": 1, "repo": "lib", "title": "lib"}]),
                              "tasks.jsonl": "".join(json.dumps(t) + "\n" for t in tasks)})
        if preset == "Standard":
            self.role("reviewer", {"items.json": "[]"})
        st = self.st()
        self.assertEqual([(o["task"], o["files"], o["consumers"]) for o in st["obligations"]],
                         [("t01", ["src/lib.py"], ["app"])])
        if note:
            self.set_line(f"set note: {note}")
        card, _ = self.card(grant)
        self.assertIn("Compatibility: t01 changes exported surface in lib", card["questions"][0]["question"])
        self.prepare()
        return self.home.worktree(self.st()["slug"], "lib")

    def build(self, wt, text):
        b = self.agent("builder")
        b.take()
        b.edit(wt / "src" / "lib.py", text)
        b.done()

    def test_acknowledged_change_passes_and_close_lists_consumer_hits(self):
        wt = self.to_build(preset="Standard", note="app must pass loud=True")
        self.assertTrue(all(o["acknowledged"] for o in self.st()["obligations"]))
        self.assertEqual(self.st()["migration_note"], "app must pass loud=True")
        self.build(wt, "def greet(name, loud):\n    return 'HI ' + name\n")
        st = self.st()
        self.assertIsNone(st["park"])                                       # the grant goes on
        checked = [e["data"] for e in self.L().events() if e["ev"] == "obligation_checked"]
        self.assertEqual(checked[-1]["inside"], {"src/lib.py": ["greet"]})
        j = self.agent("judge")
        j.take()
        j.put("status.json", json.dumps({"status": "approve", "note": "ok"}))
        self.r.feed(self.b.subagent_stop(*j.ids))
        self.close()                                                        # 23.6: discharge is here
        self.role("reviewer", {"findings.json": "[]"})                       # nothing unrequested
        st = self.st()
        self.assertEqual(st["discharges"]["lib/1"], {"app": ["src/app.py:1:from lib import greet",
                                                             "src/app.py:2:print(greet('x'))"]})
        card, _ = self.card("Park")
        self.assertIn("consumers still use changed names", card["questions"][0]["question"])

    def close_slice(self, wt):
        self.build(wt, "def greet(name, loud):\n    return 'HI ' + name\n")
        j = self.agent("judge")
        j.take()
        j.put("status.json", json.dumps({"status": "approve", "note": "ok"}))
        self.r.feed(self.b.subagent_stop(*j.ids))
        self.close()                                                        # 23.6: discharge is here
        self.role("reviewer", {"findings.json": "[]"})                       # nothing unrequested
        return self.st()

    def test_an_approved_compatibility_check_discharges_before_search(self):
        wt = self.to_build(preset="Standard", note="n", lib_checks=(("compat", 0),))
        st = self.close_slice(wt)
        self.assertEqual(st["discharges"]["lib/1"], {})                      # app's hits ignored
        self.assertEqual(st["discharged_by"]["lib/1"], "check: compat")
        card, _ = self.card("Park")
        self.assertIn("Compatibility: discharged (check: compat)", card["questions"][0]["question"])

    def test_a_red_compatibility_check_is_listed(self):
        wt = self.to_build(preset="Standard", note="n", lib_checks=(("compat", 1),))
        st = self.close_slice(wt)
        self.assertEqual(st["discharges"]["lib/1"], {"(compatibility check)": ["compat failed"]})

    def test_the_operators_consumer_build_discharges_what_search_found(self):
        wt = self.to_build(preset="Standard", note="n", lib_checks=(("consumer-app", 0),))
        st = self.close_slice(wt)
        self.assertEqual(st["discharges"]["lib/1"], {})
        self.assertEqual(st["discharged_by"]["lib/1"], "consumer build: consumer-app")
        self.assertEqual(checks.discharge_checks(self.home, "lib"), ([], ["consumer-app"]))
        self.assertEqual([c["id"] for c in checks.runnable(self.home, "lib")], ["test"])

    def test_a_red_consumer_build_keeps_the_search_hits(self):
        wt = self.to_build(preset="Standard", note="n", lib_checks=(("consumer-app", 1),))
        st = self.close_slice(wt)
        self.assertEqual(sorted(st["discharges"]["lib/1"]), ["(consumer build)", "app"])

    def test_checkers_are_recognised_by_their_argv(self):
        mk = lambda argv: {"id": "x", "argv": argv}
        self.assertTrue(checks.is_checker(mk(["/usr/bin/buf", "breaking", "--against", "x"])))
        self.assertFalse(checks.is_checker(mk(["npm", "test"])))

    def test_a_change_beyond_the_acknowledged_parks(self):
        self.beyond()

    def beyond(self):
        wt = self.to_build()
        # what a later design delta would bring: obligations not yet acknowledged
        from janus import ledger
        self.L().transact(lambda s: [ledger.event("plan_recorded", {
            "plan": s["plan"], "obligations": [dict(o, acknowledged=False) for o in s["obligations"]]})])
        self.build(wt, "def welcome(name):\n    return name\n")
        self.assertEqual(self.st()["park"]["reason"], "obligation_armed")

    def test_the_wider_change_can_be_acknowledged_with_a_note(self):
        self.beyond()
        self.set_line("set note: app must call welcome")
        card, _ = self.card("Acknowledge with a migration note")
        self.assertEqual([o["label"] for o in card["questions"][0]["options"]],
                         ["Acknowledge with a migration note", "Rework", "Abandon"])
        pre, _ = self.main.bash("janus recover " + self.lease()["feature"])
        self.assertFalse(pre.denied, pre.stderr)
        self.close()
        st = self.st()
        self.assertIsNone(st["park"])
        self.assertEqual(st["stage"], "slice_ready")                        # prototype: no judge
        self.assertEqual(st["migration_note"], "app must call welcome")
        self.assertEqual([o["files"] for o in st["obligations"] if o.get("wider")], [["src/lib.py"]])
        checked = [e["data"] for e in self.L().events() if e["ev"] == "obligation_checked"]
        self.assertEqual((checked[-1]["beyond"], sorted(checked[-1]["inside"])), ({}, ["src/lib.py"]))

    def test_rework_sends_the_builder_back_inside_the_acknowledged_surface(self):
        self.beyond()
        self.card("Rework")
        st = self.st()
        self.assertIsNone(st["park"])
        self.assertEqual(st["stage"], "build")
        self.assertTrue(st["authorised"].endswith(".b2"), st["authorised"])
        self.assertIn("keep those names and signatures", st["change_note"])

    def test_unknown_fanout_is_never_discharged_by_search(self):
        self.to_build()
        st = self.st()
        from janus import store
        ws = store.read_json(self.home.workspace_json, "workspace")
        ws["repos"] = [dict(r, external_consumers=True) if r["id"] == "lib" else r for r in ws["repos"]]
        store.write_json(self.home.workspace_json, "workspace", ws)
        self.assertIsNone(compat.discharge(self.home, st, "lib", ["greet"]))
