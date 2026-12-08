"""Summarise an access log: requests per status class.

Usage: python3 logstats.py [--json] LOGFILE
Each line is "<method> <path> <status>"; malformed lines are counted as skipped.
"""
import argparse
import json
import sys


def summarise(lines):
    counts = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "skipped": 0}
    for line in lines:
        parts = line.split()
        if len(parts) != 3 or not parts[2].isdigit() or not 200 <= int(parts[2]) <= 599:
            counts["skipped"] += 1
            continue
        counts[parts[2][0] + "xx"] += 1
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(description="Summarise an access log.")
    ap.add_argument("logfile")
    ap.add_argument("--json", action="store_true", help="print one JSON object")
    args = ap.parse_args(argv)
    with open(args.logfile) as f:
        counts = summarise(f)
    if args.json:
        print(json.dumps(counts, sort_keys=True))
        return 0
    for key in ("2xx", "3xx", "4xx", "5xx", "skipped"):
        print("%s %d" % (key, counts[key]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
