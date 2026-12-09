> Historical. Describes the build, not the current behavior.

# Janus gates: a design draft

Design, 2026-12-09. Every open question is decided (see Decisions); nothing is built yet. Section numbers refer to `docs/v2/spec.md` unless they say "plan".

## The problem

Every gate janus has checks one task against its own order: the checks, reconciliation, the judge. Nothing checks how tasks fit together. A task owns *files* (`owns` in 5.4), not *ideas*, so two tasks that own different files can each build the same idea, and both pass. The builder sees an order of about 4k tokens; what it cannot see, it writes again.

Janus's own build is the proof. P1 to P6 went task by task, every task reviewed, and three later passes still found duplicated functionality, dead code and missing pieces. The failure we are designing against has already happened to us, which makes janus the first test case.

## Where I agree, and where I push back

- **The three questions are the right ones.** What to build, how to build it, did we build it well.
- **"Outside development" is the wrong place for most of gate 3.** Shape defects compound: the second copy of a helper invites the third. Checking shape at the end is exactly what produced reviews that never converge. Most of gate 3 has to run on every task, automatically. The end-of-feature part should check the *outcome* against a fixed bar, not hunt for shape problems.
- **Decomposition is weak because it is missing an input, not because the planner is bad at it.** The planner gets the spec and some pointers, but no picture of who owns what. So it splits work by files. Give it an ownership map and make every task name the owner it changes, and decomposition has something to be checked against.
- **Janus's token thrift causes some of the duplication.** A weak builder with a minimal order cannot reuse what it was never shown. Orders should carry the *signatures* of the owners a task must use (cheap), with "use these, do not write new ones".
- **Push back on the coordinator's own idea:** a whole-repo module map is too expensive for repos we did not build. Map only the concepts a feature touches, and let the map grow one feature at a time.

## The three gates

| Gate | Produces | Deterministic checks | Judged | Operator touch |
|---|---|---|---|---|
| **1. What** | The spec: requirements with ids; for each requirement at least one acceptance example (observable behaviour, a command or a running-instance probe where one exists); an out-of-scope list. | Every requirement has an id and an example; size caps; pushback admission (10). | Reviewer challenge, bounded as today (plan 4.6). | Spec card (exists). |
| **2. How** | A *map delta*: concepts the feature adds or changes, the owner of each, its public surface. Then the task list: each task changes exactly one owner (or creates one), lists the owners it must use, and names its requirement ids. | Every requirement is covered by a task; every task has one owner in map plus delta; no concept has two owners; a new owner needs a stated reason; task paths fall inside the owner's paths; per-task size caps. | Reviewer challenge on the delta only: "is this concept already owned somewhere?", with the map in hand. | Plan card (exists); gains a digest of the delta, at most 8 lines. |
| **3a. Built, per task** (automatic) | The task's verdict. | Checks; reconciliation; *ownership conformance*: new top-level definitions only in the task's owner files; *diff ratchets* with the repo's own tools (linter, copy-paste detector, dead-code finder), the built-in scan only as a labelled fallback. | The judge, narrowed to two questions: does the diff meet its requirement ids, and does it use its owners instead of copying them. Evidence rules as today. | None unless it parks (the `outside_ownership` park exists). |
| **3b. Built, per feature** | A closed traceability table and the updated map. | Every requirement maps to a test that passed on the evaluated tree; every acceptance example ran green, against the running instance for UI work; no ratchet regressions across the whole diff. | One "unrequested" pass: what was built that no requirement asked for. | Ship card (exists). |

The operator's touches do not grow: every gate above lands on a card that exists today.

## How decomposition produces and enforces ownership

