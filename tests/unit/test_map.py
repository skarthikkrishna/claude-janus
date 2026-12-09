"""The ownership map beyond its row rules (spec 23.1, 23.2): merging, staleness, the
rows near a set of files, the files near a feature in a real repository, and
definitions read by pattern."""
import os
import shutil
import subprocess
import tempfile
import unittest

from janus import definitions, graph, knowledge, owners, paths, planning, store

ROWS = [{"concept": c, "paths": [p]} for c, p in
        (("Http", "src/http/"), ("Retry", "src/retry/"), ("Clock", "src/clock.py"),
         ("Config", "src/config.py"), ("Far", "src/far/"))]
EDGES = [("src/http/client.py", "src/retry/budget.py", "exact"),
         ("src/retry/budget.py", "src/clock.py", "exact"),
         ("src/clock.py", "src/config.py", "exact"), ("src/config.py", "src/far/x.py", "exact")]


class MapRules(unittest.TestCase):
    def test_merge_replaces_a_concept_and_keeps_the_rest(self):
        new = [{"concept": "Retry", "paths": ["src/retry/", "src/backoff.py"]},
               {"concept": "New", "paths": ["src/new/"]}]
        got = owners.merge(ROWS, new)
        self.assertEqual([r["concept"] for r in got], ["Http", "Retry", "Clock", "Config", "Far", "New"])
        self.assertEqual(got[1]["paths"], ["src/retry/", "src/backoff.py"])

    def test_a_row_whose_cited_blob_changed_is_stale(self):
        rows = [dict(ROWS[2], surface=[{"name": "now", "path": "src/clock.py", "blob": "abc123"}]),
                dict(ROWS[3], surface=[])]
        now = {"src/clock.py": "abc123ffff"}
        self.assertEqual([r["stale"] for r in owners.mark_stale(rows, now.get)], [False, False])
        self.assertEqual([r["stale"] for r in owners.mark_stale(rows, {"src/clock.py": "999"}.get)],
                         [True, False])
        self.assertTrue(owners.mark_stale(rows, {}.get)[0]["stale"])  # the file is gone

    def test_near_walks_two_hops_from_the_anchors_owners(self):
        rows, unowned = owners.near(ROWS, ["src/http/client.py", "docs/x.md"], EDGES)
        self.assertEqual([r["concept"] for r in rows], ["Http", "Retry", "Clock"])
        self.assertEqual(unowned, ["docs/x.md"])
        rows, _ = owners.near(ROWS, ["src/clock.py"], EDGES, hops=1)
        self.assertEqual([r["concept"] for r in rows], ["Clock", "Config", "Retry"])

    def test_near_holds_its_cap_on_a_wide_fan(self):
        rows = [{"concept": f"C{i}", "paths": [f"m{i}.py"]} for i in range(60)]
        edges = [("m0.py", f"m{i}.py", "exact") for i in range(1, 60)]
        got, _ = owners.near(rows, ["m0.py"], edges, cap=20)
        self.assertEqual(len(got), 20)
        self.assertEqual(got[0]["concept"], "C0")

    def test_stamped_cites_what_the_file_defines_and_names_what_it_does_not(self):
        rows = [{"concept": "Clock", "paths": ["src/clock.py", "gone/"], "does": "time",
                 "surface": [{"name": "now", "path": "src/clock.py"},
                             {"name": "nope", "path": "src/clock.py"}, "now"]}]
        got, problems = owners.stamped(rows, lambda p, n: "b10b" if n == "now" else None,
                                       lambda p: p != "gone")
        self.assertEqual(got[0]["surface"], [{"name": "now", "path": "src/clock.py", "blob": "b10b"}])
        self.assertEqual(problems, ["Clock: path gone/ is not in the repository",
                                    "Clock: src/clock.py does not define nope",
                                    'Clock: a surface entry must be {"name": ..., "path": ...}'])
        self.assertTrue(owners.stamped([{}] * 41, None, None)[1][0].startswith("owners.json has 41 rows"))


