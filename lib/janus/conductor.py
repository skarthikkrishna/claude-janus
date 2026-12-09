"""The conductor (spec 15, D25; P2-13).

- `profile(home)`: the conductor's model profile, created at bind from
  `workspace.json` `conductor` (it is never spawned), with its thresholds:
  rotation advice above 1.5x the rehydrated base (about 60k) after a gap longer
  than the cache lifetime, and the hard threshold (150k for Opus 5.5).
- `drift()`: at the first `Stop` after binding, the transcript's model and the
  payload's `effort.level` (probe 0.12) against `conductor`. One status line, and
  with `enforce: true` a `conductor_drift` park.
- `rotation()`: at `UserPromptSubmit`, the advice (never a park) and the hard
  threshold's `rotation_required`.
"""
import datetime
import json

from janus import meter, profiles, store, workspace

BASE_TOKENS = 40000          # a rehydrated session's base, about 39k (spec 15)
ROTATE_FACTOR = 1.5
HARD = {"default": 150000}
LIFETIME_S = {"5m": 300, "1h": 3600}


def settings(home):
    c = workspace.read(home).get("conductor") or {}
    return {"model": c.get("model", "opus"), "effort": c.get("effort", "medium"),
            "enforce": bool(c.get("enforce", False))}


def profile(home):
    s = settings(home)
    doc = profiles.capture(home, s["model"])
    if "thresholds" not in doc:
        step = doc.get("step")
        hard = HARD["default"]
        rotate = int(BASE_TOKENS * ROTATE_FACTOR)
        if step:  # a model with a price step keeps both thresholds below it
            hard = min(hard, int(step["above_prompt_tokens"] * 0.9))
            rotate = min(rotate, int(step["above_prompt_tokens"] * 0.6))
        doc["thresholds"] = {"rotate_above": rotate, "hard": hard}
        store.write_text(profiles.path(home, doc["model"]), store.dumps(doc))
    return doc


TURNS_PER_TASK = 2  # [estimate] the spawn (or workflow step) and reading its result


def share(home, tasks):
    """15: the conductor's share for a plan-card projection: TURNS_PER_TASK warm turns
    per task plus one cold turn (the card's answer after a pause), at the rehydrated
    base context. The `conductor` argument of meter.projected."""
    return {"context": BASE_TOKENS, "model": settings(home)["model"],
            "turns": [False] + [True] * (TURNS_PER_TASK * tasks)}


def last_row(transcript):
    """(model, usage, timestamp) of the last main-thread assistant row, or None."""
    last = None
    try:
        with open(transcript, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                m = r.get("message") if r.get("type") == "assistant" else None
                if isinstance(m, dict) and m.get("usage") and not r.get("isSidechain"):
                    last = (m.get("model"), m["usage"], r.get("timestamp"))
    except (OSError, TypeError):
        return None
    return last


def drift(home, transcript, effort):
    """None, or the one-line difference between this session and `conductor`."""
    s = settings(home)
    row = last_row(transcript)
    if row is None:
        return None
    want = meter.resolve(s["model"]) or s["model"]
    got = meter.resolve(row[0]) or row[0]
    out = []
    if got != want:
        out.append("model %s (conductor is %s)" % (got, want))
    if effort and s["effort"] and effort != s["effort"]:
        out.append("effort %s (conductor is %s)" % (effort, s["effort"]))
    return "; ".join(out) or None


def _lifetime(u):
    cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
    return "5m" if cc.get("ephemeral_5m_input_tokens") and not cc.get("ephemeral_1h_input_tokens") \
        else "1h"


COMPACTED = ("this session's context was compacted, so part of what it was told is gone: a "
             "new session is safer (open one and type /janus; it rehydrates from the ledger)")


FALLBACK_MIN_BYTES = 20000  # below this a transcript without usage rows is just young


def estimated_context(transcript, chars_per_token):
    """15, the sensor's fallback when no usage row can be read (the transcript format
    changed): the bytes written since the last compaction, over the profile's
    characters-per-token factor. An over-estimate (JSON framing counts), so it errs
    towards rotating early. None when the transcript is small or unreadable."""
    try:
        with open(transcript, "rb") as f:
            data = f.read()
    except (OSError, TypeError):
        return None
    cut = data.rfind(b"compact_boundary")
    tail = data[data.find(b"\n", cut) + 1:] if cut >= 0 else data
    if len(tail) < FALLBACK_MIN_BYTES:
        return None
    return int(len(tail) / max(float(chars_per_token or 4.0), 1.0))


def rotation(home, transcript, *, now=None, compacted=False):
    """(kind, text): kind None, 'advice' or 'hard'. A compaction counts as past the soft
    threshold whatever the context size now reads (7.2)."""
    row = last_row(transcript)
    if row is None:
        prof = profile(home)
        est = estimated_context(transcript, prof.get("chars_per_token"))
        if est is not None and est >= prof["thresholds"]["hard"]:
            return "hard", ("context is about %dk (estimated from the transcript's size: its "
                            "usage rows could not be read), past the hard threshold of %dk: open "
                            "a new session and type /janus" % (est // 1000,
                                                              prof["thresholds"]["hard"] // 1000))
        return ("advice", COMPACTED) if compacted else (None, "")
    _, u, ts = row
    ctx = meter.prompt_tokens(u)
    th = profile(home)["thresholds"]
    if ctx >= th["hard"]:
        return "hard", ("context is %dk, past the hard threshold of %dk: open a new session and "
                        "type /janus (it rehydrates from the ledger)" % (ctx // 1000, th["hard"] // 1000))
    try:
        then = datetime.datetime.fromisoformat((ts or "").replace("Z", "+00:00"))
    except ValueError:
        return ("advice", COMPACTED) if compacted else (None, "")
    now = now or datetime.datetime.now(datetime.timezone.utc)
    gap = (now - then).total_seconds()
    if gap > LIFETIME_S[_lifetime(u)] and ctx > th["rotate_above"]:
        cold = meter.conductor_turn_usd(ctx, warm=False, model=profile(home)["model"],
                                        lifetime=_lifetime(u))
        return "advice", ("the prompt cache has expired and the context is %dk: this turn re-writes "
                          "it (about %.2f USD). Rotating now is cheaper: open a new session and "
                          "type /janus" % (ctx // 1000, cold))
    return ("advice", COMPACTED) if compacted else (None, "")
