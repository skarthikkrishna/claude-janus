"""P2-13: the conductor. A Sonnet session warns once and does not refuse; with
enforce it parks; a prompt after a gap longer than the cache lifetime at 70k
context gets the rotation suggestion and one at 40k does not; past the hard
threshold, rotation_required; the projected cost includes the conductor."""
import datetime
import json
import tempfile
import unittest
from pathlib import Path

from janus import conductor, meter, paths, store

NOW = datetime.datetime(2026, 12, 8, 12, 0, tzinfo=datetime.timezone.utc)


def transcript(d, model, ctx, minutes_ago, lifetime="1h"):
    p = Path(d, "t.jsonl")
    ts = (NOW - datetime.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    u = {"input_tokens": 2, "output_tokens": 50, "cache_read_input_tokens": ctx - 1002,
         "cache_creation_input_tokens": 1000,
         "cache_creation": {"ephemeral_5m_input_tokens": 1000 if lifetime == "5m" else 0,
                            "ephemeral_1h_input_tokens": 1000 if lifetime == "1h" else 0}}
    p.write_text(json.dumps({"type": "assistant", "timestamp": ts, "message": {
        "id": "m1", "model": model, "usage": u, "stop_reason": "end_turn"}}) + "\n")
    return str(p)


class Conductor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = paths.StateHome(Path(self.tmp.name, "ws"))
        self.ws = {"schema": 1, "repos": [], "conductor": {"model": "opus", "effort": "medium",
                                                          "enforce": False}}
        store.write_json(self.home.workspace_json, "workspace", self.ws)

    def test_profile_at_bind_has_thresholds(self):
        p = conductor.profile(self.home)
        self.assertEqual(p["model"], "claude-opus-5-5")
        self.assertEqual(p["thresholds"], {"rotate_above": 60000, "hard": 150000})

    def test_drift(self):
        t = transcript(self.tmp.name, "claude-sonnet-5-5", 30000, 1)
        self.assertIn("model claude-sonnet-5-5", conductor.drift(self.home, t, "medium"))
        self.assertIn("effort low", conductor.drift(self.home, transcript(
            self.tmp.name, "claude-opus-5-5", 30000, 1), "low"))
        self.assertIsNone(conductor.drift(self.home, transcript(
            self.tmp.name, "claude-opus-5-5", 30000, 1), "medium"))

    def test_rotation_advice_by_cache_state(self):
        kind, text = conductor.rotation(self.home, transcript(self.tmp.name, "claude-opus-5-5",
                                                              70000, 61), now=NOW)
        self.assertEqual(kind, "advice")
        self.assertIn("70k", text)
        self.assertEqual(conductor.rotation(self.home, transcript(
            self.tmp.name, "claude-opus-5-5", 40000, 61), now=NOW)[0], None)
        self.assertEqual(conductor.rotation(self.home, transcript(
            self.tmp.name, "claude-opus-5-5", 70000, 30), now=NOW)[0], None)  # still warm (1h)
        self.assertEqual(conductor.rotation(self.home, transcript(
            self.tmp.name, "claude-opus-5-5", 70000, 6, lifetime="5m"), now=NOW)[0], "advice")
        self.assertEqual(conductor.rotation(self.home, transcript(
            self.tmp.name, "claude-opus-5-5", 151000, 1), now=NOW)[0], "hard")

    def test_projected_cost_includes_the_conductor(self):
        base = meter.projected({"builder": 2}, {"builder": {"mean_usd": 0.01}})
        withc = meter.projected({"builder": 2}, {"builder": {"mean_usd": 0.01}},
                                conductor={"context": 50000, "turns": [True, False]})
        self.assertGreater(withc["usd"], base["usd"] + 0.4)

    def test_unreadable_usage_falls_back_to_the_transcript_size(self):
        p = Path(self.tmp.name) / "changed.jsonl"
        row = json.dumps({"kind": "turn", "payload": {"text": "x" * 1000}}) + "\n"
        p.write_text(row * 50)                                   # 50 kB, no usage rows
        self.assertEqual(conductor.rotation(self.home, str(p), now=NOW)[0], None)
        p.write_text(row * 800)                                  # about 800 kB: past 150k tokens
        kind, text = conductor.rotation(self.home, str(p), now=NOW)
        self.assertEqual(kind, "hard")
        self.assertIn("estimated from the transcript's size", text)
        p.write_text(row * 800 + json.dumps({"type": "system", "subtype": "compact_boundary"})
                     + "\n" + row * 10)                         # compacted since: small again
        self.assertEqual(conductor.rotation(self.home, str(p), now=NOW)[0], None)

    def test_the_plan_cards_share_scales_with_tasks(self):
        two, four = conductor.share(self.home, 2), conductor.share(self.home, 4)
        self.assertEqual((two["turns"].count(False), two["turns"].count(True)), (1, 4))
        self.assertEqual(four["turns"].count(True), 8)
        means = {"builder": {"mean_usd": 0.01}}
        p2 = meter.projected({"builder": 2}, means, conductor=two)["usd"]
        p4 = meter.projected({"builder": 4}, means, conductor=four)["usd"]
        self.assertGreater(p2, 0.02 + 0.3)            # the cold turn alone is about 0.3 USD
        self.assertGreater(p4, p2)


if __name__ == "__main__":
    unittest.main()
