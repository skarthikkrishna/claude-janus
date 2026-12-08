"""Atomic JSON, JSONL append, schema versions, migration runner (spec 4, 5).

Every JSON document carries "schema": <int>. Code whose schema is lower than
the data's refuses to write ("update the plugin"). Migrations are forward-only
and run under the caller's lock.
"""
import json
import os
import tempfile

from janus import hostos

# Current schema per document kind. Bump with a migration in MIGRATIONS.
SCHEMAS = {
    "workspace": 1,
    "workspace_local": 1,
    "feature": 1,
    "lease": 1,
    "snapshot": 1,
    "checks": 1,
    "rounds": 1,      # P3-04: anchors per challenge scope (delta-only later rounds)
    "challenge": 1,   # P3-04: what a round dropped, auto-ruled, delegated, asked
}

# kind -> {from_version: fn(doc) -> doc at from_version + 1}
MIGRATIONS = {kind: {} for kind in SCHEMAS}


class StoreError(Exception):
    pass


class SchemaTooNew(StoreError):
    def __init__(self, path, kind, found, supported):
        super().__init__("%s: %s schema %s is newer than this janus supports (%s); "
                         "update the plugin" % (path, kind, found, supported))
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
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def write_text(path, text, *, durable=True):
    write_bytes(path, text.encode("utf-8"), durable=durable)


def dumps(doc):
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def schema_of(path, doc):
    v = doc.get("schema") if isinstance(doc, dict) else None
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        raise SchemaMissing("%s: no integer 'schema' field" % path)
    return v


def check_schema(path, kind, doc):
    found, supported = schema_of(path, doc), SCHEMAS[kind]
    if found > supported:
        raise SchemaTooNew(path, kind, found, supported)
    return found


def read_json(path, kind=None, default=None):
    """Read a JSON document. With `kind`, refuse a newer schema; an older one is
    returned as is (run `migrate` under the lock to upgrade it)."""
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
            raise StoreError("short write to %s" % path)
        os.fsync(fd)
    finally:
        os.close(fd)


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
                raise StoreError("%s line %d: %s" % (path, n, e)) from None
    return out


def migrate(path, kind, lock_path, *, migrations=None):
    """Bring the document at `path` to the current schema under `lock_path`.

    Returns the list of versions it stepped through ([] if already current).
    """
    table = MIGRATIONS[kind] if migrations is None else migrations
    with hostos.lock(lock_path):
        doc = read_json(path, kind)
        if doc is None:
            return []
        version, target, steps = schema_of(path, doc), SCHEMAS[kind], []
        while version < target:
            step = table.get(version)
            if step is None:
                raise StoreError("%s: no migration for %s schema %d" % (path, kind, version))
            doc = step(dict(doc))
            version += 1
            doc["schema"] = version
            steps.append(version)
        if steps:
            write_bytes(path, dumps(doc).encode("utf-8"))
        return steps
