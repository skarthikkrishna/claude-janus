#!/bin/sh
# Test runner (spec 20). PYTHON= picks the interpreter; 3.11 is the floor (D26).
set -u
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(dirname "$here")
py=${PYTHON:-python3}

if ! command -v "$py" >/dev/null 2>&1; then
  echo "run.sh: no interpreter '$py'" >&2
  exit 2
fi
if ! "$py" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "run.sh: Python 3.11 or later required; $py is $("$py" -c 'import sys; print("%d.%d" % sys.version_info[:2])')" >&2
  exit 2
fi

PYTHONPATH="$root/lib:$here${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH
cd "$root" || exit 2
exec "$py" -m unittest discover -s tests -p 'test_*.py' -t . "$@"
