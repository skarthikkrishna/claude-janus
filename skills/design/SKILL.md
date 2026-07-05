---
name: design
description: Produce design.md (reuse survey, decisions, impact map) and the tasks.md ledger from approved requirements. Use for "design", "architect", or planning the implementation.
---

Design stage. Consumes an approved `requirements.md`; produces `design.md` and
`tasks.md`. Read `.janus/state.json` with `jq` first.

## 0. Enter the stage

If `stage` is `requirements`, run:

```
sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" advance
```

It verifies the requirements gate. If it refuses, show its message verbatim and
stop — do not work around it. If `stage` is already `design`, continue. If it is
later, this is rework: confirm with the operator, then
`state-tool.sh set-stage design` — and re-run §1's surfaces re-validation
(deferrals and scope changes are exactly what stales surfaces.md).

## 1. Inputs — read discipline

Read **only** `.janus/<feature>/requirements.md` and `.janus/surfaces.md`.
Never re-read the full artifact set; never read audit.log.

**surfaces.md** (repo-level, ≤15 lines): the system's user-facing workflows and
surfaces — e.g. a core UI plus admin panel, a public API plus batch backfill
job, a CLI plus scheduled report. One surface per line.

- Missing → write it now from the requirements and a quick look at the repo,
  show it, and get explicit operator confirmation before proceeding.
- Present → show it and ask the operator to re-validate: anything stale,
  anything new? Apply their corrections.

## 2. Domain cards

Match the patterns in `${CLAUDE_PLUGIN_ROOT}/cards/triggers.tsv` — plus
`.janus/cards/triggers.tsv` if present (repo pins; a same-name row *extends*
the plugin row's patterns, never replaces them) — against the requirements'
entities, API, and (later) the impact map. Read **only** the matched cards
from `${CLAUDE_PLUGIN_ROOT}/cards/` (and `.janus/cards/` if present) and apply
them while designing. No matches → read no cards.

**Pin deceptively-located code.** When exploration finds domain-critical code
living where no trigger pattern would catch it (e.g. token handling in a
`utils/` helper), offer the operator a repo pin:

```
sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" pin <card> <pathRegex> [keywordRegex]
```

Scope is the pathRegex only (no card directory hierarchy). If accepted, append
one `log.md` line saying why the pin exists — verify fails any pin-table
change without a justification. Pin only what a design-time search could not
reconstruct next time.

## 3. Reuse survey — before proposing anything

Launch an Explore subagent to scan the existing codebase and its dependency
manifest (package.json / pyproject.toml / go.mod / …) for modules, helpers,
and libraries relevant to the proposed components. This is derived by
searching, every time — never maintained as a standing inventory.

**Greenfield shortcut:** if the repo is tiny — under ~30 tracked source files
(`git ls-files | grep -vcE '\.(md|json|lock|txt)$'` below 30, or not yet a
repo) — skip the subagent and do the survey inline with Grep/Glob; it fits in
a few calls. The output table below is identical either way.

Record the result as a short build-vs-reuse table opening `design.md`: each
proposed component either names the existing module/library it leans on, or
names the closest candidate and one line on why it doesn't fit. A component
with neither entry doesn't go in the design.

## 4. design.md

Write `.janus/<feature>/design.md`, ≤200 lines. Under the `prototype` preset:
one paragraph + the impact map is the floor and near the ceiling — do not
inflate. Structure:

1. **Reuse survey table** (from §3).
2. **Architecture** — satisfy the API endpoint-by-endpoint (or command-by-
   command, topic-by-topic) first; only then harden against the committed
   NFRs. Deep-dive areas (sharding scheme, cache invalidation, retry
   semantics) get *noted* as deep-dives, not pre-solved.
3. **Decisions** — every non-obvious choice gets one entry, 3–5 lines:
   *what / why / alternatives considered / consequence*. No ADR ceremony.
4. **Requirements coverage** (required in every preset) — every core FR
   and every committed NFR gets exactly one line: how the design addresses
   it, or `deferred: <where/why>`. No requirement may be silently absent.
   Under `prototype` this folds into the single paragraph (one clause per
   requirement) but never disappears.
5. **Impact map** (must close the file) — one row per `surfaces.md` entry:
   `affected | not affected` + a one-line why. Every surface gets a row;
   `verify` reconciles against this table.

## 5. tasks.md — the ledger

Write `.janus/<feature>/tasks.md`: an ordered checkbox list of small,
independently verifiable tasks. You may enter plan mode to derive it. Each
task is one line-group:

```
- [ ] <goal>
      files: <paths touched>
      done-when: <observable check — a command to run, the output to see>
```

Sizing: one task fits one focused session stretch. `prototype` may be 3 tasks.

Coordination conventions (these replace runtime locks):
- Any **shared** component (a service module, a UI primitive, a common schema)
  is its own task, sequenced **before** every task that consumes it.
- Tasks safe to fan out to parallel subagents are marked `[P]` after the
  checkbox. A `[P]` task may *consume* shared components but must never
  *create* one — creation is serialized by the ledger order.
- Deferral vocabulary (fixed, so downstream stages parse it deterministically):
  a task the operator defers is re-marked `- [~]` (never deleted), with one
  indented line `deferred: <why> — follow-up: <where it is tracked>`; the
  matching design.md coverage line flips to `deferred: <pointer>`. Only the
  operator defers scope.
- `done-when` is observable, never "code compiles in my head": e.g.
  `curl :8080/v1/links/abc → 302`, `pytest tests/test_dedup.py → 4 passed`,
  `./pipeline --replay day1 → 0 duplicate events`.
- When behavior spans concurrent, stateful, long-lived client sessions, the
  done-when is scripted sessions with captured transcripts, asserted on both:
  `nc -w5 localhost 7070 < scripts/session-a.txt > /tmp/a.out & nc -w5
  localhost 7070 < scripts/session-b.txt > /tmp/b.out; wait; grep -q
  '<expected line>' /tmp/a.out && grep -q '<expected line>' /tmp/b.out` —
  the assertion runs against the transcripts, never against having watched it.

## 6. Exit

Present design.md and tasks.md. Then run `state-tool.sh advance`. If the gate
blocks (park/confirm), surface its message verbatim and wait — the operator
types `approve design`; never claim, simulate, or record approval yourself.

End every response by naming the next concrete action: `approve design`,
`/janus:build`, or the specific open question blocking the design.
