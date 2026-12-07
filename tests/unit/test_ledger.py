"""P1-02: ledger transact, fold, torn tail, snapshot cache, multi-process races."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from janus import ledger, paths
from janus.ledger import Fold, Ledger, event

ORDERS = Fold("orders/1", lambda: {"released": {}},
              lambda s, e: (s["released"].__setitem__(e["data"]["token"], e["data"]["agent"])
                            if e["ev"] == "order_released" else None) or s)

WORKER = r"""
import sys, json
from janus import paths, ledger
home, mode, n, wid = paths.StateHome(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4]
fold = ledger.Fold("orders/1", lambda: {"released": {}},
    lambda s, e: (s["released"].__setitem__(e["data"]["token"], e["data"]["agent"])
                  if e["ev"] == "order_released" else None) or s)
L = ledger.Ledger(home.feature("f"), fold=fold, actor=wid)
won = 0
for i in range(n):
    if mode == "race":
        def guard(state):
            if "tok" in state["released"]:
                return None
            return ledger.event("order_released", {"token": "tok", "agent": wid})
    else:
        def guard(state, i=i):
            return ledger.event("tick", {"w": wid, "i": i})
    won += len(L.transact(guard))
print(won)
"""

READER = r"""
import sys, time
from janus import paths, ledger
L = ledger.Ledger(paths.StateHome(sys.argv[1]).feature("f"))
end, reads = time.time() + float(sys.argv[2]), 0
while time.time() < end:
    L.view(); L.events(); reads += 1
print(reads)
"""


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.home = paths.StateHome(self._d.name).ensure()
        self.fp = self.home.feature("f")

    def tearDown(self):
        self._d.cleanup()

    def env(self):
        return {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}

    def test_envelope_and_sequence(self):
        L = Ledger(self.fp, session="s1", actor="main", clock=lambda: "T")
        out = L.transact(lambda s: [event("bound"), event("intake_recorded", {"text": "x"})])
        self.assertEqual([e["seq"] for e in out], [1, 2])
        e = L.events()[1]
        self.assertEqual(e, {"seq": 2, "ts": "T", "ev": "intake_recorded", "session": "s1",
                             "actor": "main", "operator": "local", "code": L.code,
                             "data": {"text": "x"}})
        self.assertEqual(L.view().state, {"counts": {"bound": 1, "intake_recorded": 1}})

    def test_failing_guard_appends_nothing(self):
        L = Ledger(self.fp)
        L.transact(lambda s: event("bound"))

        def bad(state):
            raise RuntimeError("refused")
        with self.assertRaises(RuntimeError):
            L.transact(bad)
        self.assertEqual(L.transact(lambda s: None), [])
        self.assertEqual(len(L.events()), 1)

    def test_torn_tail_ignored_by_readers_quarantined_by_appender(self):
        L = Ledger(self.fp)
        L.transact(lambda s: event("bound"))
        with open(L.path, "ab") as f:
            f.write(b'{"seq": 2, "ev": "ha')
        self.assertEqual(len(L.events()), 1)
        L.view()
        self.assertFalse(self.home.local("torn").exists())
        out = L.transact(lambda s: event("detached"))
        self.assertEqual(out[0]["seq"], 2)
        self.assertEqual([e["ev"] for e in L.events()], ["bound", "detached"])
        torn = list(self.home.local("torn").iterdir())
        self.assertEqual(len(torn), 1)
        self.assertEqual(torn[0].read_bytes(), b'{"seq": 2, "ev": "ha')

    def test_unparseable_complete_last_line_is_torn(self):
        L = Ledger(self.fp)
        L.transact(lambda s: event("bound"))
        with open(L.path, "ab") as f:
            f.write(b"garbage\n")
        self.assertEqual(len(L.events()), 1)
        L.transact(lambda s: event("detached"))
        self.assertEqual([e["seq"] for e in L.events()], [1, 2])

    def test_corruption_before_tail_raises(self):
        L = Ledger(self.fp)
        L.transact(lambda s: event("bound"))
        with open(L.path, "ab") as f:
            f.write(b"garbage\n")
        L2 = Ledger(self.fp)
        with open(L.path, "ab") as f:
            f.write(json.dumps({"seq": 3, "ev": "x"}).encode() + b"\n")
        with self.assertRaises(ledger.LedgerCorrupt):
            L2.events()

    def test_snapshot_cache_used_and_safe_to_delete(self):
        L = Ledger(self.fp)
        for _ in range(ledger.CACHE_EVERY + 6):
            L.transact(lambda s: event("tick"))
        cached = json.loads(L.cache_path.read_text())
        self.assertEqual(cached["seq"], ledger.CACHE_EVERY)  # written once 64 were folded
        want = {"counts": {"tick": ledger.CACHE_EVERY + 6}}
        self.assertEqual(L.view().state, want)
        cached["state"]["counts"]["tick"] = 1000  # prove the cache is what view() starts from
        L.cache_path.write_text(json.dumps(cached))
        self.assertEqual(L.view().state, {"counts": {"tick": 1006}})
        L.cache_path.unlink()
        self.assertEqual(L.view().state, want)

    def test_stale_cache_from_other_fold_or_rewritten_ledger_ignored(self):
        L = Ledger(self.fp)
        for _ in range(ledger.CACHE_EVERY + 1):
            L.transact(lambda s: event("tick"))
        L.transact(lambda s: event("tick"))
        self.assertTrue(L.cache_path.exists())
        L.path.write_bytes(b"")  # ledger replaced under the cache
        self.assertEqual(L.view().state, {"counts": {}})
        self.assertEqual(Ledger(self.fp, fold=ORDERS).view().state, {"released": {}})

    def test_eight_writers_race_to_release_one_order(self):
        procs = [subprocess.Popen([sys.executable, "-c", WORKER, str(self.home.path), "race",
                                   "5", "w%d" % i], env=self.env(), stdout=subprocess.PIPE,
                                  text=True) for i in range(8)]
        wins = [int(p.communicate(timeout=120)[0]) for p in procs]
        self.assertEqual(sum(wins), 1)
        evs = Ledger(self.fp).events()
        self.assertEqual([e["ev"] for e in evs], ["order_released"])

    def test_four_thousand_appends_lose_none_with_a_reader_running(self):
        reader = subprocess.Popen([sys.executable, "-c", READER, str(self.home.path), "4"],
                                  env=self.env(), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        procs = [subprocess.Popen([sys.executable, "-c", WORKER, str(self.home.path), "tick",
                                   "500", "w%d" % i], env=self.env(), stdout=subprocess.PIPE,
                                  text=True) for i in range(8)]
        self.assertEqual(sum(int(p.communicate(timeout=300)[0]) for p in procs), 4000)
        out, err = reader.communicate(timeout=60)
        self.assertEqual(reader.returncode, 0, err)
        self.assertGreater(int(out), 0)
        evs = Ledger(self.fp).events()
        self.assertEqual([e["seq"] for e in evs], list(range(1, 4001)))
        self.assertEqual(len({(e["data"]["w"], e["data"]["i"]) for e in evs}), 4000)
        self.assertFalse(self.home.local("torn").exists())


if __name__ == "__main__":
    unittest.main()
