"""Imports every reader module so each registers itself (order = precedence)."""
from janus.readers import gradle, infra, maven, pkg, tomlr, yamlsub  # noqa: F401
