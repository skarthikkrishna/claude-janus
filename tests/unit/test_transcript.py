"""transcript.py: the one reader of Claude Code transcripts (meter, stop, conductor)."""
import json
import os
import tempfile
import unittest

from janus import stop, transcript


def row(mid, out, *, stop_reason="end_turn", tool=None, side=False, typ="assistant"):
    msg = {"id": mid, "model": "m", "usage": {"input_tokens": 1, "output_tokens": out},
           "stop_reason": stop_reason,
           "content": [{"type": "tool_use", "name": tool}] if tool else []}
    return json.dumps({"type": typ, "message": msg, "isSidechain": side, "timestamp": "t%s" % out})


class Reader(unittest.TestCase):
    def write(self, *lines):
        fd, p = tempfile.mkstemp(suffix=".jsonl")
        self.addCleanup(os.unlink, p)
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(lines) + "\nnot json\n")
        return p

    def test_the_last_row_of_a_streamed_message_counts_everywhere(self):
        p = self.write(row("a", 1, stop_reason=None), row("a", 7), row("b", 2, tool="Bash"))
        self.assertEqual([(m, u["output_tokens"]) for m, _, u, _, _ in transcript.messages(p)],
                         [("a", 7), ("b", 2)])
        spent = stop._spend({"agent_transcript_path": p})   # was the first row: 1, not 7
        self.assertEqual((spent["output"], spent["messages"]), (9, 2))

    def test_a_message_still_streaming_is_left_for_later(self):
        p = self.write(row("a", 1), row("b", 2, stop_reason=None))
        self.assertEqual([m for m, *_ in transcript.messages(p)], ["a"])

    def test_last_tool_and_last_main_row(self):
        p = self.write(row("a", 1, tool="Read"), row("b", 2, tool="SubagentHandback"),
                       row("c", 3, side=True))
        self.assertEqual(transcript.last_tool(p), "SubagentHandback")
        self.assertTrue(stop.handed_back({"agent_transcript_path": p}))
        self.assertEqual(transcript.last_main(p)[2], "t2")              # sidechain skipped

    def test_unreadable_raises(self):
        with self.assertRaises((OSError, TypeError)):
            transcript.messages(None)


if __name__ == "__main__":
    unittest.main()
