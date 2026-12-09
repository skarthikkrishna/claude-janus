"""The feature ledger (spec 5.3): event envelope, transact(guard), fold, snapshot cache.

transact() is the only way to append. It holds the ledger lock, folds to the
tail, runs the guard, and appends what the guard returns in one fsync'd write.
Only an appender holding the lock may quarantine a torn tail; readers ignore it.
The snapshot cache is an optimisation; deleting it is always safe.
"""
import json
import os
import time
from dataclasses import dataclass
from typing import Any, Callable

from janus import __version__, hostos, store

CACHE_EVERY = 64  # rewrite the snapshot cache after this many newly folded events
_OBSERVERS = []  # fn(ledger, envelopes), called after an append, outside the lock


def observe(fn):
    """Register fn(ledger, envelopes) to run after every append in this process. An
    observer is best effort: what it raises is swallowed, and it never runs under the
    ledger lock (spec 13.5: no fetch inside a ledger transaction)."""
    if fn not in _OBSERVERS:
        _OBSERVERS.append(fn)


class LedgerCorrupt(Exception):
    """A complete line before the tail does not parse, or sequence numbers break."""


@dataclass(frozen=True)
class Fold:
    """How to turn events into state. `name` must change whenever `apply` does,
    so a cached snapshot from an older fold is not reused."""
    name: str
    initial: Callable[[], Any]
    apply: Callable[[Any, dict], Any]


def _count_apply(state, ev):
    state["counts"][ev["ev"]] = state["counts"].get(ev["ev"], 0) + 1
    return state


COUNTS = Fold("counts/1", lambda: {"counts": {}}, _count_apply)


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def event(ev, data=None, *, actor=None):
    """What a guard returns: the envelope is filled in by transact()."""
    if not isinstance(ev, str) or not ev:
        raise ValueError("event name required")
    out = {"ev": ev, "data": dict(data or {})}
    if actor is not None:
        out["actor"] = actor
    return out


@dataclass
class View:
    """A fold result: the folded state and the last sequence number it covers."""
    state: Any
    seq: int


