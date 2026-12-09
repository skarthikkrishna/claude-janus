# Calibration sets (plan 4.10; P2-10, P2-11, P3-08)

Seeded sets per role, run per (role, model, effort) by `harness.py`.

| Set | Items | Pass mark | Run in |
|---|---|---|---|
| `builder/` | 10 tasks on synthetic repos: 4 Python, 4 JavaScript (`node --test`), 2 Gradle (Java 21, no test framework so the build runs offline) | 8 of 10 (plan Phase 2 exit) | P2-11 |
| `judge/set.json` | 20 diffs from the builder repos: 8 reference solutions, 2 partial solutions whose missing requirements are listed as out of scope, 10 with one seeded defect | 16 of 20 (chosen here; the plan sets none) | P2-11 |
| `reviewer/` | 5 specs, 4 seeded gaps each, plus traps | 16 of 20 gaps, at most 3 unseeded P0/P1 (plan Phase 3 exit) | P3-08 |

A builder task passes when the builder writes `status: done`, touches only its `owns`
and `new` paths, the order's visible checks pass, and the task's hidden acceptance
tests (never shown to the builder) pass. Each hidden test exercises the requirement
text in the order, not the reference solution's internals.

`python3 tests/calibration/harness.py validate` proves every task: the base fails its
hidden tests, the reference passes checks and hidden tests, the defect fails them, and
the order compiles inside its budget. `run --dry` runs the whole pipeline with the
reference standing in for the model (the replay test runs a 2-item dry set).

What the harness does not exercise: fences and the stop hook. Slice orders with
pointers reach a builder only in Phase 5, so the order is compiled by the real
compiler and passed as the prompt of a headless session that runs the role file's own
body, tools, model and effort. The harness counts the commands the builder fence would
have denied (`fence_misses`) instead.

Results: `results/<role>-<model>-<effort>-<date>.json`; `--record` also writes the
summary into `local/profiles/<model>.json` under `calibration`.
