"""P0-03: the probe kit's hook and sanitiser, without a model."""

import getpass
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent / "kit"
DUMP = KIT / "plugin" / "hooks" / "dump.py"


def run_dump(event, payload, out=None, home=None):
    env = {k: v for k, v in os.environ.items() if k != "PROBE_OUT"}
    env["HOME"] = str(home or KIT)  # no ~/.janus-probe-out pointer unless a test makes one
    if out:
        env["PROBE_OUT"] = str(out)
    return subprocess.run([sys.executable, str(DUMP), event], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=30, env=env, check=False)


class DumpHookTest(unittest.TestCase):
    def test_inert_without_probe_out(self):
        r = run_dump("PreToolUse", {"tool_name": "Bash"})
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_pointer_file_enables_recording(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as out:
            Path(home, ".janus-probe-out").write_text(out + "\n")
            run_dump("Stop", {"session_id": "s"}, home=home)
            meta = json.loads((Path(out) / "Stop-0.meta.json").read_text())
            self.assertIn("git", meta["tools"])

    def test_env_view_from_bash(self):
        r = subprocess.run([sys.executable, str(DUMP), "--env"], capture_output=True,
                           text=True, timeout=30, check=False)
        self.assertIn("PATH", json.loads(r.stdout)["env_present"])

    def test_records_payload_and_meta(self):
        with tempfile.TemporaryDirectory() as d:
            run_dump("Stop", {"session_id": "s"}, d)
            run_dump("Stop", {"session_id": "s"}, d)
            self.assertTrue((Path(d) / "Stop-1.json").exists())
            meta = json.loads((Path(d) / "Stop-0.meta.json").read_text())
            self.assertFalse(meta["transcript"]["path_given"])

    def test_control_rule_fires_limited_times(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "control.json").write_text(json.dumps([
                {"event": "SubagentStop", "match": {"agent_type": "probe:lean"}, "times": 1,
                 "exit": 2, "stderr": "again"}]))
            p = {"agent_type": "probe:lean"}
            first, second = run_dump("SubagentStop", p, d), run_dump("SubagentStop", p, d)
            other = run_dump("SubagentStop", {"agent_type": "x"}, d)
            self.assertEqual([first.returncode, second.returncode, other.returncode], [2, 0, 0])
            self.assertEqual(first.stderr, "again")

    def test_transcript_tail_keeps_shape_not_content(self):
        with tempfile.TemporaryDirectory() as d:
            t = Path(d) / "t.jsonl"
            t.write_text(json.dumps({"type": "user", "promptSource": "system",
                                     "message": {"role": "user", "content": "secret " * 50}}) + "\n")
            run_dump("UserPromptSubmit", {"transcript_path": str(t)}, d)
            meta = json.loads((Path(d) / "UserPromptSubmit-0.meta.json").read_text())
            row = meta["transcript"]["tail"][0]
            self.assertEqual(row["promptSource"], "system")
            self.assertEqual(row["message"]["content"]["str_len"], 350)
            self.assertLessEqual(len(row["message"]["content"]["head"]), 60)


class SanitiseTest(unittest.TestCase):
    def test_replaces_identity_and_keeps_json(self):
        home = os.path.realpath(os.path.expanduser("~"))
        with tempfile.TemporaryDirectory() as d:
            raw = Path(d) / "run" / "out"
            raw.mkdir(parents=True)
            sid = "d5ac5fea-c372-4aa0-b255-1cc91ad56701"
            (raw / "Stop-0.json").write_text(json.dumps({
                "session_id": sid, "cwd": str(Path(d).resolve() / "run" / "work"),
                "transcript_path": home + "/.claude/projects/-x-y/" + sid + ".jsonl",
                "note": "mail someone@example.com as " + getpass.getuser()}))
            dest = Path(d) / "san"
            subprocess.run([sys.executable, str(KIT / "sanitise.py"), str(raw), str(dest)],
                           check=True, timeout=30)
            out = (dest / "Stop-0.json").read_text()
            data = json.loads(out)
            self.assertEqual(data["cwd"], "/probe/work")
            self.assertNotIn(home, out)
            self.assertNotIn("someone@example.com", out)
            self.assertIn(data["session_id"], data["transcript_path"])
            self.assertNotEqual(data["session_id"], sid)


if __name__ == "__main__":
    unittest.main()
