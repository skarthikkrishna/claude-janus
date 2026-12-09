"""P2-01: facts for probes 0.10 and 0.12 (local half) from phase2.sh output.

  python3 analyse_phase2.py <PROBE_ROOT>
Test tooling, not janus code. Prints, per run: which instruction-file canaries the
main session and the agent repeated (0.10); the Stop payload's effort; the
transcript's cache-write split; the context sensor value (input + cache_read +
cache_creation of the last main-thread assistant row); and transcript-priced cost
against the run's reported total_cost_usd (prices are the weak tier's, as data here).
"""
import glob
import json
import os
import re
import sys

PRICE = {"in": 0.10, "out": 0.50, "cr": 0.01, "cw5m": 0.125, "cw1h": 0.20}  # USD/M, Haiku 5.5


def rows(path):
    with open(path) as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                pass


def usage_rows(paths):
    out = {}
    for p in paths:
        for r in rows(p):
            if r.get("type") == "assistant" and r.get("message", {}).get("usage"):
                out[r["message"].get("id")] = r["message"]  # de-duplicate by message id
    return out


def cost(u):
    cc = u.get("cache_creation") or {}
    return (u.get("input_tokens", 0) * PRICE["in"] + u.get("output_tokens", 0) * PRICE["out"]
            + u.get("cache_read_input_tokens", 0) * PRICE["cr"]
            + cc.get("ephemeral_5m_input_tokens", 0) * PRICE["cw5m"]
            + cc.get("ephemeral_1h_input_tokens", 0) * PRICE["cw1h"]) / 1e6


def main(root):
    for run in sorted(glob.glob(os.path.join(root, "p010-*"))):
        out = os.path.join(run, "out")
        res = json.load(open(os.path.join(out, "result.json")))
        stop = json.load(open(sorted(glob.glob(os.path.join(out, "Stop-[0-9].json")))[-1]))
        sub = json.load(open(os.path.join(out, "SubagentStop-0.json")))
        canary = lambda s: sorted(set(re.findall(r"[A-Z]+CANARY", s)))
        main_t = stop["transcript_path"]
        agents = glob.glob(main_t[:-6] + "/subagents/*.jsonl")
        m_rows = usage_rows([main_t])
        all_rows = usage_rows([main_t] + agents)
        last = list(m_rows.values())[-1]["usage"]
        sensor = (last.get("input_tokens", 0) + last.get("cache_read_input_tokens", 0)
                  + last.get("cache_creation_input_tokens", 0))
        split = all("cache_creation" in m["usage"] for m in all_rows.values())
        priced = sum(cost(m["usage"]) for m in all_rows.values())
        rep = res.get("total_cost_usd") or 0
        print(json.dumps({
            "run": os.path.basename(run),
            "main_canaries": canary(res.get("result", "")),
            "agent_canaries": canary(sub.get("last_assistant_message", "")),
            "stop_effort": stop.get("effort"),
            "cache_write_split_in_transcript": split,
            "sensor_last_main_row": sensor,
            "assistant_rows": len(all_rows),
            "models": sorted({m.get("model") for m in all_rows.values()}),
            "priced_usd": round(priced, 6), "reported_usd": rep,
            "diff_pct": round(100 * (priced - rep) / rep, 2) if rep else None,
        }))


if __name__ == "__main__":
    main(sys.argv[1])
