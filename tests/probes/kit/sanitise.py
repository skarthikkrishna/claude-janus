"""Copy a probe run's output into the tree with machine and person details removed.

    python3 sanitise.py <raw out dir> <dest dir>

Replaces: the run directory, the home directory, the user name, the Claude
projects directory, scratchpad paths, e-mail addresses, and UUIDs (mapped to
stable placeholders so cross-file references survive). Refuses to finish if
the home directory, user name or an e-mail address is still present.
"""
import getpass
import json
import os
import re
import shutil
import sys

UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SCRATCH = re.compile(r"/tmp/claude-\d+/[^\"\s<>'\\]*")
ALLOWED_EMAILS = {"probe@example.invalid", "noreply@anthropic.com"}


class Sanitiser:
    def __init__(self, run_dir):
        self.run_dir = os.path.realpath(run_dir)
        self.home = os.path.realpath(os.path.expanduser("~"))
        self.user = getpass.getuser()
        self.uuids = {}

    def uuid(self, m):
        return self.uuids.setdefault(m.group(0), "00000000-0000-4000-8000-%012d" % (len(self.uuids) + 1))

    def text(self, s):
        s = s.replace(self.run_dir + "/work", "/probe/work")
        s = s.replace(self.run_dir + "/out", "/probe/out")
        s = s.replace(self.run_dir, "/probe")
        s = re.sub(re.escape(self.home) + r"/\.claude/projects/[^/\"\s]+", "/home/USER/.claude/projects/PROJECT", s)
        s = SCRATCH.sub("/tmp/SCRATCH", s)
        s = s.replace(self.home, "/home/USER")
        s = re.sub(r"\b%s\b" % re.escape(self.user), "USER", s)
        s = EMAIL.sub(lambda m: m.group(0) if m.group(0) in ALLOWED_EMAILS else "user@example.invalid", s)
        return UUID.sub(self.uuid, s)

    def check(self, s, name):
        bad = [w for w in (self.home, "/" + self.user + "/") if w in s]
        bad += [e for e in EMAIL.findall(s) if e not in ALLOWED_EMAILS and e != "user@example.invalid"]
        if bad:
            raise SystemExit("sanitise: %s still holds %r" % (name, bad[:3]))


def main(src, dest):
    src = os.path.realpath(src)
    san = Sanitiser(os.path.dirname(src))
    if os.path.exists(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    for name in sorted(os.listdir(src)):
        if name.startswith("."):
            continue
        path = os.path.join(src, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            out = san.text(f.read())
        san.check(out, name)
        if name.endswith(".json") and out.strip():
            try:
                json.loads(out)
            except ValueError as e:
                raise SystemExit("sanitise: %s no longer parses: %s" % (name, e))
        with open(os.path.join(dest, name), "w", encoding="utf-8") as f:
            f.write(out)
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
