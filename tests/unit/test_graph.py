"""P4-04: fact store, blob cache, edge join, fan-out tri-state; and Phase 4's exit:
edges on the 12-repo fixture equal P4-02's hand-written expectation."""
import importlib.util
import json
from pathlib import Path
import os
import shutil
import tempfile
import unittest

from janus import graph, paths

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("ws12", os.path.join(HERE, "fixtures", "workspace12", "gen.py"))
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)
EXPECTED = json.loads(Path(os.path.join(HERE, "fixtures", "workspace12", "expectation.json")).read_text())


def f(repo, kind, key, path="m"):
    return {"repo": repo, "path": path, "blob": "b", "kind": kind, "key": key, "value": None,
            "reliability": "high"}


class Joins(unittest.TestCase):
    def test_edges_cross_repo_only_and_fanout_tri_state(self):
        fb = {"a": [f("a", "provides", "k1"), f("a", "requires", "k1")],
              "b": [f("b", "requires", "k1")], "c": [f("c", "provides", "k2")]}
        self.assertEqual(graph.edges(fb), [("b", "a", "k1")])
        self.assertEqual(graph.fanout(fb, "a"), ("known", 1))
        self.assertEqual(graph.fanout(fb, "c"), ("none", 0))
        self.assertEqual(graph.neighbours(fb, ["b"]), ["a"])

    def test_any_unparsed_manifest_makes_fanout_unknown(self):
        fb = {"a": [f("a", "provides", "k1")], "b": [f("b", "requires", "k1")],
              "c": [f("c", "provides", "k2")], "d": [f("d", "unparsed", "build.gradle.kts")]}
        self.assertEqual(graph.fanout(fb, "d"), ("unknown", None))  # its own manifest
        self.assertEqual(graph.fanout(fb, "c"), ("unknown", None))  # d might consume c
        self.assertEqual(graph.fanout(fb, "a"), ("known", 1))       # a lower bound


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="janus-graph-")
        gen.generate(os.path.join(cls.tmp, "src"))
        cls.home = paths.state_home("default", {"JANUS_HOME": os.path.join(cls.tmp, "janus")})
        declared = json.loads(Path(os.path.join(cls.tmp, "src", "declared.json")).read_text())["keys"]
        cls.fb = {}
        for rid in sorted(gen.REPOS):
            co = os.path.join(cls.tmp, "src", rid)
            facts = graph.extract(cls.home, rid, co, "refs/remotes/origin/main",
                                  remote="github.com/acme/" + rid, declared=declared)
            graph.index_repo(cls.home, {"id": rid}, co, gen.heads(os.path.join(cls.tmp, "src"))[rid],
                             facts=facts)
            cls.fb[rid] = facts

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_edges_equal_the_hand_written_expectation(self):
        self.assertEqual([list(e) for e in graph.edges(self.fb)], EXPECTED["edges"])

    def test_unparsed_fanout_and_provides(self):
        self.assertEqual([list(u) for u in graph.unparsed(self.fb)], EXPECTED["unparsed"])
        self.assertEqual({r: list(graph.fanout(self.fb, r)) for r in self.fb}, EXPECTED["fanout"])
        res = graph.resolve(self.fb)
        self.assertEqual({r: sorted({x["key"] for x in res[r] if x["kind"] == "provides"}) for r in res},
                         EXPECTED["provides"])

    def test_store_index_and_blob_cache(self):
        self.assertEqual(graph.all_facts(self.home, sorted(gen.REPOS)),
                         {r: sorted(self.fb[r], key=lambda x: (x["path"], x["kind"], x["key"],
                                                                json.dumps(x.get("value"))))
                          for r in self.fb})
        idx = graph.read_index(self.home)
        self.assertEqual(sorted(idx), sorted(gen.REPOS))
        self.assertTrue(all(v["extractor_versions"] for v in idx.values()))
        # a second extraction reads every blob from the cache: no cat-file
        from janus import gitx
        calls = []
        real = gitx.run

        def counting(args, cwd, **kw):
            calls.append(args[0] if args[0] != "cat-file" else "cat-file")
            return real(args, cwd, **kw)
        gitx.run = counting
        try:
            co = os.path.join(self.tmp, "src", "core-lib")
            again = graph.extract(self.home, "core-lib", co, "refs/remotes/origin/main",
                                  remote="github.com/acme/core-lib")
        finally:
            gitx.run = real
        self.assertNotIn("cat-file", calls)
        self.assertEqual(sorted(map(json.dumps, again)), sorted(map(json.dumps, self.fb["core-lib"])))


if __name__ == "__main__":
    unittest.main()