FILES = {
    "src/app/__init__.py": "",
    "src/app/http.py": "from app.retry import budget\n\ndef send(url):\n    return budget.allow(1)\n",
    "src/app/retry/__init__.py": "",
    "src/app/retry/budget.py": "from app import clock\nLIMIT = 3\n\nclass Budget:\n    def spend(self):\n"
                               "        pass\n\ndef allow(n):\n    return n < LIMIT and clock.now()\n",
    "src/app/clock.py": "import time\n\ndef now():\n    return time.time()\n",
    "src/app/cli.py": "from app import http\n\ndef main():\n    http.send('x')\n",
    "src/app/unrelated.py": "def lonely():\n    pass\n",
    "tests/test_budget.py": "from app.retry import budget\n\ndef test_allow():\n    assert budget.allow(1)\n",
    "svc/a/Budget.java": "package a;\npublic class Budget {\n    Clock c;\n}\n",
    "svc/a/Clock.java": "package a;\npublic class Clock {}\n",
}


class Neighbourhood(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="janus-map-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        for rel, text in FILES.items():
            os.makedirs(os.path.dirname(os.path.join(self.repo, rel)), exist_ok=True)
            with open(os.path.join(self.repo, rel), "w") as f:
                f.write(text)
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@e")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
            subprocess.run(["git", *args], cwd=self.repo, env=env, check=True)
        self.home = paths.state_home("default", {"JANUS_HOME": os.path.join(self.tmp, "janus")})
        self.commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, check=True,
                                     capture_output=True, text=True).stdout.strip()

    def near(self, anchors, **kw):
        return graph.neighbourhood(self.home, "repo", self.repo, self.commit, anchors, **kw)

    def test_forward_edges_and_the_anchors_importers(self):
        got = self.near(["src/app/retry/budget.py"])
        self.assertEqual(sorted(got["files"]), ["src/app/clock.py", "src/app/http.py",
                                               "src/app/retry/budget.py", "tests/test_budget.py"])
        self.assertIn(["src/app/retry/budget.py", "src/app/clock.py", "exact"], got["edges"])
        self.assertIn(["src/app/http.py", "src/app/retry/budget.py", "exact"], got["edges"])
        self.assertNotIn("src/app/unrelated.py", got["files"])
        names = [d["name"] for d in got["files"]["src/app/retry/budget.py"]["definitions"]]
        self.assertEqual(names, ["Budget", "Budget.spend", "allow"])

    def test_the_cap_and_the_kept_answer(self):
        got = self.near(["src/app/retry/budget.py"], cap=2)
        self.assertEqual(len(got["files"]), 2)
        first = self.near(["src/app/http.py"])
        shutil.rmtree(os.path.join(self.repo, ".git"))  # the second answer needs no git
        self.assertEqual(self.near(["src/app/http.py"]), first)

    def test_a_same_package_jvm_mention_is_an_approximate_edge(self):
        got = self.near(["svc/a/Clock.java"])
        self.assertEqual(got["edges"], [["svc/a/Budget.java", "svc/a/Clock.java", "approximate"]])

    def test_anchors_are_source_files_holding_the_requests_words(self):
        got = planning.anchor_files(self.repo, self.commit, "the budget should allow a fourth retry")
        self.assertEqual(got[0], "src/app/retry/budget.py")
        self.assertNotIn("tests/test_budget.py", got)

    def test_the_map_at_a_commit_and_whether_it_covers_a_request(self):
        blob = graph.tree(self.repo, self.commit)["src/app/clock.py"]
        rows = [{"concept": "Clock", "paths": ["src/app/clock.py"],
                 "surface": [{"name": "now", "path": "src/app/clock.py", "blob": blob}]},
                {"concept": "Old", "paths": ["src/app/cli.py"],
                 "surface": [{"name": "main", "path": "src/app/cli.py", "blob": "0" * 40}]}]
        store.write_json(knowledge.map_path(self.home, "repo"), "owners", {"rows": rows})
        self.assertEqual([(r["concept"], r["stale"]) for r in
                          knowledge.map_rows(self.home, "repo", self.repo, self.commit)],
                         [("Clock", False), ("Old", True)])
        self.assertFalse(knowledge.map_misses(self.home, "repo", ["src/app/clock.py", "src/app/cli.py"]))
        self.assertTrue(knowledge.map_misses(self.home, "repo", ["src/app/http.py", "src/app/x.py",
                                                                 "src/app/clock.py"]))
        self.assertFalse(knowledge.map_misses(self.home, "repo", []))
        self.assertTrue(knowledge.has_cartographer_cards(self.home, "repo"))


