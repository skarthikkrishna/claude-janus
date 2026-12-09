"""Janus v2: a hook-enforced harness for agent-built software changes."""

import sys

__version__ = "2.0.0-dev"

MIN_PYTHON = (3, 11)

if sys.version_info < MIN_PYTHON:  # pragma: no cover - exercised by tests/run.sh
    raise SystemExit(
        "janus needs Python %d.%d or later; this is %d.%d"
        % (MIN_PYTHON + sys.version_info[:2])
    )
