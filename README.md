# janus

A stage-gated SDLC harness for Claude Code. It runs feature work through a
fixed pipeline — **requirements → design → build → verify → ship** — and
enforces the gates between stages with deterministic shell hooks, not prose.
Rigor is chosen per feature via presets (`prototype` / `standard` / `strict`),
and every stage leaves a legible artifact trail under `.janus/` in your repo:
requirements, design decisions, a task ledger, verification evidence, and an
append-only, hook-written audit log.

The point is separation of powers: the model does the work, but sign-offs are
operator-only. A parked gate blocks writes mechanically — a `PreToolUse` hook
denies the tool call before it runs — so "the model decided to skip the gate"
is not a failure mode. Approval happens off your literal keystrokes
(`approve <stage>`), applied by a hook before any model sees the prompt.

## Quickstart (90 seconds)

```sh
git clone <this-repo> && cd <this-repo>
./bootstrap.sh /path/to/your/project
```

`bootstrap.sh` is idempotent, uses no sudo, and writes only to the target
project and (after a y/N confirm) your Claude Code user config. It picks a
mode automatically:

- **plugin** (preferred): registers this repo as marketplace `claude-janus`
  and installs the plugin at user scope. Equivalent by hand:

  ```sh
  claude plugin marketplace add /path/to/this/repo
  claude plugin install janus@claude-janus --scope user
  ```

- **copy** (fallback for environments without plugin install): copies the
  plugin into `<project>/.claude/skills/janus/`. Claude Code loads it — skills
  and hooks — only in a **trusted** workspace: accept the trust dialog at the
  project root, then run `/reload-plugins` (or restart) once, since plugins
  are scanned before trust is granted. Sessions in a never-trusted workspace
  (e.g. a fresh headless `claude -p`) skip project plugins silently; for
  those, load it per session with `claude --plugin-dir /path/to/this/repo`.
  Verify either way with `claude plugin list` (shows `janus@skills-dir`).

Then, in a fresh Claude Code session at your project root:

```
/janus:init my-feature standard
```

Confirm the slug and preset — janus asks only for whatever you did not pass
as arguments — and you are at the requirements stage. `/janus:status` at any
time shows where you are and what is gated.

## Commands

| Command | What it does |
|---------|--------------|
| `/janus:init` | Initialize the pipeline for a feature (choose preset) |
| `/janus:status` | Current state, gate table, enforcement mode, capabilities |
| `/janus:requirements` | Structured FR/NFR/entities/API elicitation → `requirements.md` |
| `/janus:design` | Architecture + decision log + task ledger → `design.md`, `tasks.md` |
| `/janus:build` | Implement one ledger task at a time, with done-when evidence |
| `/janus:verify` | Tests + end-to-end evidence against requirements |
| `/janus:ship` | Pre-flight for commit/PR: diff summary, log reconciliation |
| `/janus:gates` | View or change gate policies (loosening is operator-only) |
| `/janus:handoff` | Snapshot session context so `/clear` and model swaps are cheap |
| `approve <stage>` | Operator-typed sign-off — the only way to satisfy park/confirm gates |

## Gate semantics

Each stage has an exit gate with one of four policies:

| Policy | On stage exit without sign-off |
|--------|-------------------------------|
| `off` | No gate — proceed. |
| `remind` | One logged nudge, then proceed. |
| `park` | Block writes outside safe paths (docs, tests, `.janus/` files); wait silently for the operator to type `approve <stage>`. |
| `confirm` | Block and actively engage the operator in conversation until they sign off. |

Strictness order: `off < remind < park < confirm`. The model may **tighten** a
gate freely; it can never loosen one — loosening happens only from the
operator's literal message (`gates <stage>=<policy>`), applied by a hook.
The `requirements` gate is a hard floor at `confirm`: no preset, command, or
request routed through the model can lower it.

## Presets

| Stage | `prototype` | `standard` | `strict` |
|--------------|-----------|----------|---------|
| requirements | confirm | confirm | confirm |
| design | remind | park | confirm |
| verify | remind | park | confirm |
| ship | park | park | confirm |

Presets are per feature: a throwaway UI spike can run `prototype` while the
payment path in the same repo runs `strict`. Artifact depth scales with the
preset too — `prototype` requirements are ~10 lines, not a spec document.

## What the hooks do

All enforcement is deterministic shell (`hooks/hooks.json`), keyed off
`.janus/state.json`, which only hooks may write:

- **PreToolUse** (`gate-check.sh`): denies writes outside safe paths while a
  `park`/`confirm` gate is unsatisfied; denies `Edit`/`Write` to `state.json`
  and `audit.log`, plus best-effort matching of shell write routes to them
  (redirection, `sed -i`, `mv`/`cp`/`rm`); blocks
  `git commit/push/merge/tag` under a parked gate; appends an unforgeable
  audit line per write, tagged with matched domains and test-assertion changes.