MAP = [{"concept": "Http", "paths": ["src/http/"], "does": "sends requests",
        "surface": [{"name": "send", "path": "src/http/client.py", "blob": "b1"}]},
       {"concept": "Clock", "paths": ["src/clock.py"], "does": "tells the time", "not": "sleeping",
        "surface": [{"name": "now", "path": "src/clock.py", "blob": "b2"}]}]
NEW = {"concept": "RetryBudget", "repo": "app", "change": "new", "paths": ["src/retry/"],
       "surface": ["Budget"], "does": "counts attempts", "reason": "nothing counts attempts today"}


class Delta(unittest.TestCase):
    """23.3: a design's delta against the map."""

    def problems(self, delta, **kw):
        return owners.validate_delta(delta, {"app": MAP}, **kw)[0]

    def test_a_good_delta_gives_the_map_the_feature_works_under(self):
        problems, applied = owners.validate_delta(
            [NEW, {"concept": "Http", "repo": "app", "change": "changed", "does": "asks the budget first"}],
            {"app": MAP})
        self.assertEqual(problems, [])
        rows = {r["concept"]: r for r in applied["app"]}
        self.assertEqual(sorted(rows), ["Clock", "Http", "RetryBudget"])
        self.assertEqual((rows["Http"]["does"], rows["Http"]["paths"]),
                         ("asks the budget first", ["src/http/"]))        # paths kept
        self.assertEqual(MAP[0]["does"], "sends requests")                # the map itself is untouched

    def test_each_rule_is_one_line(self):
        self.assertIn("not a list", self.problems({})[0])
        self.assertIn("a new owner needs a `reason`", self.problems([dict(NEW, reason=" ")])[0])
        self.assertIn("Clock is already in the map of app: one concept has one owner",
                      self.problems([dict(NEW, concept="Clock")])[0])
        self.assertIn("`changed`, but the map has no such concept",
                      self.problems([dict(NEW, change="changed")])[0])
        self.assertEqual(self.problems([dict(NEW, paths=["src/http/"])]),
                         ["RetryBudget: path src/http/ is already owned by Http"])
        self.assertIn("`repo` must be one of app", self.problems([dict(NEW, repo="other")])[0])
        self.assertIn("`change` must be one of", self.problems([dict(NEW, change="add")])[0])
        self.assertIn("`paths` must list", self.problems([dict(NEW, paths=[])])[0])
        self.assertIn("13 rows, over 12", self.problems(
            [dict(NEW, concept=f"C{i}", paths=[f"p{i}/"]) for i in range(13)])[0])

    def test_mapped_is_for_code_that_exists(self):
        row = {"concept": "Config", "repo": "app", "change": "mapped", "paths": ["src/config.py"]}
        self.assertEqual(self.problems([row], exists=lambda repo, p: True), [])
        self.assertEqual(self.problems([row], exists=lambda repo, p: False),
                         ["Config: `mapped` path src/config.py is not in app"])


