import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from logstats import main


class CliJsonTest(unittest.TestCase):
    def test_json(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("GET / 200\nbad\n")
        try:
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["--json", f.name]), 0)
            self.assertEqual(json.loads(out.getvalue())["2xx"], 1)
        finally:
            os.unlink(f.name)
