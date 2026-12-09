"""D27: the platform seam holds. No fcntl, msvcrt, signal, process-group call
or device path outside hostos.py; subprocess only in hostos, gitx, checks."""
import re
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "lib" / "janus"

SEAM_ONLY = re.compile(
    r"\bimport\s+(fcntl|msvcrt|signal)\b|\bfrom\s+(fcntl|msvcrt|signal)\b"
    r"|\b(killpg|setsid|setpgid|getpgid|setpgrp|start_new_session)\b"
    r"|['\"]/dev/|\bos\.devnull\b")
SUBPROCESS = re.compile(r"\bimport\s+subprocess\b|\bfrom\s+subprocess\b")
SUBPROCESS_OK = {"hostos.py", "gitx.py", "checks.py"}


def sources():
    return sorted(p for p in LIB.rglob("*.py"))


class SeamTest(unittest.TestCase):
    def test_platform_calls_only_in_hostos(self):
        bad = [f"{p.relative_to(LIB)}:{n}: {line.strip()}"
               for p in sources() if p.name != "hostos.py"
               for n, line in enumerate(p.read_text().splitlines(), 1)
               if SEAM_ONLY.search(line)]
        self.assertEqual(bad, [])

    def test_subprocess_only_where_allowed(self):
        bad = [str(p.relative_to(LIB)) for p in sources()
               if p.name not in SUBPROCESS_OK and SUBPROCESS.search(p.read_text())]
        self.assertEqual(bad, [])

    def test_grep_catches_a_violation(self):
        self.assertTrue(SEAM_ONLY.search("import fcntl"))
        self.assertTrue(SEAM_ONLY.search("os.killpg(pid, 9)"))
        self.assertTrue(SEAM_ONLY.search("open('/dev/tty')"))


if __name__ == "__main__":
    unittest.main()
