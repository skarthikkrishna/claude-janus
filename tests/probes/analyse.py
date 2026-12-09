"""Print a timeline for each probe's sanitised evidence, so report.md's facts can be re-derived.

    python3 analyse.py [evidence-dir ...]   (default: every dir under tests/probes/evidence)

One line per hook firing, in start-time order: offset in seconds, hook run time,
event, short agent id, tool, input and response summaries. Then the last
main-thread context size seen at a Stop hook (input + cache read + cache write
of the newest assistant row in the transcript tail), and the run's final text.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = re.compile(r"^([A-Za-z]+)-(\d+)\.json$")


def short(v, n=70):
    s = v if isinstance(v, str) else json.dumps(v)
    s = s.replace("\n", "\\n")
    return s if len(s) <= n else s[: n - 1] + "…"


def response_summary(r):
    if not isinstance(r, dict):
        return short(r, 50)
    for k in ("stdout", "status", "result", "content"):
        if k in r:
            return f"{k}={short(r[k], 50)}"
    return short(r, 50)


def context(meta):
    for row in reversed((meta or {}).get("transcript", {}).get("tail") or []):
        u = (row.get("message") or {}).get("usage")
        if row.get("type") == "assistant" and u:
            return u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
    return None


def timeline(d):
    rows = []
    for f in d.iterdir():
        m = NAME.match(f.name)
        if not m:
            continue
        p = json.loads(f.read_text())
        mp = f.with_name(f.stem + ".meta.json")
        meta = json.loads(mp.read_text()) if mp.exists() else {}
        rows.append((meta.get("t_start", 0), m.group(1), int(m.group(2)), p, meta))
    rows.sort(key=lambda r: (r[0], r[1], r[2]))
    t0 = rows[0][0] if rows else 0
    print(f"== {d.name}")
    last_ctx = None
    for t, ev, n, p, meta in rows:
        dur = (meta.get("t_end", t) - t) if meta else 0
        aid = (p.get("agent_id") or "")[:6]
        extra = ""
        if ev in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
            extra = "{} {}".format(p.get("tool_name"), short(p.get("tool_input", {}), 60))
            if ev != "PreToolUse":
                extra += " -> " + response_summary(p.get("tool_response", p.get("error")))
        elif ev == "UserPromptSubmit":
            tr = meta.get("transcript", {})
            extra = "{} transcript_exists={}".format(short(p.get("prompt", ""), 50), tr.get("exists"))
        elif ev in ("SubagentStart", "SubagentStop"):
            extra = "{} {}".format(p.get("agent_type"), short(p.get("last_assistant_message", ""), 50))
        elif ev == "Stop":
            last_ctx = context(meta) or last_ctx
            extra = f"ctx={context(meta)}"
        rule = " rule={}".format(meta["rule"]) if meta.get("rule") is not None else ""
        print("  %7.2f %6.2fs %-18s %-6s %s%s" % (t - t0, dur, f"{ev}-{n}", aid, extra, rule))
    res = d / "result.json"
    if res.exists() and res.read_text().strip():
        r = json.loads(res.read_text())
        print("  final_ctx={} cost={} turns={}".format(last_ctx, r.get("total_cost_usd"), r.get("num_turns")))
        print("  result: {}".format(short(r.get("result", ""), 600)))
    print()


def main(args):
    dirs = [Path(a) for a in args] or sorted(p for p in (HERE / "evidence").iterdir() if p.is_dir())
    for d in dirs:
        if any(NAME.match(f.name) for f in d.iterdir()):
            timeline(d)


if __name__ == "__main__":
    main(sys.argv[1:])
