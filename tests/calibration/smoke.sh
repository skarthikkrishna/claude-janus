#!/bin/sh
# Calibration smoke (P2-11): one live builder task and one live judge diff on the
# economy tier, about 0.01 USD. Spends tokens under the standing consent for nested
# runs (spec 21). Exit 0 when both pass.
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
root=${CALIB_ROOT:-$HOME/.janus-calib/smoke}
model=${CALIB_MODEL:-claude-haiku-5-5}
python3 "$here/harness.py" run --role builder --only py-02-paginate --model "$model" \
  --root "$root" --cap-usd 0.5 --out "$root-builder.json" >/dev/null
python3 "$here/harness.py" run --role judge --only py-02-paginate-bad --model "$model" \
  --root "$root" --cap-usd 0.5 --out "$root-judge.json" >/dev/null
python3 - "$root-builder.json" "$root-judge.json" <<'PY'
import json, sys
ok = all(json.load(open(f))["summary"]["passed"] == 1 for f in sys.argv[1:])
print("PASS" if ok else "FAIL: see " + " ".join(sys.argv[1:]))
sys.exit(0 if ok else 1)
PY
