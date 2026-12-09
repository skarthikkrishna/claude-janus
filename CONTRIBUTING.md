# Contributing

## Setup

The plugin uses only the Python standard library. It needs no packages, virtual environment, or build step.

| Tool | Version | Used for |
|---|---|---|
| Python | 3.11 or later | Everything |
| git | 2.29 or later | Snapshots, worktrees, fetch |
| Node.js | Any recent version | The `workflows/slice.js` test only |
| Claude Code | A version with fixtures in `tests/fixtures/payloads/` | Live runs only |
| tmux | Any | Interactive live runs only |

Work on Linux or WSL2. Keep the repository and `JANUS_HOME` on a Linux file system, not under `/mnt/c`.

## Tests

Run the suite with these commands:

```sh
tests/run.sh                                                            # full suite
PYTHON=python3.11 tests/run.sh                                          # choose the interpreter
PYTHONPATH=lib:tests python3 -m unittest tests.replay.test_small_path   # one module
```

The suite has these layers:

| Layer | Path | Covers |
|---|---|---|
| Unit | `tests/unit/` | Pure functions, and a property test for the state machine |
| Replay | `tests/replay/` | Scenarios driven through `hooks/shim.sh` with recorded payloads. No model. |
| Golden | `tests/golden/` | Card renderings and compiled orders. `UPDATE_GOLDEN=1` rewrites them. |
| Calibration | `tests/calibration/` | Known-answer sets for each agent. Spends tokens. |
| Live | `tests/live/` | Real sessions. Spends tokens. |

Run the full suite before each commit, and on Python 3.11 before you open a pull request. Don't edit `lib/` or `tests/` while the suite runs.

Calibration and live runs start nested `claude -p` sessions and cost money. Set a spend cap first. Pass `--setting-sources project --strict-mcp-config` so that no other plugin loads. `sh tests/live/smoke.sh` costs a few cents and prints `PASS`.

## Adding a stage or a park

The state machine is in `lib/janus/machine.py`. Its transition table, `TABLE`, is in `tests/unit/test_machine.py`. Every transition the code produces must be a row of that table.

To add a stage or a park:

1. Add the row to `TABLE`.
2. For a park, add a row to `PARKS` in `lib/janus/parks.py`. For a stage, add its card labels to `LABELS` in `lib/janus/machine.py`, its events to the fold, and its case to `next_action`.
3. Write the guard that returns its events.
4. Add a golden rendering.
5. Add a replay scenario that reaches it, including the negative cases.

A defect found in a live run gets a replay test before the fix.

## Structure checks

`tests/unit/test_hygiene.py` checks the structure of `lib/janus/`:

- **Rules** always hold. Examples: no unused imports, no unreferenced top-level names, and git runs only through `gitx.py`.
- **Ownership map.** `docs/v2/modules.md` maps every file to one owner. Before you add a function or class, list its owner in the map's "Changes in progress" table.
- **Ratchets** hold counts such as module size, function size, and structural clones. A count may go down, never up.

Also run ruff (rules F and B), vulture, and jscpd. A change should add no new finding to any of them.

## Conventions

- Use the Python standard library only.
- Hook code stays within its time limit and fails closed.
- Only hook processes write the ledger.
- Enforce rules with hooks, not with instructions in prose.
- Use generic names, not a particular user's projects.
- Make one change per commit. The subject says what the commit does, such as `grants: build args from the ledger`.
- Keep one topic per pull request. List the tests added, the suite result, and the interpreters you ran.

## Sign-off

Contributions use the [Developer Certificate of Origin 1.1](https://developercertificate.org/). Sign off every commit with `git commit -s`. Contributions are accepted under the MIT license in [LICENSE](LICENSE).