1. **The map lives in the state home**, `knowledge/<repo>/owners.json`, never in the target repo (zero footprint). Each row: concept, owner paths, public surface (symbols cited `path@blob`), and what the owner does *not* do. Cited like the knowledge cards (13.4), so a stale row is withheld instead of trusted. For janus itself the map is `docs/v2/modules.md`, which already exists.
2. **It is built lazily.** At a repo's first feature, the cartographer maps only the concepts near the spec (the graph's neighbours of the spec's anchors). It replaces `reuse.md`; it is not added beside it.
3. **The planner reads the map and writes the delta first, tasks second.** The task schema gains `owner` (one concept) and `uses` (concepts it must call); `owns` is derived from the owner's paths instead of being free text.
4. **Order compilation inlines the `uses` surfaces**: signatures only, with "do not re-implement".
5. **The stop pipeline enforces it.** A new definition outside the owner's files blocks once, then parks `outside_ownership`. A copy of a used owner's code is the existing hygiene send-back. The judge gets the task's map rows.
6. **The map is indexed, never scanned.** Two structures:
   - *A tree for "who owns this file".* Owner paths are path prefixes, so the lookup is longest-prefix over the path tree: cost is the path's depth, not the map's size.
   - *Definitions,* which is all the blocking checks need. "New definitions only in the owner's files" needs the definitions a diff adds plus the path tree; "do not copy an owner" is the duplicate scan. Definitions come from universal-ctags when installed, else janus's own per-language patterns (the hygiene scan has one), and from the standard `ast` module for Python, which is exact. No build, no dependency.
   - *Edges, in two layers.* Between repos: the manifest graph `graph.py` already keeps (`requires` to `provides`), which covers libraries used elsewhere. Inside a repo (classes, shared methods): **import edges**. Per-language patterns read the import lines (`import a.b.C`, `from x import y`, `import ... from './z'`, `require(...)`, Go imports) into file-to-file edges; the path tree turns them into owner-to-owner edges. Exact for Java, Kotlin, TypeScript, JavaScript, Python and Go. `git grep -w` on an owner's public names fills only the gaps (Java classes in the same package, which need no import). Each edge carries the graph's existing `reliability` field, exact or approximate, cached by commit like other facts. A pattern that meets a form it does not know emits `unparsed`, as the manifest readers do (13.2), never a wrong edge.
   - *Not SCIP, not language servers, not tree-sitter, not GraphRAG* (operator, 2026-12-09). SCIP and language servers need the project to build with its full toolchain, and take minutes and gigabytes on large repos. tree-sitter needs third-party packages, against the standard-library rule. GraphRAG's edges are model guesses. Precise references are not needed to block a task, only to choose what the planner reads, where a miss costs context, not a wrong block. The one GraphRAG idea worth keeping is its community summaries: here, the owner descriptions the cartographer writes on top of exact edges.
   The planner's slice of the map is a walk: from the spec's anchor files to their owners, then a small number of hops along edges, capped in rows. Cost depends on the hops and the cap, not on how big the map has grown. This is an owner layer on the existing graph, not a second graph.
7. **The delta lands in the map at ship**, so the next feature starts from a truer map.

## What today's machinery becomes

| Today | Becomes | Recommendation |
|---|---|---|
| Intake card, S or feature | Entry to gate 1 | Keep |
| `spec` stage, challenge, admission | Gate 1 | Keep |
| Per-slice `design`, per-slice challenge, a plan card per slice, the delta loop from converge | Gate 2, run once per feature | **Cut the per-slice loop.** The map delta is small even when the task list is long. |
| Slices | Repo ordering only (provider before consumer, `awaiting_external`) | Keep for multi-repo; a single-repo feature has one slice and no slice design. |
| M against L (more than 15 tasks or more than one repo) | A task-count cap on the one-shot grant | **Cut.** Its only job today is refusing one-shot for L (`machine.py` 1264, 1310, 1502). |
| Per-slice `converge` (missing, partial, contradicts, unrequested) | Gate 3b: the first three become the deterministic traceability check; "unrequested" stays judged | **Cut per slice;** one pass at feature end. |
| Judge per task | Gate 3a, narrowed | Keep |
| Cartographer `reuse.md` | `owners.json` | Replace |
| Built-in `hygiene.py` | Fallback when the repo has no tool | Demote |
| Grants, one-shot, two drivers, the 30 park reasons | Execution, not gates | Out of scope here |
| S path | Gate 1 is the intake text; gate 2 is synthesised (owner `.`); gate 3a runs | Unchanged apart from the ratchets |

Cutting the per-slice loop, per-slice converge and the M/L split removes stages and guards from `machine.py`, which is 1,625 lines against a spec budget of 550.

## Build order

Each stage is one session, ends with its tests green and a live smoke run, and is committed before the next starts.

