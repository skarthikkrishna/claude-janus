import os
import tempfile
import unittest

from settings import Settings


class EnvTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".ini")
        with os.fdopen(fd, "w") as f:
            f.write("[app]\nport = 8080\n")

    def tearDown(self):
        os.unlink(self.path)

    def test_env_wins(self):
        s = Settings(self.path, environ={"APP_PORT": "9000"})
        self.assertEqual(s.get("port"), "9000")

    def test_file_when_no_env(self):
        self.assertEqual(Settings(self.path, environ={}).get("port"), "8080")
