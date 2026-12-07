"""P0-02: the scaffold is consistent and the CLI starts."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import janus

ROOT = Path(__file__).resolve().parents[2]


class ScaffoldTest(unittest.TestCase):
    def test_version_matches_manifest(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual(manifest["name"], "janus")
        self.assertEqual(manifest["version"], janus.__version__)

    def test_cli_version_prints(self):
        out = subprocess.run(
            [str(ROOT / "bin" / "janus"), "--version"],
            capture_output=True, text=True, timeout=30,
            env={**os.environ, "PYTHON": sys.executable},
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "janus " + janus.__version__)

    def test_cli_through_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            link = Path(d) / "janus"
            link.symlink_to(ROOT / "bin" / "janus")
            out = subprocess.run(
                [str(link), "--version"], capture_output=True, text=True, timeout=30,
                env={**os.environ, "PYTHON": sys.executable},
            )
            self.assertEqual(out.returncode, 0, out.stderr)

    def test_hooks_json_is_empty_and_valid(self):
        data = json.loads((ROOT / "hooks" / "hooks.json").read_text())
        self.assertEqual(data, {"hooks": {}})

    def test_no_v1_tree(self):
        for gone in ("skills", "hooks/scripts", "cards", "bootstrap.sh"):
            self.assertFalse((ROOT / gone).exists(), gone)

    def test_run_sh_refuses_old_python(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "python-old"
            fake.write_text("#!/bin/sh\n"
                            "case \"$*\" in *print*) echo 3.10 ;; esac\n"
                            "exit 1\n")
            fake.chmod(0o755)
            out = subprocess.run(
                ["sh", str(ROOT / "tests" / "run.sh")], capture_output=True, text=True,
                timeout=30, env={**os.environ, "PYTHON": str(fake)},
            )
            self.assertEqual(out.returncode, 2)
            self.assertIn("3.11", out.stderr)


if __name__ == "__main__":
    unittest.main()
