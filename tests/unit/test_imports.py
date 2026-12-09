"""Import edges (spec 23.2): a corpus per language, and the property the manifest
readers hold (13.2): with a form outside the reader's subset inserted, a file gives its
expected edges or says `unparsed`, never another edge."""
import unittest

from janus import imports

FILES = imports.Files("""
src/app/__init__.py src/app/main.py src/app/retry/__init__.py src/app/retry/budget.py
src/app/retry/clock.py src/app/config.py tests/test_budget.py
web/src/index.ts web/src/retry/budget.ts web/src/retry/index.ts web/src/clock.tsx web/src/util.js
svc/src/main/java/com/acme/retry/Budget.java svc/src/main/java/com/acme/retry/Clock.java
svc/src/main/java/com/acme/Config.java svc/src/main/kotlin/com/acme/retry/Policy.kt
go.mod cmd/tool/main.go internal/retry/budget.go internal/retry/budget_test.go internal/clock/clock.go
""".split())
GO = {"": "example.com/tool"}

# (path, text, expected edges, forms outside the subset that must not add an edge)
CORPUS = [
    ("src/app/main.py",
     "import os\nimport app.config\nfrom app.retry import budget\nfrom app.retry.clock import now\n"
     "from requests import get\n",
     ["src/app/config.py", "src/app/retry/budget.py", "src/app/retry/clock.py"],
     ["import importlib\nm = importlib.import_module(name)\n", "x = __import__(name)\n"]),
    ("src/app/retry/budget.py",
     "from . import clock\nfrom .clock import now\nfrom .. import config\nfrom ..config import LIMIT\n",
     ["src/app/config.py", "src/app/retry/clock.py"], []),
    ("src/app/retry/clock.py", "from app import retry\nimport app\n",
     ["src/app/__init__.py", "src/app/retry/__init__.py"], []),
    ("web/src/index.ts",
     "import { Budget } from './retry/budget'\nimport type { Clock } from \"./clock\"\n"
     "import React from 'react'\nexport * from './retry'\nconst u = require('./util.js')\n"
     "// import { no } from './nowhere'\nconst lazy = () => import('./clock')\n",
     ["web/src/clock.tsx", "web/src/retry/budget.ts", "web/src/retry/index.ts", "web/src/util.js"],
     ["const m = require(name)\n", "const m = await import(path)\n", "import x from '@/retry/budget'\n"]),
    ("web/src/retry/budget.ts", "import { now } from '../clock.js'\nimport '../util'\n",
     ["web/src/clock.tsx", "web/src/util.js"], []),
    ("svc/src/main/java/com/acme/retry/Budget.java",
     "package com.acme.retry;\n\nimport com.acme.Config;\nimport static com.acme.retry.Clock.now;\n"
     "import java.util.List;\nimport com.acme.retry.Policy;\n\npublic class Budget {}\n",
     ["svc/src/main/java/com/acme/Config.java", "svc/src/main/java/com/acme/retry/Clock.java",
      "svc/src/main/kotlin/com/acme/retry/Policy.kt"],
     ["import com.acme.retry.*;\n"]),
    ("svc/src/main/kotlin/com/acme/retry/Policy.kt",
     "package com.acme.retry\n\nimport com.acme.Config\nimport com.acme.retry.Budget as B\n"
     "import kotlin.math.max\n",
     ["svc/src/main/java/com/acme/Config.java", "svc/src/main/java/com/acme/retry/Budget.java"],
     ["import com.acme.retry.helper\n"]),
    ("cmd/tool/main.go",
     'package main\n\nimport (\n\t"fmt"\n\tr "example.com/tool/internal/retry"\n)\n'
     'import "example.com/tool/internal/clock"\nimport "example.com/other/x"\n',
     ["internal/clock/clock.go", "internal/retry/budget.go"], []),
]


class Corpus(unittest.TestCase):
    def test_each_language_reproduces_its_corpus(self):
        for path, text, expected, _ in CORPUS:
            with self.subTest(path=path):
                got, unparsed = imports.edges(path, text, FILES, GO)
                self.assertEqual(got, expected)
                self.assertEqual(unparsed, [])

    def test_outside_the_subset_is_unparsed_never_a_wrong_edge(self):
        n = 0
        for path, text, expected, outside in CORPUS:
            for extra in outside:
                for where in (extra + text, text + extra):
                    n += 1
                    with self.subTest(path=path, extra=extra):
                        got, unparsed = imports.edges(path, where, FILES, GO)
                        self.assertEqual(got, expected)
                        self.assertTrue(unparsed, "an unknown form must be named")
        self.assertGreaterEqual(n, 10)

    def test_an_ambiguous_module_is_unparsed(self):
        files = imports.Files(["a/util.py", "b/util.py", "c/main.py"])
        self.assertEqual(imports.edges("c/main.py", "import util\n", files),
                         ([], ["ambiguous module util"]))
        # the copy beside the importer wins
        self.assertEqual(imports.edges("a/main.py", "import util\n", files), (["a/util.py"], []))

    def test_what_nothing_reads(self):
        self.assertEqual(imports.edges("a.rb", "require 'x'", FILES)[1],
                         ["no import reader for this language"])
        self.assertEqual(imports.edges("a.py", "def broken(:", FILES), ([], ["does not parse"]))
        self.assertEqual(imports.edges("x/main.go", 'import "example.com/tool/internal/clock"\n',
                                       FILES, {"other": "m"}), ([], ["no go.mod above this file"]))

    def test_the_word_an_importer_must_contain(self):
        self.assertEqual(imports.needle("src/app/retry/budget.py"), "budget")
        self.assertEqual(imports.needle("src/app/retry/__init__.py"), "retry")
        self.assertEqual(imports.needle("web/src/retry/index.ts"), "retry")
        self.assertEqual(imports.needle("internal/clock/clock.go"), "clock")
        self.assertEqual(imports.needle("svc/src/main/java/com/acme/Config.java"), "Config")


if __name__ == "__main__":
    unittest.main()
