"""The built-in hygiene scan (lib/janus/hygiene.py): what it finds and what it leaves."""
import json
import tempfile
import unittest
from pathlib import Path

from janus import drafts, hygiene, judge

HELPER = """def total(items):
    result = 0
    for item in items:
        if item.price > 0 and item.quantity > 0:
            result += item.price * item.quantity
        else:
            result += 0
    return round(result, 2)
"""
COPY = """def invoice_sum(items):
    result = 0
    for item in items:
        if item.price > 0 and item.quantity > 0:
            result += item.price * item.quantity
        else:
            result += 0
    return round(result, 2)
"""


class Scan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_a_block_copied_from_elsewhere_is_a_duplicate(self):
        (self.root / "src").mkdir()
        (self.root / "src" / "cart.py").write_text(HELPER)
        (self.root / "src" / "invoice.py").write_text("import cart\n\n" + COPY)
        found = hygiene.scan(self.root, ["src/cart.py", "src/invoice.py"],
                             {"src/invoice.py": [(1, 11)]})
        self.assertEqual([(d["file"], d["of_file"]) for d in found["duplicates"]],
                         [("src/invoice.py", "src/cart.py")])
        # the signature differs; the body repeats
        self.assertIn("src/invoice.py:4-9 repeats src/cart.py:2", hygiene.summary(found))

    def test_existing_duplication_the_task_did_not_add_is_not_its_finding(self):
        (self.root / "a.py").write_text(HELPER)
        (self.root / "b.py").write_text(COPY)
        (self.root / "c.py").write_text("def greet():\n    return 'hi'\n")
        found = hygiene.scan(self.root, ["a.py", "b.py", "c.py"], {"c.py": [(1, 2)]})
        self.assertEqual(found["duplicates"], [])

    def test_two_copies_added_by_one_task_are_one_finding(self):
        (self.root / "a.py").write_text(HELPER)
        (self.root / "b.py").write_text(COPY)
        found = hygiene.scan(self.root, ["a.py", "b.py"], {"a.py": [(1, 8)], "b.py": [(1, 8)]})
        self.assertEqual(len(found["duplicates"]), 1)

    def test_strings_numbers_comments_and_spacing_do_not_hide_a_copy(self):
        (self.root / "a.js").write_text(
            "function a(x) {\n  const value = loadFromRegistry('one', 10, options);\n"
            "  if (!value || value.expired) {\n    logger.warn('missing one', {key: x});\n"
            "    return fallbackValue(x, 1, options);\n  }\n"
            "  return transformValue(value, x, options);\n}\n")
        (self.root / "b.js").write_text(
            "function b(x) {\n  // the same, for two\n"
            "  const value = loadFromRegistry(\"two\", 20, options);\n"
            "  if (!value   ||   value.expired) {\n      logger.warn(\"missing two\", {key: x});\n"
            "    return fallbackValue(x, 2, options);\n  }\n"
            "  return transformValue(value, x, options);\n}\n")
        found = hygiene.scan(self.root, ["a.js", "b.js"], {"b.js": [(1, 9)]})
        self.assertEqual(len(found["duplicates"]), 1)

    def test_an_added_name_nothing_uses_is_listed_not_a_duplicate(self):
        (self.root / "a.py").write_text("def helper_one():\n    return 1\n\n\ndef used():\n    return 2\n")
        (self.root / "b.py").write_text("from a import used\nprint(used())\n")
        found = hygiene.scan(self.root, ["a.py", "b.py"], {"a.py": [(1, 6)]})
        self.assertEqual([u["name"] for u in found["unused"]], ["helper_one"])
        self.assertEqual(found["duplicates"], [])

    def test_a_decorated_definition_is_not_unused(self):
        (self.root / "r.py").write_text("@register('x', 1)\ndef read_thing(path):\n    return 1\n\n\n"
                                        "def lonely_one():\n    return 2\n")
        found = hygiene.scan(self.root, ["r.py"], {"r.py": [(1, 7)]})
        self.assertEqual([u["name"] for u in found["unused"]], ["lonely_one"])

    def test_nothing_to_say_is_an_empty_summary(self):
        (self.root / "a.py").write_text("x = 1\n")
        self.assertEqual(hygiene.summary(hygiene.scan(self.root, ["a.py"], {"a.py": [(1, 1)]})), "")


class JudgeEvidence(unittest.TestCase):
    """A reject may cite a duplicate, and only one the scan recorded for this tree."""
    FOUND = [{"file": "src/invoice.py", "line": 2, "to": 7, "of_file": "src/app.py", "of_line": 6}]

    def check(self, evidence):
        return judge.checkable(evidence, changed={}, approved=[], run_check=lambda *a: 0,
                               duplicates=self.FOUND)

    def test_a_recorded_duplicate_is_checkable(self):
        ev = [{"duplicate": "src/invoice.py", "line": 2}]
        self.assertEqual(self.check(ev), ev)

    def test_an_invented_one_is_not(self):
        self.assertEqual(self.check([{"duplicate": "src/invoice.py", "line": 40}]), [])
        self.assertEqual(self.check([{"duplicate": "src/other.py", "line": 2}]), [])

    def test_the_status_file_accepts_the_shape(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "status.json").write_text(json.dumps({
                "status": "reject", "note": "copied", "evidence": [{"duplicate": "a.py", "line": 3}]}))
            doc, problem = drafts.read_status("judge", d)
            self.assertIsNone(problem)
            self.assertEqual(doc["evidence"], [{"duplicate": "a.py", "line": 3}])


if __name__ == "__main__":
    unittest.main()
