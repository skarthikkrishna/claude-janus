"""Imports every reader module so each registers itself (order = precedence)."""
from janus.readers import gradle, maven, pkg, tomlr, yamlsub  # noqa: F401
