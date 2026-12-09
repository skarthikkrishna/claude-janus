"""The ownership map's rules and the path tree (spec 23.1), and Python definitions (23.2)."""
import unittest

from janus import definitions, owners

ROWS = [
    {"concept": "App", "paths": ["src/"], "surface": [], "does": "the application", "not": ""},
    {"concept": "RetryBudget", "paths": ["src/retry/"], "surface": ["Budget"], "does": "counts"},
    {"concept": "Clock", "paths": ["src/retry/clock.py", "lib/time.py"], "surface": []},
]


class TreeTest(unittest.TestCase):
    def test_the_longest_prefix_owns_a_file(self):
        t = owners.Tree(ROWS)
        self.assertEqual(t.owner_of("src/main.py"), "App")
        self.assertEqual(t.owner_of("src/retry/budget.py"), "RetryBudget")
        self.assertEqual(t.owner_of("src/retry/deep/x.py"), "RetryBudget")
        self.assertEqual(t.owner_of("src/retry/clock.py"), "Clock")
        self.assertEqual(t.owner_of("lib/time.py"), "Clock")

    def test_a_file_no_row_covers_has_no_owner(self):
        t = owners.Tree(ROWS)
        self.assertIsNone(t.owner_of("lib/other.py"))
        self.assertIsNone(t.owner_of("srcx/main.py"))  # a prefix is whole path parts
        self.assertIsNone(t.owner_of("README.md"))

    def test_a_row_for_the_repository_owns_what_nothing_else_does(self):
        t = owners.Tree(ROWS + [{"concept": "Rest", "paths": ["."]}])
        self.assertEqual(t.owner_of("README.md"), "Rest")
        self.assertEqual(t.owner_of("src/retry/x.py"), "RetryBudget")


class ValidateTest(unittest.TestCase):
    def test_a_good_map_has_no_problems(self):
        self.assertEqual(owners.validate(ROWS), [])

    def test_one_concept_has_one_owner(self):
        out = owners.validate(ROWS + [{"concept": "Clock", "paths": ["x/"]}])
        self.assertTrue(any("Clock appears twice" in p for p in out), out)

    def test_one_path_has_one_owner(self):
        out = owners.validate(ROWS + [{"concept": "Other", "paths": ["src/retry"]}])
        self.assertTrue(any("already owned by RetryBudget" in p for p in out), out)

    def test_shape(self):
        out = owners.validate([{"concept": "bad name", "paths": ["a"]},
                               {"concept": "NoPaths", "paths": []},
                               {"concept": "Glob", "paths": ["src/*.py"]},
                               {"concept": "Long", "paths": ["a"], "does": "x" * 161},
                               {"concept": "Wide", "paths": ["b"], "surface": ["n"] * 13}])
        self.assertEqual(len(out), 5, out)
        self.assertEqual(owners.validate("nope"), ["the map is not a list of rows"])


SOURCE = '''
import os
LIMIT = 3
A, B = 1, 2

def allow(n: int, *, strict=False) -> bool:
    def inner():
        pass
    return n < LIMIT

async def fetch(url):
    pass

@decorated
class Budget(Base):
    size: int = 0
    def spend(self, n):
        pass
'''


class PythonDefinitionsTest(unittest.TestCase):
    def test_top_level_definitions_with_signatures(self):
        found, how = definitions.extract("src/budget.py", SOURCE)
        self.assertEqual(how, "exact")
        by = {d["name"]: d for d in found}
        self.assertEqual(sorted(by), ["A", "B", "Budget", "Budget.spend", "LIMIT", "allow", "fetch"])
        self.assertEqual(by["allow"]["signature"], "def allow(n: int, *, strict=False) -> bool")
        self.assertEqual(by["fetch"]["signature"], "async def fetch(url)")
        self.assertEqual(by["Budget"]["signature"], "class Budget(Base)")
        self.assertEqual((by["allow"]["line"], by["allow"]["end"]), (6, 9))
        self.assertEqual(by["Budget.spend"]["kind"], "method")
        self.assertNotIn("inner", by)

    def test_what_does_not_parse_is_unparsed_never_empty_and_exact(self):
        self.assertEqual(definitions.extract("a.py", "def broken(:"), ([], "unparsed"))
        self.assertEqual(definitions.extract("a.unknown", "anything"), ([], "unparsed"))

    def test_added_is_top_level_functions_and_classes_only(self):
        before, _ = definitions.extract("a.py", "def old():\n    pass\nX = 1\n")
        after, _ = definitions.extract("a.py", "def old():\n    pass\nY = 2\ndef new():\n    pass\n"
                                               "class K:\n    def m(self):\n        pass\n")
        self.assertEqual(definitions.added(before, after), ["new", "K"])
        self.assertEqual(definitions.added(None, after), ["old", "new", "K"])


if __name__ == "__main__":
    unittest.main()
