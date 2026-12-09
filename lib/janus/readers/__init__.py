"""Manifest readers (spec 13.2). Each reader is a pure function of (path, text, ctx)
returning facts `{kind, key, value, reliability}`; anything outside its subset gives
exactly one `unparsed` fact with the reason and nothing else from that file. The
first reader whose `matches(path)` is true reads the file.
"""
import fnmatch
import posixpath


class Reader:
    def __init__(self, name, version, patterns, read):
        self.name, self.version, self.patterns, self.read = name, version, patterns, read

    def matches(self, path):
        base = posixpath.basename(path)
        return any(fnmatch.fnmatchcase(base, p) or fnmatch.fnmatchcase(path, p)
                   for p in self.patterns)


READERS = []


def register(name, version, patterns):
    def deco(fn):
        READERS.append(Reader(name, version, patterns, fn))
        return fn
    return deco


def match(path):
    _load()
    for r in READERS:
        if r.matches(path):
            return r
    return None


def reader_versions():
    _load()
    return {r.name: r.version for r in READERS}


_LOADED = []


def _load():
    if _LOADED:
        return
    _LOADED.append(True)
    from janus.readers import builtin  # noqa: F401  (registers the readers)


def fact(kind, key, value=None, reliability="high"):
    return {"kind": kind, "key": key, "value": value, "reliability": reliability}


def unparsed(path, why):
    return [fact("unparsed", path, why, "none")]


class Unparsed(Exception):
    """Raised inside a reader for anything outside its subset."""
