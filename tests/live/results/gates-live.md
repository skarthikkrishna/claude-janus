# Gates live run: one repo, a lint ratchet with an old finding

2026-12-09. Repo `app` with checks `test` and `lint` (a ratchet; `tools/lint.py` reports every TODO, and `app/main.py` has one at the base). Feature: "Add a shout command" with three requirements, each checkable by a command. Main session haiku; driver `tests/live/drive.py`, slice grant.

## Run 1 (0.98 USD): parked

- The spec writer added R4, "remove the TODO so lint passes": a requirement nobody asked for, taken from the linter's old finding.
- The builder order listed `lint` under DONE WHEN as a check to pass, with no word that it is a ratchet. The builder asked for a decision, the operator allowed deleting the TODO, the builder could not edit `app/main.py` (outside its task), asked again, and the feature parked `resize`: "bigger than a small fix", on a feature.
- Fixed in `ebae693`: orders name a ratchet and say only new findings count; the spec shape says requirements are the operator's, not the linters'; a feature task that asks twice parks with its note and the planner option.

## Run 2 (1.04 USD, 7 minutes): done

- Spec: R1 to R3 as asked, all with `Observe:`; R4 and R5 came from the reviewer's challenge (usage errors, several words), approved on the spec card.
- Map and delta: the cartographer mapped one `App` concept; the delta changed `App` and `Tests`. The design was refused twice at ingest (a `does` over 160 characters; `owns` naming files that do not exist yet) and fixed itself.
- `acceptance.json`: 8 checks; all 8 failed on the pristine tree (guard), all 8 met at close; `trace.json` all met.
- Ratchet: `lint` exited 1 on every task and passed (no new finding); at close, `ratchet_closed` with no new finding. The old TODO is untouched in the commit.
- The judge answered both questions ("no owner duplication"); the unrequested pass found nothing.

## Seen, not fixed

- R3 ("run() keeps returning app") is true on the base, so its faithful check would fail the fail-on-base guard. The planner translated it into `python3 -m unittest tests.test_text`, a test file that does not exist yet: the guard pushed the planner to a check that fails for the wrong reason. A requirement that preserves behaviour needs its own kind of check.
- With one `App` owner, conformance had nothing to catch; a tiny repo gives the map little to work with.
