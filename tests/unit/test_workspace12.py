"""P4-01: the 12-repo fixture generator is deterministic and offline."""
import importlib.util
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "workspace12", os.path.join(HERE, "fixtures", "workspace12", "gen.py"))
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def make(test):
    d = tempfile.mkdtemp(prefix="janus-ws12-")
    test.addCleanup(lambda: subprocess.run(["rm", "-rf", d], check=False))
    gen.generate(d)
    return d


class Generator(unittest.TestCase):
    def test_deterministic_twelve_repos_with_base_refs(self):
        a, b = make(self), make(self)
        self.assertEqual(len(gen.REPOS), 12)
        self.assertEqual(gen.heads(a), gen.heads(b))
        for rid in gen.REPOS:
            base = subprocess.run(["git", "rev-parse", "refs/remotes/origin/main"],
                                  cwd=os.path.join(a, rid), capture_output=True, text=True, check=False)
            self.assertEqual(base.stdout.strip(), gen.heads(a)[rid])
        self.assertTrue(os.path.exists(os.path.join(a, "declared.json")))


if __name__ == "__main__":
    unittest.main()
