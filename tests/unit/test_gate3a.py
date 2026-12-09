"""Spec 23.4, the pure parts: ownership conformance, definitions from ctags' output,
ratchet findings and baselines, and the judge's `uses` evidence."""
import os
import shutil
import tempfile
import unittest

from janus import checks, definitions, judge, owners, paths

ROWS = [{"concept": "App", "paths": ["src/"]}, {"concept": "Clock", "paths": ["src/clock.py"]}]


class Conformance(unittest.TestCase):
    def test_a_definition_added_in_another_owners_file_is_named(self):
        tree = owners.Tree(ROWS)
        added = {"src/app.py": ["greet"], "src/clock.py": ["tick", "Timer"], "tests/test_x.py": ["test_a"],
                 "docs/x.py": ["helper"], "src/empty.py": []}
        found = owners.conformance(tree, "App", added, is_test=lambda p: p.startswith("tests/"))
        self.assertEqual(found, [{"file": "docs/x.py", "names": ["helper"], "owner": None},
                                 {"file": "src/clock.py", "names": ["tick", "Timer"], "owner": "Clock"}])
        self.assertEqual(owners.conformance_text(found, "App"),
                         "new definitions outside this task's owner App: helper in docs/x.py (no owner); "
                         "tick, Timer in src/clock.py (owned by Clock)")

    def test_the_small_paths_owner_always_conforms(self):
        self.assertEqual(owners.conformance(owners.Tree(ROWS), ".", {"anywhere.py": ["f"]}), [])


CTAGS = "\n".join([
    '{"_type": "tag", "name": "Budget", "path": "./after/src/budget.rb", "pattern": "/^class Budget$/", '
    '"line": 1, "kind": "class", "end": 9}',
    '{"_type": "tag", "name": "allow", "path": "./after/src/budget.rb", "pattern": "/^  def allow(n)$/", '
    '"line": 2, "kind": "method", "scope": "Budget", "scopeKind": "class", "end": 4}',
    '{"_type": "tag", "name": "inner", "path": "./after/src/budget.rb", "line": 3, "kind": "method", '
    '"scope": "Budget.allow", "scopeKind": "method"}',
    '{"_type": "tag", "name": "tick", "path": "./after/src/budget.rb", "pattern": "/^def tick$/", '
    '"line": 11, "kind": "method"}',
    '{"_type": "tag", "name": "LIMIT", "path": "./after/src/budget.rb", "line": 12, "kind": "constant"}',
    '{"_type": "ptag", "name": "JSON_OUTPUT_VERSION"}', "not json"])


class Ctags(unittest.TestCase):
    def test_tags_become_definitions(self):
        got = definitions.from_ctags(CTAGS)["after/src/budget.rb"]
        self.assertEqual([(d["name"], d["kind"]) for d in got],
                         [("Budget", "class"), ("Budget.allow", "method"), ("tick", "function")])
        self.assertEqual((got[0]["signature"], got[0]["end"]), ("class Budget", 9))
        self.assertEqual(definitions.added(None, got), ["Budget", "tick"])
        dot = definitions.from_ctags('{"_type": "tag", "name": "run", "path": "./.github/ci.ts", '
                                     '"kind": "function", "line": 1}')
        self.assertEqual(list(dot), [".github/ci.ts"])  # only the "./" prefix goes

    def test_without_the_tool_there_is_no_answer(self):
        self.assertIsNone(checks.ctags({"a.rb": "def x\nend\n"}, {"PATH": "/nonexistent"}))
        self.assertIsNone(checks.ctags({}, dict(os.environ)))