class TaskOwners(unittest.TestCase):
    def setUp(self):
        self.applied = owners.validate_delta([NEW], {"app": MAP})[1]

    def problems(self, **task):
        t = dict({"id": "t01", "slice": 1, "owner": "RetryBudget"}, **task)
        return owners.task_problems([t], {1: "app"}, self.applied,
                                    is_test=lambda repo, p: p.startswith("tests/"))

    def test_a_task_has_one_owner_from_the_map_or_the_delta(self):
        self.assertEqual(self.problems(new=["src/retry/budget.py", "tests/test_budget.py"],
                                       uses=["Clock"]), [])
        self.assertIn("owner None is not in the map or the delta of app", self.problems(owner=None)[0])
        self.assertIn("owner 'Budget' is not in the map", self.problems(owner="Budget")[0])
        self.assertIn("uses 'Timer', which is not in the map", self.problems(uses=["Timer"])[0])
        self.assertIn("uses its own owner", self.problems(uses=["RetryBudget"])[0])

    def test_task_paths_fall_inside_the_owner_and_tests_are_exempt(self):
        self.assertEqual(self.problems(owns=["src/http/client.py"]),
                         ["t01: path src/http/client.py is outside its owner RetryBudget (src/retry/)"])
        self.assertEqual(self.problems(new=["tests/retry/test_x.py"]), [])
        self.assertIn("9 paths, over 8", self.problems(new=[f"src/retry/f{i}.py" for i in range(9)])[0])

    def test_owns_is_derived_from_the_owner(self):
        rows = self.applied["app"]
        self.assertEqual(owners.derived_owns({"owner": "RetryBudget"}, rows), ["src/retry/"])
        self.assertEqual(owners.derived_owns({"owner": "RetryBudget", "owns": ["src/retry/a.py"]}, rows),
                         ["src/retry/a.py"])
        self.assertEqual(owners.derived_owns({"owner": "Nobody"}, rows), [])

    def test_the_use_lines_are_signatures_and_say_what_is_not_written_yet(self):
        text = {"src/clock.py": "import time\n\ndef now() -> float:\n    return time.time()\n"}
        self.assertEqual(owners.surface_lines(MAP[1], text.get),
                         ["Clock.now: def now() -> float  [src/clock.py:3]"])
        new = next(r for r in self.applied["app"] if r["concept"] == "RetryBudget")
        self.assertEqual(owners.surface_lines(new, text.get),
                         ["RetryBudget.Budget  [src/retry/] (not written yet)"])

    def test_the_plan_cards_digest_is_at_most_eight_lines(self):
        tasks = [{"owner": "RetryBudget", "uses": ["Clock"]}, {"owner": "Http", "uses": ["RetryBudget"]}]
        self.assertEqual(owners.digest([NEW], tasks),
                         ["New owner   RetryBudget   src/retry/   counts attempts",
                          "Tasks in    Http", "Uses        Clock (no second copy)"])
        many = [dict(NEW, concept=f"C{i}") for i in range(12)]
        got = owners.digest(many, tasks)
        self.assertEqual((len(got), got[-1]), (8, "+7 more in delta.json"))
        self.assertEqual(owners.row_text(MAP[1]),
                         "Clock [src/clock.py]: tells the time; not: sleeping; surface: now")


TS = """import { a } from './a'
export interface Budget {
  limit: number
}
export async function allow(n: number): Promise<boolean> {
  const inner = () => 1
  return n < 3
}
export const refuse = (n: number) => !allow(n)
export default class RetryBudget extends Base {
  spend(n) {}
}
const LIMIT = 3
"""
JAVA = """package a.b;

public final class Budget implements Limit {
    private int used = compute();

    public Budget(int limit) {
        this.limit = limit;
    }

    @Override
    public boolean allow(int n) {
        if (n > 3) {
            return false;
        }
        return true;
    }
}

interface Limit {
    boolean allow(int n);
}
"""
GO = """package retry

type Budget struct {
	limit int
}

func (b *Budget) Allow(n int) bool {
	return n < b.limit
}

func New(limit int) *Budget {
	return &Budget{limit: limit}
}
"""
KOTLIN = """package a.b

data class Budget(val limit: Int) {
    fun allow(n: Int): Boolean = n < limit
}

fun String.shout(): String = uppercase()
typealias Id = String
"""


class PatternDefinitions(unittest.TestCase):
    def names(self, path, text):
        found, how = definitions.extract(path, text)
        self.assertEqual(how, "approximate")
        return [(d["name"], d["kind"]) for d in found]

    def test_typescript(self):
        self.assertEqual(self.names("a.ts", TS), [("Budget", "class"), ("allow", "function"),
                                                  ("refuse", "function"), ("RetryBudget", "class")])
        found, _ = definitions.extract("a.ts", TS)
        self.assertEqual((found[1]["line"], found[1]["end"]), (5, 8))
        self.assertEqual(found[1]["signature"], "export async function allow(n: number): Promise<boolean>")

    def test_java(self):
        self.assertEqual(self.names("a/b/Budget.java", JAVA),
                         [("Budget", "class"), ("Budget.Budget", "method"), ("Budget.allow", "method"),
                          ("Limit", "class")])

    def test_go(self):
        self.assertEqual(self.names("retry/budget.go", GO),
                         [("Budget", "class"), ("Budget.Allow", "method"), ("New", "function")])

    def test_kotlin(self):
        self.assertEqual(self.names("a/b/Budget.kt", KOTLIN),
                         [("Budget", "class"), ("Budget.allow", "method"), ("shout", "function"),
                          ("Id", "class")])

    def test_added_compares_like_with_like(self):
        before, _ = definitions.extract("a.go", GO)
        after, _ = definitions.extract("a.go", GO + "\nfunc Extra() {}\n")
        self.assertEqual(definitions.added(before, after), ["Extra"])


if __name__ == "__main__":
    unittest.main()