- **UserPromptSubmit** (`prompt-banner.sh`): injects a one-line stage banner
  into every prompt and applies operator keystrokes (`approve <stage>`,
  `gates <stage>=<policy>`) before the model runs — sign-offs cannot be forged
  by the model, which never triggers this event.
- **Stop** (`stage-nudge.sh`): end-of-turn nudge when the stage's exit
  condition is pending.
- **SessionStart** (`session-start.sh`): re-orients a fresh session from the
  feature's `handoff.md`, so `/clear` costs one keystroke, not an hour of
  context rebuilding.

Hooks **fail open, loudly**: if a dependency (e.g. `jq`) is missing, the hook
prints a prominent stderr warning and steps aside rather than bricking your
session. A disabled guardrail is never silent.

## Why it is built this way (context economics)

An agent session pays for what **loads**, not for what exists in the repo.
Skill bodies, injected banners, and every artifact the model reads all consume
the same context window the actual work needs. So the design optimizes
loaded-bytes-per-session, not completeness-on-disk:

- **Trigger routing beats nesting everything into always-loaded docs.** The
  domain knowledge lives in eight standalone cards (`cards/*.md`: auth,
  secrets, db-migrations, api-contracts, concurrency, caching, data-pipelines,
  observability), routed by a regex trigger table (`cards/triggers.tsv`). A
  session that edits a chart component never pays for the migration
  checklist; a session touching `alembic/versions/` pays for exactly one
  card. Folding all eight into a CLAUDE.md would tax every session with all
  of them, forever — and diluted context degrades the model's use of the
  parts that do matter.
- **Hook enforcement is what lets the prose stay short.** Every SKILL.md is
  under 200 lines because it does not have to argue. A document-only harness
  must spend words anticipating every rationalization ("do not skip the gate,
  even if…"); here the gate is a `PreToolUse` denial, so the skill can say
  "if the script refuses, stop" in one line. Deterministic denial is cheaper
  than persuasive prose, and it works on a model having a bad day.
- **Three layers of scope, three different mechanisms.** The **task ledger**
  (`tasks.md`) is *prioritization*: what to do next, one task loaded at a
  time. **Trigger-routed domain cards** are *write-time awareness*: the
  checks that must be in view while the code is being written, loaded only
  when a path or diff matches. **Search-then-pin** is *recall*: the design
  stage's reuse survey is re-derived by searching the codebase every time —
  never maintained as a standing inventory that goes stale — and only what a
  search cannot reliably reconstruct gets pinned (the ≤15-line
  `.janus/surfaces.md` naming the system's user-facing surfaces, e.g. "the
  operator dashboard plus a public API plus the nightly backfill job").
  Anything a grep can rediscover is not worth a permanent context tax.

## Known limit: trigger matching is diff-scoped

The keyword half of trigger matching sees only the content being written in
the current tool call. Edit an auth-heavy session-handling file with a diff
that happens to contain no auth-looking tokens (say, reordering fields in a
struct) and no card loads for that write. Three compensations bound the miss:

1. **Design-stage codebase search**: cards are also matched against the
   requirements' entities, API, and impact map at design time — before any
   diff exists — so the feature's domains are usually on the table from the
   start.
2. **Feature-lifetime tag accumulation**: every write's matches are stamped
   into `audit.log`; `/janus:verify` greps the *whole* feature's
   `domain:` tags and applies every card that matched at any point, so a
   card missed on one write is still applied before ship.
3. **Repo-pinned rows**: a repo that knows its hot domains can pin its own
   cards under `.janus/cards/` and extend the trigger table, so
   project-specific paths (a bespoke ingestion DAG layout, a nonstandard
   auth directory) route reliably regardless of diff content.

## Degraded mode (no hooks)

Some environments cannot run hooks. Janus detects this **mechanically**, never
from model self-report: every hook re-stamps a liveness file
(`.janus/.hooks-observed`) on each prompt and tool call, so a missing or stale
(>10 min) stamp means hooks are not running. `/janus:status` and the init-time
env check then print a loud, boxed **ADVISORY-ONLY** warning that the model is
required to relay verbatim.

What still works without hooks: the full pipeline, all skills, all artifacts —
requirements, design, ledger-driven build, verification evidence, handoff
snapshots. What you lose: mechanical enforcement. Parked stages, the
requirements floor, and operator-only sign-offs become conventions the model
is instructed to honor rather than denials it cannot bypass, and the audit log
loses its unforgeable property. The env check can append a short advisory
stanza to the project's CLAUDE.md (idempotent, marker-guarded) so every future
session in that environment knows enforcement is advisory. To restore
enforcement, run `bootstrap.sh` and start a new session from the project root.

## Requirements

- Claude Code with plugin support (or copy mode, above)
- POSIX `sh` and `jq` (hooks warn loudly and fail open without `jq`)

## License

MIT