class Findings(unittest.TestCase):
    def test_a_finding_that_only_moved_is_the_same_finding(self):
        a = checks.findings("src/a.py:12:5: E501 line too long (120 > 100)\nFound 2 errors.\n"
                            "\x1b[31msrc/a.py:40:1: F401 unused\x1b[0m\n\n")
        b = checks.findings("src/a.py:19:5: E501 line too long (131 > 100)\nsrc/a.py:47:1: F401 unused\n"
                            "Found 2 errors.\n")
        self.assertEqual(a, b)
        c = checks.findings("src/a.py:19:5: E501 line too long\nsrc/a.py:3:1: E502 other\n")
        self.assertEqual(sorted((c - a).elements()), ["src/a.py:#:#: E501 line too long",
                                                      "src/a.py:#:#: E502 other"])  # the code is kept

    def test_the_baseline_and_what_is_new_against_it(self):
        tmp = tempfile.mkdtemp(prefix="janus-ratchet-")
        self.addCleanup(shutil.rmtree, tmp, True)
        home = paths.state_home("default", {"JANUS_HOME": tmp})

        def log(text):
            p = os.path.join(tmp, "log")
            with open(p, "w") as f:
                f.write(text)
            return p
        self.assertIsNone(checks.ratchet_new(home, "feat", "app", "lint", log("x")))  # no baseline
        import json
        from janus import store
        old = dict(checks.findings("a.py:1: W1 old\nb.py:2: W1 old\nb.py:9: W2 gone later\n"))
        store.write_text(home.ratchet_baseline("feat", "app", "lint"),
                         json.dumps({"origin": old, "now": old}))
        self.assertEqual(checks.ratchet_new(home, "feat", "app", "lint",
                                            log("a.py:5: W1 old\nb.py:2: W1 old\na.py:7: W3 new\n")),
                         ["a.py:#: W3 new"])
        # a clean run lowers the baseline: the finding that went away may not come back
        self.assertEqual(checks.ratchet_new(home, "feat", "app", "lint",
                                            log("a.py:5: W1 old\nb.py:2: W1 old\n")), [])
        self.assertEqual(checks.ratchet_new(home, "feat", "app", "lint",
                                            log("a.py:5: W1 old\nb.py:2: W1 old\nb.py:9: W2 gone later\n")),
                         ["b.py:#: W2 gone later"])
        # against the pristine tree it is still what was there (the whole feature, 23.6)
        self.assertEqual(checks.ratchet_new(home, "feat", "app", "lint",
                                            log("b.py:9: W2 gone later\n"), against="origin"), [])

    def test_a_ratchet_with_no_baseline_is_shown_as_not_judged(self):
        from janus import ship
        tmp = tempfile.mkdtemp(prefix="janus-unjudged-")
        self.addCleanup(shutil.rmtree, tmp, True)
        home = paths.state_home("default", {"JANUS_HOME": tmp})
        st = {"evaluated": {"tree": "T"}, "checks_run": [
            {"id": "lint", "tree": "T", "exit": 1, "ok": True, "unjudged": True},
            {"id": "test", "tree": "T", "exit": 0, "ok": True}]}
        self.assertEqual(ship.digest_notes(home, st)["checks"],
                         "lint not judged (no baseline), test passed")

    def test_a_ratchet_is_part_of_what_is_approved_and_is_not_the_first_check(self):
        plain, r = checks.make("app", "lint", ["x"]), checks.make("app", "lint", ["x"], ratchet=True)
        self.assertNotEqual(checks.check_hash(plain), checks.check_hash(r))
        self.assertNotIn("ratchet", checks.canonical(plain))               # old hashes stand
        rec = {"checks": [checks.make("app", "setup", ["s"]), r, checks.make("app", "test", ["t"])]}
        self.assertEqual(checks.first_check(rec)["id"], "test")
        self.assertEqual(checks.excerpt({"id": "lint", "new_findings": ["a.py:#: W3 new"]}),
                         "check lint: 1 finding(s) this change adds (what was there before does not "
                         "count):\na.py:#: W3 new")

    def test_the_repos_own_tools_are_proposed_as_ratchets(self):
        tmp = tempfile.mkdtemp(prefix="janus-propose-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "package.json"), "w") as f:
            f.write('{"scripts": {"test": "jest", "lint": "eslint .", "dup": "jscpd src"}}')
        with open(os.path.join(tmp, "pyproject.toml"), "w") as f:
            f.write("[tool.ruff]\nline-length = 100\n[tool.vulture]\nmin_confidence = 80\n")
        got = {c["id"]: bool(c.get("ratchet")) for c in checks.propose("app", tmp)}
        self.assertEqual(got, {"test": False, "lint": True, "duplication": True, "ruff": True,
                               "unused": True})


class JudgeUses(unittest.TestCase):
    def test_a_copy_of_a_used_owner_is_cited_by_a_changed_line(self):
        changed = {"src/app.py": [(10, 20)]}
        kw = dict(changed=changed, approved=[], run_check=None, requirement_ids={"R1"})
        ev = [{"uses": "Clock", "file": "src/app.py", "line": 12},
              {"uses": "Policy", "file": "src/app.py", "line": 12},     # not an owner the task uses
              {"uses": "Clock", "file": "src/app.py", "line": 99}]      # not a changed line
        self.assertEqual(judge.checkable(ev, uses=["Clock"], **kw), ev[:1])
        self.assertEqual(judge.checkable(ev, **kw), [])

    def test_a_ratchets_exit_code_is_not_evidence(self):
        lint = checks.make("app", "lint", ["ruff", "check", "."], ratchet=True)
        got = judge.checkable([{"command": "ruff check ."}], changed={}, approved=[lint],
                              run_check=lambda c, a: 1)
        self.assertEqual(got, [])

    def test_the_order_asks_two_questions_when_the_task_has_owners(self):
        task = {"id": "t02", "requirement_ids": ["R2"], "requirement_texts": {"R2": "greet asks"}}
        do, _ = judge.pack({}, task, "", map_rows=["Greeting [src/app.py]: says hello",
                                                   "Clock [src/clock.py]: tells the time"])
        self.assertIn("Two questions. One: Judge task t02's diff", do)
        self.assertIn("The task changes Greeting [src/app.py]: says hello; it must use: "
                      "Clock [src/clock.py]: tells the time.", do)
        self.assertNotIn("Two questions", judge.pack({"text": "x"}, {"id": "t01"}, "")[0])




class StopDeferral(unittest.TestCase):
    def test_a_deferral_is_not_the_one_retry_block(self):
        from janus import stop
        tok = "f1.s1.t01.b1"
        deferred = [{"ev": "stop_deferred", "data": {"token": tok, "check": "lint"}}]
        after_block = {"stop_hook_active": True, "agent_transcript_path": None}
        self.assertEqual(stop._blocks_spent([], tok, after_block), 1)
        self.assertEqual(stop._blocks_spent(deferred, tok, after_block), 0)    # the stop after a deferral
        blocked = deferred + [{"ev": "stop_blocked", "data": {"token": tok, "step": "checks"}}]
        self.assertEqual(stop._blocks_spent(blocked, tok, after_block), 1)

if __name__ == "__main__":
    unittest.main()
