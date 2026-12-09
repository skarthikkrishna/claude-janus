"""Atomic JSON, JSONL append and schema versions (spec 4, 5).

Every JSON document carries "schema": <int>. Code whose schema is lower than
the data's refuses to write ("update the plugin").
"""
import hashlib
import json
import os
import tempfile

from janus import hostos

# Current schema per document kind. The first bump brings a migration step with it.
SCHEMAS = {
    "workspace": 1,
    "workspace_local": 1,
    "feature": 1,
    "lease": 1,
    "snapshot": 1,
    "checks": 1,
    "rounds": 1,      # P3-04: anchors per challenge scope (delta-only later rounds)
    "challenge": 1,   # P3-04: what a round dropped, auto-ruled, delegated, asked
    "owners": 1,      # 23.1: the ownership map of one repo
    "trace": 1,       # 23.6: a feature's traceability table
}

class StoreError(Exception):
    pass


class SchemaTooNew(StoreError):
    def __init__(self, path, kind, found, supported):
        super().__init__(f"{path}: {kind} schema {found} is newer than this janus supports ({supported}); "
                         "update the plugin")
        self.found, self.supported = found, supported


class SchemaMissing(StoreError):
    pass


def _tmp_in(dirname, suffix):
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=suffix, dir=dirname)
    return fd, tmp


def write_bytes(path, data, *, durable=True):
    """Write atomically: temp file in the same directory, rename. durable=True also
    fsyncs the file and its directory; heartbeats and caches pass False."""
    path = os.fspath(path)
    dirname = os.path.dirname(os.path.abspath(path))
    os.makedirs(dirname, exist_ok=True)
    fd, tmp = _tmp_in(dirname, ".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            if durable:
                f.flush()
                os.fsync(f.fileno())
        if durable:
            hostos.atomic_replace(tmp, path)
        else:
            os.replace(tmp, path)
    except BaseException:  # noqa: BLE001 - fail-safe: remove the temp file, then re-raise
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def write_text(path, text, *, durable=True):
    write_bytes(path, text.encode("utf-8"), durable=durable)


def sha(text):
    """SHA-256 of a text, as hex: the hash of a card, a message, an ingested draft."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_sha(path):
    """SHA-256 of a file's bytes, or None if it cannot be read."""
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def dumps(doc):
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def schema_of(path, doc):
    v = doc.get("schema") if isinstance(doc, dict) else None
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        raise SchemaMissing(f"{path}: no integer 'schema' field")
    return v


def check_schema(path, kind, doc):
    found, supported = schema_of(path, doc), SCHEMAS[kind]
    if found > supported:
        raise SchemaTooNew(path, kind, found, supported)
    return found


def read_json(path, kind=None, default=None):
    """Read a JSON document. With `kind`, refuse a newer schema; an older one is
    returned as is."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return default
    if kind is not None:
        check_schema(path, kind, doc)
    return doc


def write_json(path, kind, doc):
    """Write a document of `kind` at the current schema, refusing to overwrite
    data written by newer code."""
    if not isinstance(doc, dict):
        raise StoreError("document must be an object")
    existing = read_json(path)
    if existing is not None:
        check_schema(path, kind, existing)
    doc = dict(doc, schema=SCHEMAS[kind])
    write_bytes(path, dumps(doc).encode("utf-8"))
    return doc


def append_jsonl(path, obj):
    """Append one line and fsync. The caller holds whatever lock orders appends;
    a torn tail is the ledger's business (spec 5.3), not this function's."""
    line = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    if "\n" in line:
        raise StoreError("record serialises across lines")
    os.makedirs(os.path.dirname(os.path.abspath(os.fspath(path))), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        data = (line + "\n").encode("utf-8")
        written = os.write(fd, data)
        if written != len(data):
            raise StoreError(f"short write to {path}")
        os.fsync(fd)
    finally:
        os.close(fd)


def count_in_turn(path, turn, key, *, cap=None):
    """A counter that starts again with each operator turn (prompt id), kept in a small
    JSON file under its own lock. Adds one to `key` and returns the new count; with
    `cap`, returns None instead once the count has reached it (nothing is added)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with hostos.lock(path.with_suffix(".lock"), timeout=5):
        try:
            doc = json.loads(path.read_text())
        except (OSError, ValueError):
            doc = {}
        if doc.get("turn") != (turn or ""):
            doc = {"turn": turn or "", "counts": {}}
        n = doc["counts"].get(key, 0)
        if cap is not None and n >= cap:
            return None
        doc["counts"][key] = n + 1
        write_text(path, json.dumps(doc), durable=False)
        return n + 1


def read_jsonl(path):
    """Complete lines only: a partial last line (no newline) is ignored, and an
    unparseable complete line raises."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return []
    out = []
    lines = data.split(b"\n")
    for n, raw in enumerate(lines[:-1], 1):  # lines[-1] is '' or a partial tail
        if raw.strip():
            try:
                out.append(json.loads(raw))
            except ValueError as e:
                raise StoreError(f"{path} line {n}: {e}") from None
    return out
