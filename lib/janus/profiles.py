"""Model profiles (spec 15; P2-09).

`local/profiles/<model>.json`, captured at the first spawn that resolves to the
model (the conductor's at bind, P2-13): price class, prompt-size step,
characters-per-token factor, thresholds, calibration results. A model with no
price gets a stub marked `unpriced`, which the doctor warns about. A role whose
(model, effort) has no passing calibration runs with an "uncalibrated" mark.
"""
import datetime
import os
import re

from janus import compiler, meter, paths, store

AGENTS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                      "agents")
SAFE = re.compile(r"[^a-z0-9._-]")


def path(home, model):
    return home.local("profiles") / (SAFE.sub("-", (model or "unknown").lower())[:64] + ".json")


def role_model(role):
    """(model alias, effort) pinned in the role file's frontmatter."""
    try:
        with open(os.path.join(AGENTS, role + ".md")) as f:
            head = f.read().split("---")[1]
    except (OSError, IndexError):
        return None, None
    fm = dict(l.split(": ", 1) for l in head.strip().splitlines() if ": " in l)
    return fm.get("model"), fm.get("effort")


def capture(home, model, *, now=None):
    """The profile for `model`, created on first use. Never overwritten."""
    resolved = meter.resolve(model) or model
    p = path(home, resolved)
    doc = store.read_json(p) if p.exists() else None
    if doc:
        return doc
    t = meter.prices()
    price = t["models"].get(resolved)
    doc = {"model": resolved, "alias": model, "unpriced": price is None,
           "step": (price or {}).get("step"),
           "chars_per_token": compiler.chars_per_token(resolved),
           "captured_at": (now or datetime.datetime.now(datetime.timezone.utc)).strftime(
               "%Y-%m-%dT%H:%M:%SZ"),
           "calibration": {}}
    p.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(p, store.dumps(doc))
    return doc


def capture_role(home, role):
    model, effort = role_model(role)
    return capture(home, model or "unknown"), effort


def calibrated(profile, role, effort):
    """True only with a passing calibration result for (role, effort)."""
    r = ((profile or {}).get("calibration") or {}).get("%s/%s" % (role, effort or "default"))
    return bool(r and r.get("passed"))


def record_calibration(home, model, role, effort, result):
    """Written by the calibration harness (P2-10)."""
    doc = capture(home, model)
    doc.setdefault("calibration", {})["%s/%s" % (role, effort or "default")] = result
    store.write_text(path(home, doc["model"]), store.dumps(doc))
    return doc


def all_profiles(home):
    d = home.local("profiles")
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else ():
        try:
            out.append(store.read_json(f))
        except (store.StoreError, ValueError):
            continue
    return out
