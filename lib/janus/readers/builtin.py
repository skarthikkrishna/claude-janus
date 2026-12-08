"""Imports every reader module so each registers itself (order = precedence)."""
from janus.readers import maven, pkg, tomlr  # noqa: F401
