"""P2-08: the meter. Unit on recorded transcripts (an Opus main session with a Haiku
agent, and an all-Haiku one, Claude Code 2.1.339): within 5% of each session's
reported cost (direct route). De-duplication, the role ceiling, the price step,
month roll-up, the 80% and 100% gates, projected cost, doctor checks."""
import datetime
import json
import tempfile
import unittest
from pathlib import Path

from janus import doctor, meter, paths, store

FIX = Path(__file__).resolve().parent.parent / "fixtures" / "meter"
NOW = datetime.datetime(2026, 12, 8, 9, 0, tzinfo=datetime.timezone.utc)


class Home(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = paths.StateHome(self.tmp.name)

    def ingest(self, f, **kw):
        kw.setdefault("role", "main")
        return meter.ingest(self.home, f, feature="fix", session="s1", now=NOW, **kw)


class Reported(Home):
    def test_within_five_percent_of_reported_cost(self):
        for run in ("p208-meter", "p010-keep"):
            with self.subTest(run=run):
                self.setUp()
                got = sum(self.ingest(f, role=r)["usd"] for f, r in (
                    (FIX / ("%s.main.jsonl" % run), "main"),
                    (FIX / ("%s.agent.jsonl" % run), "builder")))
                want = json.loads((FIX / ("%s.result.json" % run)).read_text())["reported_total_cost_usd"]
                self.assertLess(abs(got - want) / want, 0.05, (run, got, want))
                self.assertAlmostEqual(meter.month_total(self.home, "2026-12"), got, places=6)

    def test_ingest_twice_counts_once(self):
        f = FIX / "p208-meter.main.jsonl"
        first = self.ingest(f)
        again = self.ingest(f)
        self.assertGreater(first["messages"], 0)
        self.assertEqual((again["messages"], again["usd"]), (0, 0.0))


class Rules(Home):
    def test_unreadable_is_charged_the_ceiling_once(self):
        a = self.ingest(None, role="builder", agent="ag1")
        b = self.ingest(None, role="builder", agent="ag1")
        self.assertEqual(a["usd"], meter.prices()["role_ceiling_usd"]["builder"])
        self.assertTrue(a["unreadable"])
        self.assertEqual(b["usd"], 0.0)

    def test_price_step_and_unpriced(self):
        u = {"input_tokens": 120000, "output_tokens": 1000}
        usd, flags = meter.cost("claude-haiku-5-5", u)
        self.assertTrue(flags["over_step"])
        self.assertAlmostEqual(usd, (120000 * 0.10 + 1000 * 0.50) * 5 / 1e6)
        usd, flags = meter.cost("mystery-model", u)
        self.assertTrue(flags["unpriced"])
        self.assertAlmostEqual(usd, (120000 * 4 + 1000 * 20) / 1e6)  # the dearest model
        # a split that does not add up: the remainder at the 1-hour price
        usd, _ = meter.cost("opus", {"cache_creation_input_tokens": 100, "cache_creation": {}})
        self.assertAlmostEqual(usd, 100 * 8 / 1e6)
        # no split: writes at the 1-hour price
        usd, _ = meter.cost("opus", {"cache_creation_input_tokens": 1_000_000})
        self.assertAlmostEqual(usd, 8.0)

    def test_gates(self):
        store.write_json(self.home.workspace_json, "workspace",
                         {"schema": 1, "repos": [], "budget": {"monthly_usd": 10, "share": 0.5}})
        self.assertIsNone(meter.gate(self.home, "2026-12"))
        mp = self.home.meter_month("2026-12")
        mp.parent.mkdir(parents=True)
        store.append_jsonl(mp, {"id": "x", "usd": 4.1})
        self.assertEqual(meter.gate(self.home, "2026-12"), "budget_80")
        store.append_jsonl(mp, {"id": "y", "usd": 1.0})
        self.assertEqual(meter.gate(self.home, "2026-12"), "budget_100")

    def test_role_means_are_per_agent_run(self):
        mp = self.home.meter_month(meter.month_of())
        mp.parent.mkdir(parents=True, exist_ok=True)
        for agent, usd in (("a1", 0.01), ("a1", 0.02), ("a2", 0.05)):
            store.append_jsonl(mp, {"id": "%s%s" % (agent, usd), "role": "builder", "session": "s",
                                    "agent": agent, "usd": usd})
        store.append_jsonl(mp, {"id": "m", "role": "main", "session": "s", "agent": None, "usd": 9})
        means = meter.role_means(self.home)
        self.assertEqual(sorted(means), ["builder"])
        self.assertAlmostEqual(means["builder"]["mean_usd"], 0.04)
        self.assertEqual(means["builder"]["runs"], 2)
        p = meter.projected({"builder": 3, "judge": 3}, means)
        self.assertEqual((p["usd"], p["unknown"]), (0.12, ["judge"]))

    def test_projected_includes_the_conductor(self):
        p = meter.projected({"builder": 4, "judge": 4, "planner": 1},
                            {"builder": {"mean_usd": 0.01}, "judge": {"mean_usd": 0.005}},
                            conductor={"context": 50000, "turns": [True, True, False]})
        warm = 50000 * 0.20 / 1e6 + 1000 * 20 / 1e6
        cold = 50000 * 8 / 1e6 + 1000 * 20 / 1e6
        self.assertAlmostEqual(p["usd"], round(0.04 + 0.02 + 2 * warm + cold, 4))
        self.assertEqual(p["unknown"], ["planner"])


class Doctor(unittest.TestCase):
    def test_prices_and_transcript_checks(self):
        ok, _ = meter.check_prices(today=datetime.date(2026, 12, 9))
        self.assertTrue(ok)
        ok, text = meter.check_prices(today=datetime.date(2027, 3, 1))
        self.assertFalse(ok)
        self.assertIn("days ago", text)
        self.assertFalse(meter.check_prices("claude-mystery-9")[0])
        self.assertTrue(meter.check_transcript(FIX / "p208-meter.main.jsonl")[0])
        with tempfile.TemporaryDirectory() as d:
            broken = Path(d, "t.jsonl")
            broken.write_text(json.dumps({"type": "assistant", "message": {
                "id": "m", "model": "claude-opus-5-5", "usage": {"output_tokens": 3}}}) + "\n")
            ok, text = meter.check_transcript(broken)
            self.assertFalse(ok)
            self.assertIn("input_tokens", text)

    def test_doctor_reads_the_last_metered_transcript(self):
        with tempfile.TemporaryDirectory() as d:
            pd = Path(d, "claude", "plugins", "data", "janus-x")
            (pd / "transcripts").mkdir(parents=True)
            (pd / "transcripts" / "s1.txt").write_text(str(FIX / "p208-meter.main.jsonl"))
            env = {"CLAUDE_CONFIG_DIR": str(Path(d, "claude"))}
            self.assertEqual(doctor.check_transcript_schema(env)[0], doctor.OK)
            self.assertEqual(doctor.check_prices(env)[0], doctor.OK)


if __name__ == "__main__":
    unittest.main()
