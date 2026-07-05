# tests/ — the mechanical baseline

Deterministic validation of the janus hooks and scripts. No model involved:
these drive the real hooks with synthetic tool calls and simulated operator
keystrokes against a scratch repo in /tmp.

| Script | What it proves |
|--------|----------------|
| `rehearsal.sh` | Full pipeline e2e: init → requirements → design → build → handoff boundary → verify → rework → loosening → ship. The baseline — run after ANY hook/script change. |
| `smoke-gate-integrity.sh` | gate-check false-positive/deny matrix + sign-off idempotence (unit-level, fast). |
| `smoke-boundary-signals.sh` | advance/nudge/session-start staleness signals, handoff-pending lifecycle, timestamp cross-check. |

Run all: `for t in tests/*.sh; do sh "$t" || echo "^^ $t FAILED"; done`

Discipline: a change to `hooks/scripts/*` or `skills/init/scripts/*` updates
the affected checks IN THE SAME COMMIT — the baseline is only a baseline if
it moves with the code. Fixtures stay generic (no scenario names).
