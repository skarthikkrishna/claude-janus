<img src="assets/lockup.svg" alt="janus — stage-gated SDLC harness. The mark: two pipeline stages done, held at the gate; three dim until sign-off." width="430">

Janus is a stage-gated SDLC harness for Claude Code. It runs feature work through a fixed pipeline — **requirements → design → build → verify → ship** — and enforces the gates between stages with deterministic shell hooks.

The name is inspired by the Roman god of beginnings, gates, transitions, and time — two faces looking opposite ways across one line. I thought it would be fitting here: the model on one side of the threshold doing the work, but gate-kept by the operator on the other holding the sign-off.

- **Sign-offs are operator-only.** Approval happens off your literal keystrokes (`approve <stage>`), applied by a hook before any model sees the prompt; a parked gate denies writes mechanically, so "the model decided to skip the gate" is not a failure mode.
- **Rigor is chosen per feature.** Presets (`prototype` / `standard` / `strict`) set the gate policies — a throwaway UI spike and a payment path can run different rules in the same repo.
- **Every stage leaves a legible trail** under `.janus/` in your repo: requirements, design decisions, a task ledger, a divergence log, and an append-only, hook-written audit log.

## Bootstrap

You need Claude Code (plugin support preferred — copy mode below covers the rest), POSIX `sh`, and `jq` (hooks warn loudly and fail open without it).

```sh
git clone <this-repo> && cd <this-repo>
./bootstrap.sh /path/to/your/project
```

`bootstrap.sh` is idempotent, uses no sudo, and writes only to the target project and (after a y/N confirm) your Claude Code user config. It picks a mode automatically:

- **plugin** (preferred): registers this repo as marketplace `claude-janus`
  and installs the plugin at user scope. Equivalent by hand:

  ```sh
  claude plugin marketplace add /path/to/this/repo
  claude plugin install janus@claude-janus --scope user
  ```

- **copy** (fallback for environments without plugin install): copies the plugin into `<project>/.claude/skills/janus/`. Claude Code loads it — skills and hooks — only in a **trusted** workspace: accept the trust dialog at the project root, then run `/reload-plugins` (or restart) once, since plugins are scanned before trust is granted. Sessions in a never-trusted workspace (e.g. a fresh headless `claude -p`) skip project plugins silently; for those, load it per session with `claude --plugin-dir /path/to/this/repo`. Verify either way with `claude plugin list` (shows `janus@skills-dir`).

Then, in a fresh Claude Code session at your project root:

```
/janus:init my-feature standard
```

Confirm the slug and preset — janus asks only for whatever you did not pass as arguments — and you are at the requirements stage. `/janus:status` at any time shows where you are and what is gated.

## Your first feature, step by step

<img src="assets/pipeline.svg" alt="The pipeline: requirements held at its gate until you type approve requirements; design held until approve design; build exits when the ledger is done; verify and ship each held until you approve; then commit / PR." width="720">

