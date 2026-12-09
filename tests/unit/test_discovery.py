"""P4-11: discovery adapters: a static list and one command, all or nothing."""
import json
import os
import sys
import tempfile
import unittest

from janus import discovery, graph

ROW = {"repo": "a", "kind": "provides", "key": "svc:billing"}


class Adapters(unittest.TestCase):
    def test_static_and_command(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "rows.jsonl")
        with open(p, "w") as f:
            f.write(json.dumps(ROW) + "\n" + json.dumps({"repo": "b", "kind": "requires",
                                                        "key": "svc:billing"}) + "\n")
        facts, problems = discovery.run({"kind": "static", "path": p}, {"a", "b"})
        self.assertEqual(problems, [])
        self.assertEqual(graph.edges(facts), [("b", "a", "svc:billing")])
        cmd = [sys.executable, "-c", "import json; print(json.dumps(%r))" % ROW]
        facts, problems = discovery.run({"kind": "command", "argv": cmd}, {"a"})
        self.assertEqual((problems, facts["a"][0]["key"]), ([], "svc:billing"))

    def test_a_malformed_row_voids_the_batch(self):
        text = json.dumps(ROW) + "\n" + json.dumps({"repo": "a", "kind": "edge", "key": "x"}) + "\n"
        facts, problems = discovery.parse(text, {"a", "b"}, "static t")
        self.assertEqual(problems, ["static t row 2: kind must be one of provides, requires, module, "
                                    "contract, declared_key"])
        self.assertEqual([x["kind"] for x in facts["a"]], ["unparsed"])  # nothing from the batch
        self.assertEqual(graph.fanout(facts, "a"), ("unknown", None))
        facts, problems = discovery.parse("{not json\n", {"a"}, "s")
        self.assertIn("row 1 is not JSON", problems[0])
        facts, problems = discovery.run({"kind": "command", "argv": [sys.executable, "-c", "exit(3)"]}, {"a"})
        self.assertIn("exit 3", facts["a"][0]["value"])


class Configured(unittest.TestCase):
    """`set discovery: <file>` lists a static adapter; graph.all_facts merges its rows."""

    def test_listed_file_feeds_the_graph(self):
        from janus import paths, store
        d = tempfile.mkdtemp()
        home = paths.StateHome(d)
        store.write_json(home.workspace_json, "workspace", {"name": "w", "repos": [
            {"id": "a"}, {"id": "b"}]})
        rows = os.path.join(d, "rows.jsonl")
        with open(rows, "w") as f:
            f.write(json.dumps(ROW) + "\n" + json.dumps({"repo": "b", "kind": "requires",
                                                        "key": "svc:billing"}) + "\n")
        self.assertEqual(discovery.add_static(home, rows, ["a", "b"]), 2)
        self.assertEqual(graph.edges(graph.all_facts(home, ["a", "b"])), [("b", "a", "svc:billing")])
        self.assertEqual(graph.neighbours(graph.all_facts(home, ["a", "b"]), ["a"]), ["b"])
        with open(rows, "a") as f:
            f.write("{broken\n")
        with self.assertRaises(ValueError):
            discovery.add_static(home, rows, ["a", "b"])


if __name__ == "__main__":
    unittest.main()
