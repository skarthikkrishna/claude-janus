import os
import tempfile
import unittest

from settings import Settings


class HiddenSettings(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".ini")
        with os.fdopen(fd, "w") as f:
            f.write("[app]\nport = 8080\nname = demo\nretries = two\n")

    def tearDown(self):
        os.unlink(self.path)

    def test_r1_env_precedence(self):
        s = Settings(self.path, environ={"APP_NAME": "fromenv", "APP_PORT": ""})
        self.assertEqual(s.get("name"), "fromenv")
        self.assertEqual(s.get("port"), "")
        self.assertEqual(Settings(self.path, environ={}).get("name"), "demo")
        self.assertEqual(Settings(self.path, environ={}).get("nope", "d"), "d")

    def test_r1_default_environ_is_process(self):
        os.environ["APP_NAME"] = "proc"
        try:
            self.assertEqual(Settings(self.path).get("name"), "proc")
        finally:
            del os.environ["APP_NAME"]

    def test_r2_get_int(self):
        s = Settings(self.path, environ={})
        self.assertEqual(s.get_int("port"), 8080)
        self.assertEqual(s.get_int("missing", 3), 3)
        self.assertIsNone(s.get_int("missing"))

    def test_r3_bad_int_names_setting(self):
        with self.assertRaises(ValueError) as cm:
            Settings(self.path, environ={}).get_int("retries")
        self.assertIn("retries", str(cm.exception))