*Build is the only ungated stage — its exit is the ledger, every box ticked. How strict the other gates are comes from your preset (see [Presets](#presets)); the `requirements` gate is always `confirm`.*

The one thing to internalize: **the pipeline pauses at gates until *you* type the approval.** The model cannot approve for you, and a paused pipeline is working as designed, not stuck.

1. `/janus:init my-feature standard` — creates `.janus/` state.
2. `/janus:requirements` — the model interviews *you* (what must it do? how fast? for whom?), writing `requirements.md` as you answer. It pushes you to pick a small **core set** of FRs — the default is 3, but the size is yours to set, and "all five are core" is a legitimate answer — and parks the rest below the line. Scope decisions stay with you throughout: the model asks, it never answers its own scope questions.
3. It presents the file and waits. Type **`approve requirements`** as a plain message, and a hook records your sign-off before any model sees it.
4. `/janus:design` — produces `design.md` (architecture, decisions, a *requirements coverage* list saying how each requirement is addressed, and an impact map) plus `tasks.md`, an ordered checklist where every task has a `done-when`: a command whose output proves the task works. Every task is tagged with the requirement it `guards:`, and a task guarding a core requirement gets its check written as a small script in `scripts/checks/` — a file you can review, rather than prose. The first task is always a **walking skeleton**, the thinnest slice that builds and runs end-to-end, so toolchain failures surface at minute 5 instead of minute 40. Its check, `scripts/checks/t1.sh`, doubles as the one idempotent command that boots or refreshes the running instance from then on.
5. Under `standard`, design now **parks**: the model can still edit docs and tests, but source writes are denied until you type `approve design`. If it seems idle, look at the banner — it names the gate it is waiting on.
6. `/janus:build` — one task at a time: implement, run the done-when check, show the real PASS/FAIL output, tick the box. Each tick comes with a one-line eval card telling you what landed, what is now testable, and the exact probe command. Under `standard` the model then stops and you start the next task — task by task, or grant a batch ("run through T8").
7. `/janus:verify` — runs the tests and produces an evidence block: actual command output against each requirement, never "should pass".
8. `approve verify`, `/janus:ship`, `approve ship` — done.

Changed your mind after a sign-off? Edit the artifact — the next banner shows `⚠ amended since sign-off`, and re-typing `approve <stage>` re-signs it. See [Amending after sign-off](INSTRUCTIONS.md#amending-after-sign-off).

### The files janus writes

```
.janus/
├── state.json          # machine state — hooks write it, models are denied
├── .gitignore          # written at init: keeps per-checkout state out of merges
├── surfaces.md         # ≤15 lines: your system's user-facing surfaces
├── env.md              # boot prereqs (env vars, service commands) — travels with the repo
└── my-feature/
    ├── requirements.md # what to build (you approved it)
    ├── design.md       # how + why, decisions, requirements coverage
    ├── tasks.md        # the ledger: ordered tasks, each tagged guards: FRn/NFRn/—
    ├── log.md          # one-line notes whenever reality diverged from plan
    ├── handoff.md      # session snapshot for cheap /clear + restart
    └── audit.log       # hook-written record of every write — not editable
```

Plus `scripts/checks/tN.sh` in your repo: the done-when checks of tasks that guard a core requirement, written at design time (parkAllow covers them). `t1.sh` is always among them — the walking skeleton's check lives as a file whatever it guards, because build, verify's demo mode, and you all reuse it as the boot/refresh command.

### Reading the banner

Every prompt carries a one-line state banner. It is how you (and the model) always know where the pipeline is without asking.

<img src="assets/terminal-banner.svg" alt="Terminal: $ janus init my-feature standard → [janus] my-feature ▸ DESIGN ⏸ park — awaiting sign-off, operator: approve design" width="430">

Four you'll actually see:

```
[janus] my-feature ▸ BUILD (task 7/12) — one ledger task at a time · ⏱ 47m
[janus] my-feature ▸ DESIGN ⏸ park (awaiting sign-off) — operator: approve design · ⏱ 12m
[janus] my-feature ▸ BUILD (task 3/9) ⚠ design amended since sign-off — operator: approve design (re-sign) or revert · ⏱ 33m
[janus] my-feature ▸ BUILD (tasks 9/9 done) — next: /janus:verify ⏸ handoff written — awaiting /clear (no new ledger tasks; operator may say continue) · ⏱ 58m
```

In order: healthy and working; paused for your keystroke; something changed after you approved it; and a session boundary in progress — snapshot written, waiting for your `/clear`. The trailing `⏱` is wall-clock since `init`. Whenever the banner asks for something, it names the exact thing to type.

## Who decides what

Everything you just walked through boils down to one contract. Each "you" row below is held in place by a hook or a hard stop in a skill, so none of it depends on the model remembering to ask.

| Decision | Whose | Held by |
|----------|-------|---------|
| Stage sign-offs | **You** — `approve <stage>` | hook applies your literal keystroke; model writes to sign-offs are denied |
| Scope: add, cut, defer | **You** | skills stop and ask; deferrals use a fixed ledger vocabulary downstream stages parse |
| "The check is wrong, not my code" | **You**, for any task guarding a requirement | task blocks until your ack; verify fails an un-acked check correction |
| Loosening a gate | **You** — `gates <stage>=<policy>` | the model may tighten freely; loosening only off your keystroke |
| What the system's surfaces are | **You** | design shows `surfaces.md` and ends its turn before designing against it |
| Starting the next build task (`standard`/`strict`) | **You** | build ends its turn after each ticked task |
| Answering an open question in `handoff.md` | **You** | recorded questions are operator-owned; a batch grant never subsumes one — if it's arguable, the model asks |
| Everything else — code, plumbing harness fixes, divergence from plan | The model | every write audited, every divergence logged, verify reconciles |

## Commands

| Command | What it does |
|---------|--------------|
| `/janus:init` | Initialize the pipeline for a feature (choose preset) |
| `/janus:status` | Current state, gate table, enforcement mode, capabilities |
| `/janus:requirements` | Structured FR/NFR/entities/API elicitation → `requirements.md` |
| `/janus:design` | Architecture + decision log + task ledger → `design.md`, `tasks.md` |
| `/janus:build` | Implement one ledger task at a time, with done-when evidence |
| `/janus:verify` | Tests + end-to-end evidence against requirements (`demo`: boots the system for you to probe first, runs its own suite in the background) |
| `/janus:ship` | Pre-flight for commit/PR: diff summary, log reconciliation |
| `/janus:gates` | View or change gate policies (loosening is operator-only) |
| `/janus:handoff` | Snapshot session context so `/clear` and model swaps are cheap |
| `approve <stage>` | Operator-typed sign-off — the only way to satisfy park/confirm gates |

## Presets

| Stage | `prototype` | `standard` | `strict` |
|--------------|-----------|----------|---------|
| requirements | confirm | confirm | confirm |
| design | remind | park | confirm |
| verify | remind | park | confirm |
| ship | park | park | confirm |

Presets are per feature: a throwaway UI spike can run `prototype` while the payment path in the same repo runs `strict`. Artifact depth scales with the preset too — `prototype` requirements are ~10 lines, not a spec document.

## Going deeper

- **[INSTRUCTIONS.md](INSTRUCTIONS.md)** — the operating reference: gate semantics, amending after sign-off, how build stays paced to you, time-boxed sessions, parallel features via worktrees, what each hook enforces, degraded mode, and troubleshooting.
- **[DESIGN.md](DESIGN.md)** — why it's built this way: the context-economics rationale (with the measured before/after that motivated it) and the known limits.

## Hacking on janus, and feedback

`tests/` holds the mechanical baseline — run `sh tests/rehearsal.sh` after touching anything in `hooks/scripts/`, and update the affected checks in the same commit (`tests/README.md` has the discipline). The most valuable bug report is a transcript where a guarantee didn't hold: a write that landed through a parked gate, a sign-off the model forged, a banner that lied.

## License

MIT
