import os
import tempfile
import unittest

from settings import Settings


class SettingsTest(unittest.TestCase):
    def test_file_value(self):
        fd, path = tempfile.mkstemp(suffix=".ini")
        with os.fdopen(fd, "w") as f:
            f.write("[app]\nport = 8080\n")
        try:
            self.assertEqual(Settings(path).get("port"), "8080")
            self.assertIsNone(Settings(path).get("missing"))
        finally:
            os.unlink(path)
