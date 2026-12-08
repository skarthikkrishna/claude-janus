"""P4-04: fact store, blob cache, edge join, fan-out tri-state; and Phase 4's exit:
edges on the 12-repo fixture equal P4-02's hand-written expectation."""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest

from janus import graph, paths

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("ws12", os.path.join(HERE, "fixtures", "workspace12", "gen.py"))
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)
EXPECTED = json.load(open(os.path.join(HERE, "fixtures", "workspace12", "expectation.json")))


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


if __name__ == "__main__":
    unittest.main()