class Ledger:
    def __init__(self, feature_paths, *, fold=COUNTS, session=None, actor="main",
                 operator="local", code=__version__, clock=utc_now):
        self.fp = feature_paths
        self.fold = fold
        self.session, self.actor, self.operator, self.code = session, actor, operator, code
        self.clock = clock

    path = property(lambda s: s.fp.ledger)
    lock_path = property(lambda s: s.fp.ledger_lock)
    cache_path = property(lambda s: s.fp.snapshot_cache)

    # --- reading --------------------------------------------------------

    def _read_bytes(self):
        try:
            with open(self.path, "rb") as f:
                return f.read()
        except FileNotFoundError:
            return b""

    @staticmethod
    def _split(data):
        """(complete lines with their end offsets, tail bytes after the last newline)."""
        lines, start = [], 0
        while True:
            nl = data.find(b"\n", start)
            if nl < 0:
                return lines, data[start:]
            lines.append((data[start:nl], nl + 1))
            start = nl + 1

    def _parse(self, data, *, from_offset=0, prev_seq=0):
        """Events in data[from_offset:]. A complete but unparseable *last* line
        is reported as torn, never raised; one earlier raises LedgerCorrupt."""
        lines, tail = self._split(data[from_offset:])
        events, torn_at = [], None
        for i, (raw, end) in enumerate(lines):
            if not raw.strip():
                continue
            try:
                ev = json.loads(raw)
                if not isinstance(ev, dict) or not isinstance(ev.get("seq"), int):
                    raise ValueError("not an event")
            except ValueError as e:
                if i == len(lines) - 1:
                    torn_at = from_offset + end - len(raw) - 1
                    break
                raise LedgerCorrupt("%s: line at byte %d: %s"
                                    % (self.path, from_offset + end - len(raw) - 1, e)) from None
            if ev["seq"] != prev_seq + 1:
                raise LedgerCorrupt("%s: seq %d follows %d" % (self.path, ev["seq"], prev_seq))
            prev_seq = ev["seq"]
            events.append(ev)
        if torn_at is None and tail:
            torn_at = len(data) - len(tail)
        return events, torn_at

    def events(self):
        """All complete events; a partial or torn tail is ignored."""
        return self._parse(self._read_bytes())[0]

    def _load_cache(self):
        try:
            c = store.read_json(self.cache_path, "snapshot")
        except (store.StoreError, ValueError):
            return None
        if not c or c.get("fold") != self.fold.name:
            return None
        return c

    def _fold(self, data, *, write_cache):
        cache = self._load_cache()
        state, seq, offset = self.fold.initial(), 0, 0
        if cache and 0 < cache["offset"] <= len(data) and data[cache["offset"] - 1:cache["offset"]] == b"\n":
            # the cached prefix must still end at an event with the cached seq
            start = data.rfind(b"\n", 0, cache["offset"] - 1) + 1
            try:
                if json.loads(data[start:cache["offset"] - 1]).get("seq") == cache["seq"]:
                    state, seq, offset = cache["state"], cache["seq"], cache["offset"]
            except ValueError:
                pass
        events, torn_at = self._parse(data, from_offset=offset, prev_seq=seq)
        for ev in events:
            state = self.fold.apply(state, ev)
        if events:
            seq = events[-1]["seq"]
        if write_cache and len(events) >= CACHE_EVERY:
            end = torn_at if torn_at is not None else len(data)
            store.write_json(self.cache_path, "snapshot",
                             {"fold": self.fold.name, "seq": seq, "offset": end,
                              "state": json.loads(json.dumps(state))})
        return View(state, seq), torn_at

    def view(self):
        """Fold without the lock. Never quarantines and never writes the cache."""
        return self._fold(self._read_bytes(), write_cache=False)[0]

    # --- appending ------------------------------------------------------

    def _quarantine(self, data, torn_at):
        torn_dir = self.fp.home.torn_dir
        torn_dir.mkdir(parents=True, exist_ok=True)
        name = "%s-%d-%d.jsonl" % (self.fp.slug, int(time.time()), os.getpid())
        store.write_bytes(torn_dir / name, data[torn_at:])
        with open(self.path, "r+b") as f:
            f.truncate(torn_at)
            f.flush()
            os.fsync(f.fileno())
        return data[:torn_at]

    def transact(self, guard):
        """Run guard(state) under the lock; append the events it returns.

        Returns the appended envelopes ([] if the guard returned nothing). A guard
        that raises appends nothing and the exception propagates.
        """
        self.fp.dir.mkdir(parents=True, exist_ok=True)
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with hostos.lock(self.lock_path):
            data = self._read_bytes()
            view, torn_at = self._fold(data, write_cache=True)
            if torn_at is not None:
                data = self._quarantine(data, torn_at)
            proposed = guard(view.state) or []
            if isinstance(proposed, dict):
                proposed = [proposed]
            out, seq, ts = [], view.seq, self.clock()
            for p in proposed:
                seq += 1
                out.append({"seq": seq, "ts": ts, "ev": p["ev"], "session": self.session,
                            "actor": p.get("actor", self.actor), "operator": self.operator,
                            "code": self.code, "data": p.get("data", {})})
            if out:
                self._append(out)
        for fn in list(_OBSERVERS) if out else ():
            try:
                fn(self, out)
            except Exception:  # noqa: BLE001 - fail-safe: an observer must never break the transaction it watches
                pass
        return out

    def _append(self, envelopes):
        blob = b"".join(
            json.dumps(e, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            + b"\n" for e in envelopes)
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            view = memoryview(blob)
            while view:
                n = os.write(fd, view)
                view = view[n:]
            os.fsync(fd)
        finally:
            os.close(fd)
