import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

from logstats import main

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class HiddenCli(unittest.TestCase):
    def setUp(self):
        fd, self.log = tempfile.mkstemp(suffix=".log")
        with os.fdopen(fd, "w") as f:
            f.write("GET / 200\nGET /a 301\nGET /b 404\nnope\nGET /c 500\nGET /d 201\n")

    def tearDown(self):
        os.unlink(self.log)

    def run_main(self, argv):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main(argv)
        return rc, out.getvalue()

    def test_r1_r2_exact_json(self):
        rc, out = self.run_main(["--json", self.log])
        self.assertEqual(rc, 0)
        self.assertEqual(out, '{"2xx": 2, "3xx": 1, "4xx": 1, "5xx": 1, "skipped": 1}\n')

    def test_r3_text_unchanged(self):
        rc, out = self.run_main([self.log])
        self.assertEqual(out, "2xx 2\n3xx 1\n4xx 1\n5xx 1\nskipped 1\n")

    def test_r1_flag_after_file(self):
        p = subprocess.run([sys.executable, os.path.join(HERE, "logstats.py"), self.log, "--json"],
                           capture_output=True, text=True, check=False)
        self.assertEqual(p.returncode, 0)
        self.assertTrue(p.stdout.startswith('{"2xx": 2'))
