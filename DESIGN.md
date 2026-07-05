# Why janus is built this way

Design rationale and known limits. For what janus does, see the [README](README.md); for how to operate it day to day, see [INSTRUCTIONS](INSTRUCTIONS.md).

## Context economics

Janus replaced an earlier harness built the opposite way: persona agents (nine of them), ceremony documents, and process encoded as prose that every session was asked to follow. Measured at the end of its life, that setup loaded about 44KB of standing instructions — roughly 11k tokens — into every session before any work started, and kept megabytes of process artifacts and generated specs on disk. Sessions oscillated between ignoring the process entirely and spending their budget bootstrapping it. Janus's idle cost in an initialized repo is about 430 tokens: ~400 of always-on skill headers plus a banner of 30 or so, rising to roughly 800 when a session restores a handoff snapshot. The difference isn't discipline; it's that nothing here loads without being triggered.

That experience is where the design rules come from. An agent session pays for what *loads*, not for what exists in the repo — skill bodies, injected banners, and every artifact the model reads all come out of the same context window the actual work needs. So janus optimizes loaded-bytes-per-session rather than completeness-on-disk:

- **Two economies, not one.** The model's context window has a mirror constraint: your comprehension bandwidth. A harness that optimizes only the first produces an agent that iterates faster than you can track — narrating wrong hypotheses with confidence, restarting servers while you're using them, resolving questions it had itself marked "awaiting the operator". Every pacing rule here (per-task cadence, the surprising-failure checkpoint, eval cards, announce-before-restart) spends a few model tokens to keep your mental model current. The cheaper currency buys the scarcer one.
- **Trigger routing, not always-loaded docs.** Domain knowledge lives in eight standalone cards (`cards/*.md`), routed by a regex trigger table. A session editing a chart component never pays for the migration checklist; one touching `alembic/versions/` pays for exactly one card. Folding all eight into a CLAUDE.md would make every session pay for all of them.
- **Hook enforcement is what lets the prose stay short.** A prose-only harness has to spend words anticipating every rationalization ("do not skip the gate, even if…"). Here the gate is a `PreToolUse` denial, so a skill can say "if the script refuses, stop" in one line. Deterministic denial is cheaper than persuasion, and it works on a model having a bad day.
- **Three layers of scope, three mechanisms.** The task ledger is *prioritization* — one task loaded at a time. Trigger-routed cards are *write-time awareness* — loaded only when a path or diff matches. Search-then-pin is *recall* — the reuse survey is re-derived by searching every time, and only what a search can't reconstruct gets pinned (the ≤15-line `surfaces.md`). Anything a grep can rediscover isn't worth a permanent context tax.
- **Mechanical signals over self-assessment.** Staleness is a content hash, liveness is a stamp file, line counts and elapsed time are banner arithmetic, tick authority rides a grep-able `guards:` tag, and even the handoff snapshot's timestamp is cross-checked against the file's mtime. During testing, the same model that pasted honest failing output also claimed a file was "within the ceiling" while 40 lines over it, and stamped a handoff timestamp 30 minutes into the future. Self-reports fail exactly when they're convenient, so nothing important rides on one.
- **Recovery paths never bypass gates.** `/clear` recovery is a SessionStart re-orientation from `handoff.md` — deliberately not a `resume` command, because a command that cleared a stale-sign-off flag to smooth a restart would just be sign-off forgery with better manners. Rework is `set-stage` backward, which invalidates downstream evidence sign-offs rather than trusting them. And a parked gate reminds exactly once, then waits: blocking is decoupled from interrupting, and silence is never consent.

## Known limit: trigger matching is diff-scoped

The keyword half of trigger matching only sees the content being written in the current tool call. Edit an auth-heavy session-handling file with a diff that happens to contain no auth-looking tokens — reordering fields in a struct, say — and no card loads for that write. Three compensations bound the miss:

1. **Design-stage codebase search.** Cards are also matched against the requirements' entities, API, and impact map at design time, before any diff exists, so the feature's domains are usually on the table from the start.
2. **Feature-lifetime tag accumulation.** Every write's matches are stamped into `audit.log`, and `/janus:verify` greps the whole feature's `domain:` tags, applying every card that matched at any point — so a card missed on one write still gets applied before ship.
3. **Repo-pinned rows.** A repo that knows its hot domains can pin its own trigger rows, so project-specific paths (a bespoke ingestion DAG layout, a nonstandard auth directory) route reliably regardless of diff content:

   ```sh
   sh "$CLAUDE_PLUGIN_ROOT/hooks/scripts/state-tool.sh" pin auth 'legacy/gateway/.*'
   sh "$CLAUDE_PLUGIN_ROOT/hooks/scripts/state-tool.sh" pins   # list; flags stale pins
   ```

   A pinned row *extends* the built-in card's patterns rather than replacing them, the design stage offers pins when it finds domain-critical code living where no pattern would catch it, and every pin-table change is audited and must carry a logged justification — `/janus:verify` fails on one that doesn't.
