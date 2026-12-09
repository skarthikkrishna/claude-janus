# Probe kit

Asks the platform yes/no questions (plan 7, Phase 0) and records the evidence.

- `plugin/` — a plugin named `probe`: a dump hook on every event (`hooks/dump.py`), a `/probe` stub skill, one lean agent (`probe:lean`), a two-step workflow (`probe:two-step`). Inert unless `PROBE_OUT` is set, so it is safe to leave loaded.
- `run.sh <name> <prompt> [claude args]` — a headless run in a throwaway git repo under `$PROBE_ROOT`. Spends tokens; nested runs are covered by the operator's standing consent (spec 21).
- `sanitise.py <raw out> <dest>` — copies a run into the tree with paths, user name, e-mails and UUIDs replaced.
- `control.json` in a run's out directory scripts the hook's replies (block, deny, sleep); see the docstring of `dump.py`.

Each payload is `<Event>-<n>.json` (raw, byte for byte) with `<Event>-<n>.meta.json` beside it (transcript tail shape at hook time, cwd, which environment names were present, timing).

Interactive probes use the same plugin: `PROBE_OUT=<dir> claude --plugin-dir tests/probes/kit/plugin`.