0. **Land the cleanup pass first.** It owns `modules.md`, `trace.md` and `tests/unit/test_hygiene.py`; nothing here starts until it is committed. Then fold this doc into `spec.md` and add task rows with proofs to `tasks.md`, as every phase so far has done.
1. **Dogfood on janus.** Make `modules.md` machine-readable; the hygiene test enforces "new definitions only in the owner". This comes first because it holds the rest of this build to the rule it introduces.
2. **The map.** `owners.json`, the path-tree lookup, the cartographer writing it instead of `reuse.md`; then definitions (ctags if present, patterns, Python `ast`) and import-pattern edges per language, each with a corpus and property test like the manifest readers, `git grep -w` for the gaps.
3. **Gate 2, with its cuts.** Task schema `owner` and `uses`, the ingest checks, orders inlining `uses` surfaces. The per-slice design loop and the M/L split are cut in the same stage, so the new schema is never wired into machinery that is about to go.
4. **Gate 3a.** Conformance in the stop pipeline; diff ratchets with the repo's own tools.
5. **Gate 1 and 3b, with the last cut.** Acceptance examples, the translation step and its fail-on-base guard; traceability and the running-instance run. Per-slice converge is cut here, as 3b replaces it.
6. **Fresh-user acceptance** on two or three repos janus was not built against, then the workplace beta.

Choosing import edges over SCIP did not change the order. It dropped the SCIP spike, removed the toolchain and build dependency from stage 2, and moved one piece earlier: stage 1 needs a definitions extractor for janus's own Python, so the `ast` extractor is built there and stage 2 generalises it.

## Decisions (operator, 2026-12-09)

1. Design once per feature, not per slice: **yes**. A long feature whose later tasks depend on what earlier ones learned is covered by the end-of-feature pass turning findings into new tasks, and a `Replan` option on parks that show the design was wrong.
2. Ratchets on repos janus did not build: **this diff adds no new findings**.
3. Acceptance examples: **a translation step turns intent into an executable check; what cannot be translated stays as prose the operator reviews.** Gate 1 records intent in the operator's words. Gate 2's planner order translates each example into a check (`argv`, or a running-instance step), shown on the plan card and approved and stored by hash like any check (12). Deterministic guard: a translated check must *fail on the base tree*; one that already passes tests nothing and is sent back. Untranslatable examples go to the ship card as prose.
4. Delta digest on the plan card: **shown, at most 8 lines** (operator accepted the recommendation, 2026-12-09). Every map cost scales with the feature, not the repo: the map holds only concepts features have touched (cartographer capped like the knowledge cards, 40 rows per first touch); the planner reads only the rows near the spec; the card shows only the delta (at most 8 lines, about 150 tokens); an order inlines only its task's `uses` signatures, inside a fixed share of the existing 2.5k-token code budget.
5. Do this before the beta: **yes, critical**.
6. Two drivers: **keep both** (not cuttable under this model). The gate model does not touch execution, and the reason for two (managed machines that disable workflows) matters more with a workplace beta.
7. Map structure: **a path tree for ownership, manifest edges between repos, import-pattern edges inside a repo with `git grep -w` for the gaps; definitions from ctags, patterns or Python `ast`; no SCIP, language servers, tree-sitter or GraphRAG** (section above).

### Acceptance examples, both kinds

Written at gate 1, before any code exists. Each states a behaviour and how to observe it. An executable one fails today and must pass at gate 3b.

- Executable, CLI: "R2: exporting to CSV writes a header row. Observe: `mytool export --format csv fixtures/two.json` exits 0 and its first line is `id,name`."
- Executable, service: "R4: a fourth retry is refused once the budget of three is spent. Observe: `curl -s localhost:8080/debug/retry?budget=3&attempts=4` returns `{\"refused\": true}`." (Or a named test the planner must create, bound to a task at gate 2.)
- Executable, UI (running instance): "R1: the settings toggle switches the theme. Observe: open `/settings`, click `Dark`, the header background is dark" as a Playwright step janus runs.
- Prose, flagged: "R5: error messages read plainly to someone who is not an engineer." No command can judge this. It goes on the ship card as "check by eye", with the screen or output to look at.

### The delta digest on the plan card

The plan card today summarises the task list. With gate 2 it would also show the ownership decisions, at most 8 lines, for example:

```
New owner   RetryBudget   src/retry/budget.py   counts attempts, refuses past the limit
Changed     HttpClient    now asks RetryBudget before each retry
Uses        Clock, Policy (no new time or config code)
```

This is the one cheap moment for a person to say "budgets belong in Policy" before any task runs; after that, a wrong owner costs a rework. The alternative is hiding it behind `janus status --map`, which saves about 30 seconds of reading per feature and loses that catch.

## Open questions

None. New ones go here, with a recommendation, before any build step that depends on them.
