# Janus v2: build progress log (continuation after the handoff)

Started 2026-12-08 by a session running on the development machine, continuing from `docs/v2/handoff.md` (P1-20 done, `14d834c`).
The operator's instruction for this session: build from P1-21 through Phase 7, test and vet everything, delegate implementation and review to sub-agents. This supersedes "ask before each task"; the operator is still asked before a phase plan is locked and for anything needing their judgment or hands.

Per task: an implementer sub-agent builds it with its proof; a fresh reviewer sub-agent reads the code (not the implementer's summary); fixes; full suite; commit `P<n>-<nn>: ...`; this log updated.

## Operator decisions in this session (2026-12-08)

- Build through Phase 6, then stop. Phase 7 is the operator's, later.
- Each phase runs in its own project thread (and any oversized task in its own thread). This thread finishes Phase 1 only.
- P1-24 live run: a real git repository cloned locally and isolated locally (local bare remote, nothing real can move).
- Sitting S3 (P2-10, P3-08 seeded sets) and P4-02 (edge expectation): no operator review. Instead an adversarial agent reviews them against what the plan and spec expect. If that review fails, stop and talk to the operator about what failed.

## Log

| Task | Commit | Suite | Notes |
|---|---|---|---|
| baseline | `14d834c` | 292 OK (py 3.14, Claude Code 2.1.339) | |
| P1-21 | `ae80f2f` | 340 OK on 3.14 and 3.11; smoke PASS | two review rounds, 12 must-fix items fixed; also fixed a pre-existing 3.11 break (posix_spawn setsid) in hostos.detach. Python 3.11 for testing: `uv python install 3.11`, then `PYTHON=$(uv python find 3.11) tests/run.sh` |
| P1-22 | `181b05f` | 377 OK on 3.14 and 3.11; smoke PASS | review found a newline smuggling hole in the read-only verb allowlist and `--rebaseline` open to the model; both fixed with a single strict parser. Not capturable headless: AskUserQuestion answer payloads, desktop Notification |

## Resume here

P1-24 next (live run on a locally isolated clone of a real repo).
