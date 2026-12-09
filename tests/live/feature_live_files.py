"""Starter files for a live-run repo: a tiny Python package with unittest tests.
`lib` is a library others import; anything else is an app."""
import os
import sys

name, dest = sys.argv[1], sys.argv[2]
files = {
    "README.md": f"# {name}\n",
    ".gitignore": "__pycache__/\n",
    "tests/__init__.py": "",
}
if name == "lib":
    files.update({
        "pyproject.toml": '[project]\nname = "acme-lib"\nversion = "1.0.0"\n',
        "acme_lib/__init__.py": "from acme_lib.text import greet\n\n__all__ = ['greet']\n",
        "acme_lib/text.py": "def greet(name):\n    return 'hello ' + name\n",
        "tests/test_text.py": "import unittest\n\nfrom acme_lib.text import greet\n\n\nclass T(unittest.TestCase):\n"
                              "    def test_greet(self):\n        self.assertEqual(greet('a'), 'hello a')\n",
    })
else:
    files.update({
        "requirements.txt": "acme-lib\n" if name != "app" else "",
        "{}/__init__.py".format(name.replace("-", "_")): "",
        "{}/main.py".format(name.replace("-", "_")): (f"from acme_lib import greet\n\n\ndef "
                                                      f"run():\n    return greet('{name}')\n")
        if name != "app" else "def run():\n    return 'app'\n",
        "tests/test_main.py": "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n"
                              "        self.assertTrue(True)\n",
    })
for p, t in files.items():
    path = os.path.join(dest, p)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(t)
