"""Probe 0.14: file locking and atomic rename on candidate state-home paths. No model.

    python3 fs_probe.py [dir ...]   (default: ~/.janus-probe, $TMPDIR, /mnt/c/... if present)

Prints one JSON object per directory: filesystem type, whether flock and lockf
exclude a second process, whether racing os.replace calls ever expose a torn
file to a reader, whether O_APPEND writes from 4 processes stay whole lines,
case sensitivity, and fsync time. Test tooling; janus code reaches these only
through hostos.py.
"""
import fcntl
import json
import multiprocessing as mp
import os
import re
import shutil
import sys
import tempfile
import time


def fstype(path):
    best, kind = "", "?"
    with open("/proc/mounts") as f:
        for line in f:
            dev, mnt, typ = line.split()[:3]
            mnt = mnt.replace("\\040", " ")
            if (path == mnt or path.startswith(mnt.rstrip("/") + "/")) and len(mnt) > len(best):
                best, kind = mnt, typ
    return kind


def _lock(kind, fd, flags):
    (fcntl.flock if kind == "flock" else fcntl.lockf)(fd, flags)


def _hold(path, kind, ready, release):
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    _lock(kind, fd, fcntl.LOCK_EX)
    ready.set()
    release.wait(10)


def excludes(path, kind):
    ready, release = mp.Event(), mp.Event()
    p = mp.Process(target=_hold, args=(path, kind, ready, release))
    p.start()
    ready.wait(10)
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        _lock(kind, fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        got = True
    except OSError:
        got = False
    os.close(fd)
    release.set()
    p.join()
    return not got


def _replacer(d, i, n):
    for k in range(n):
        tmp = os.path.join(d, ".tmp-%d-%d" % (i, k))
        with open(tmp, "w") as f:
            f.write(json.dumps({"w": i, "k": k, "pad": "x" * 2000}))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, os.path.join(d, "state.json"))


def replace_atomic(d, writers=4, n=100):
    procs = [mp.Process(target=_replacer, args=(d, i, n)) for i in range(writers)]
    for p in procs:
        p.start()
    torn = reads = 0
    while any(p.is_alive() for p in procs):
        try:
            with open(os.path.join(d, "state.json")) as f:
                json.loads(f.read())
            reads += 1
        except FileNotFoundError:
            pass
        except ValueError:
            torn += 1
    for p in procs:
        p.join()
    return {"reads": reads, "torn": torn}


def _appender(path, i, n):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    for k in range(n):
        os.write(fd, (json.dumps({"w": i, "k": k, "pad": "y" * 300}) + "\n").encode())
    os.close(fd)


def append_clean(d, writers=4, n=1000):
    path = os.path.join(d, "ledger.jsonl")
    procs = [mp.Process(target=_appender, args=(path, i, n)) for i in range(writers)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    good = bad = 0
    with open(path) as f:
        for line in f:
            try:
                json.loads(line)
                good += 1
            except ValueError:
                bad += 1
    return {"lines": good, "bad": bad, "expected": writers * n}


def probe(base):
    base = os.path.realpath(base)
    os.makedirs(base, exist_ok=True)
    d = tempfile.mkdtemp(prefix="fsprobe-", dir=base)
    try:
        with open(os.path.join(d, "Case"), "w"):
            pass
        t = time.time()
        fd = os.open(os.path.join(d, "f"), os.O_WRONLY | os.O_CREAT)
        os.write(fd, b"x")
        os.fsync(fd)
        os.close(fd)
        fsync_ms = round((time.time() - t) * 1000, 2)
        return {"dir": base, "fstype": fstype(d),
                "flock_excludes": excludes(os.path.join(d, "lock1"), "flock"),
                "lockf_excludes": excludes(os.path.join(d, "lock2"), "lockf"),
                "replace": replace_atomic(d), "append": append_clean(d),
                "case_insensitive": os.path.exists(os.path.join(d, "case")),
                "fsync_ms": fsync_ms}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def default_dirs():
    dirs = [os.path.expanduser("~/.janus-probe"), tempfile.gettempdir()]
    users = "/mnt/c/Users"
    if os.path.isdir(users):
        for name in sorted(os.listdir(users)):
            cand = os.path.join(users, name, "AppData", "Local", "Temp")
            if os.access(cand, os.W_OK):
                dirs.append(cand)
                break
    return dirs


def scrub(path):
    path = path.replace(os.path.realpath(os.path.expanduser("~")), "~")
    return re.sub(r"/mnt/c/Users/[^/]+", "/mnt/c/Users/USER", path)


if __name__ == "__main__":
    for d in sys.argv[1:] or default_dirs():
        try:
            r = probe(d)
        except Exception as e:  # report, do not stop
            r = {"dir": d, "error": repr(e)}
        r["dir"] = scrub(r["dir"])
        print(json.dumps(r), flush=True)
    shutil.rmtree(os.path.expanduser("~/.janus-probe"), ignore_errors=True)
