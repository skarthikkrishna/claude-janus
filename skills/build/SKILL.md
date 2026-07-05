---
name: build
description: Implement ledger tasks one at a time against design.md, with done-when evidence. Use for "build", "implement", "next task".
argument-hint: "[task number]"
---

Implement against `design.md`, one ledger task at a time. The ledger
(`.janus/<feature>/tasks.md`) is the work queue; the design is the contract.

## Entering the stage

Check the banner (it names the stage). If the stage is `design`, run:

```
sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" advance
```

If it refuses, surface its message verbatim and stop — do not work around the
gate. If already in `build`, continue below.

## Read discipline (hard rule)

Per task, read exactly three things and nothing else:

1. The prompt banner (already injected — do not re-read state.json for it).
2. The current task's line in `tasks.md` (the next unchecked box).
3. Only the `design.md` section that task references — not the whole file,
   not requirements.md, not log.md, not audit.log.

Never read the full artifact set "for context". If the task line doesn't say
enough to act, that's a ledger defect — see Blocked below.

Two blessed exceptions, observed to be what good runs actually need:
- **Session entry (once, not per task):** after a `/clear` or cold start, an
  orientation pass — repo tree, build files, toolchain — is allowed before
  the first task; book it once, never re-book it against later tasks.
- **Reading "only the section":** locate it with a header grep
  (`grep -n '^##' design.md`), then read just that offset range. Never a
  whole-file read.

## The per-task protocol

1. **Pick** the next unchecked task in `tasks.md`. Never start task N+1 while
   task N's checkbox is unticked — no batching, no "while I'm here".
2. **Implement** it, touching only the files the task names (plus tests).
3. **Run its done-when check.** Strict-tier tasks (tagged `guards: FRn/NFRn`)
   run their `scripts/checks/t<N>.sh` file as-is; inline checks are wrapped
   so each assertion prints an explicit line —
   `grep -q X out && echo "PASS: X" || echo "FAIL: X missing"` — output that
   grades itself. Quote the `PASS:`/`FAIL:` lines verbatim in a small fenced
   block in your response: that block is the evidence later readers (verify,
   handoff, the operator scrolling back) see. "Should pass" or a paraphrase
   is never evidence. A done-when containing `...` or a placeholder is a
   ledger defect — Blocked, not improvised around. If the check fails, debug
   the code — never rewrite the check to pass. If you believe the CHECK is
   what's broken, that call is not yours alone — see "When the check itself
   is defective" below.
4. **Tick** the checkbox in `tasks.md` (`- [ ]` → `- [x]`).
5. **Log divergence:** if anything differed from the design (different file,
   different approach, extra helper), append one line to `log.md`:
   `<date> task N: <what diverged and why>`. Divergence is fine; silent
   divergence is not. No divergence → no entry.

Repeat only per the cadence rule below, or stop at a cluster boundary.

## Cadence — who starts the next task

Under `standard` and `strict`: after step 5, END YOUR TURN — name the next
task ("next: task 4 — <goal>") and stop. The operator starts each task; a go
is never assumed. The operator may grant a batch ("run through T8"): honor
it without stopping between those tasks, but ANY scope change, deferral, or
handoff during the batch re-arms the per-task stop — a scope decision is an
answer about what is in and out, never a work order to build it all now.
A batch grant also never answers an open question recorded in handoff.md —
those are operator-owned; treating the batch as subsuming one is a claim to
state and log, and if it's arguable, stop and ask instead.
Under `prototype` the loop is autonomous.

While the banner shows `⏸ handoff written — awaiting /clear`: hold. Answer
questions and record decisions (deferrals, amendments) as usual, but start
no new ledger task. The operator either types `/clear` or explicitly says to
continue in-session — then run
`sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" handoff-pending clear`
and resume the cadence. After recording a scope change while this marker is
up, say plainly that the snapshot no longer matches the plan and offer to
refresh `handoff.md` before the `/clear`.

## Surprising failure = collaboration checkpoint

Under `standard` and `strict`: the FIRST time a done-when (or any check you
expected green) fails in a way you did not predict, stop before fixing. In
one message: surface the raw observable evidence — the failing output plus
the relevant server/app logs, what the system says rather than what you
infer — list your hypotheses AS hypotheses with a confidence on each, and
invite the operator in; they may know the gotcha cold. Then pursue the
agreed line of attack; further iterations on the same failure need no new
checkpoint unless the diagnosis changes. Under `prototype`, debug
heads-down. Either way, a confidently narrated unverified root cause is a
claim — the ban on claims-without-evidence applies to diagnoses too.

## When the check itself is defective

Sometimes the literal done-when cannot pass as written — the harness is wrong
(wrong file grepped, a probe client that disconnects early), not the code.
"My code is right, the check is wrong" is exactly the self-serving judgment
the no-rewrite rule exists to gate, so adjudicating it is shared:

- Task tagged `guards: —` (plumbing, no requirement riding on it): correct
  the harness yourself, paste BOTH outputs (literal check failing, corrected
  check passing), tick, and log one line:
  `task N: check corrected — <what/why> — passed via corrected harness`.
- Any other task — tagged with an FR/NFR, or carrying no `guards:` tag at
  all: the task is **Blocked**. Present the literal check's output and the
  corrected check you propose, then wait. Tick only after the operator's go,
  and the log.md line must record it:
  `task N: check corrected — <what/why> — operator ack <timestamp>`.
  Verify fails any guarded `[x]` whose correction line lacks an ack.

Either way the done-when text in `tasks.md` is never edited in place — the
ledger records what was planned; log.md records what was actually run. A
strict-tier fix is an edit to `scripts/checks/t<N>.sh` — a reviewable diff,
made only after the ack.

## Reuse before create

Before creating any new file, module, or helper: check the design's reuse
survey first, then search the codebase (Grep/Glob) for an existing one serving
the purpose. Creating a near-duplicate anyway requires a `log.md` line naming
the closest existing candidate and why it doesn't fit. No line, no new module.

## New tests carry intent

Every new test opens with a 1–2 line comment: the FR/NFR number (from
requirements.md) it guards, and what real flow breaks when it fails. Example
shapes — a UI app: `// FR-2: checkout total; breaks: user charged wrong amount`;
a pipeline: `# NFR-1: at-least-once delivery; breaks: dropped events on retry`;
a data system: `-- FR-1: query returns only caller's rows; breaks: tenant leak`.
A test without a written reason to exist is not done.

Never weaken or delete an existing assertion to make a check pass. If an
assertion is genuinely wrong, the `log.md` entry must engage with why the
test's written intent no longer holds — verify reconciles every assertion
change against log.md.

## `[P]` fanout (parallel tasks)

Tasks marked `[P]` may run as parallel subagents. Subagents start with fresh
context — no drift, but no knowledge either — so each subagent prompt must
carry exactly its slice, verbatim:

- its ledger line (goal / guards / files / done-when),
- the `design.md` section it implements (the text, not a pointer),
- the reuse-survey rows it may consume,
- the impact-map rows it touches.

Constraints on every subagent: it never creates a shared component (shared
components are their own serialized tasks, already sequenced earlier in the
ledger — if one is missing, that's Blocked, not a thing to improvise); it never
spawns subagents; it reports its done-when output back. You (the parent) run
steps 3–5 of the protocol on each result before ticking.

Non-`[P]` tasks run inline. Do not fan out serial work.

## Blocked means blocked

A task that can't proceed as designed — missing decision, contradictory
requirement, absent shared component — stops the pipeline. Name the blocker,
append one `log.md` line, and surface it to the operator. Never silently work
around it, stub it "for now", or reorder past it without saying so. Rework of
an earlier stage goes through
`sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" set-stage <stage>`.

The same applies to a gate denial you believe is a false positive: surface
the denial verbatim, say why you think it misfired, and wait for the
operator. Never rename, relocate, or re-route the work so it fits parkAllow
— an allowlist dodge is a gate bypass even when the deny was wrong.

## Scope arrives mid-build

New scope is never absorbed silently into an in-flight task. When the
operator introduces a new FR/NFR mid-build:

1. Append it to `requirements.md` under an `Amended <date>` line — this
   mechanically trips the stale-sign-off flag in the banner.
2. Tell the operator the requirements sign-off is now stale and wait for
   their re-approve keystroke (`approve requirements`) before building it.
3. Add its one-line coverage entry to design.md's requirements-coverage list
   and a new ledger task to `tasks.md` (stale design → same re-approve path).
4. One `log.md` line: `<date> scope amended: <FR/NFR> — new task N`.

Then resume the per-task protocol; the in-flight task finishes as designed.

## Deferring a task

Only on an explicit operator decision — never propose-and-self-approve. When
the operator signals time pressure, present 2–3 concrete cut lines as a
structured question, each option naming what degrades; the chosen cut is a
scope answer, and the cadence rule applies — record it, then stop.

Mark the deferred task `- [~]` (keep its line), add one indented line
`deferred: <why> — follow-up: <where it is tracked>`, flip its requirement's
design.md coverage line to `deferred: <pointer>`, and append one `log.md`
line. `[~]` drops out of the banner's task count; verify reports the
requirement as deferred and ship's review treats recorded deferrals as
accepted risk, so the vocabulary must be exact. Two footnotes:

- Flipping the coverage line stales the design sign-off. Say so IMMEDIATELY
  and name the keystroke (`approve design` to re-sign the bookkeeping edit)
  — never leave it for the banner to surface later.
- A deferral covering only the VERIFICATION of a built capability uses
  `deferred-verification: <why> — evidence pending: <pointer>` and leaves
  the coverage line as-built — deferring the evidence is not cutting the
  capability.

## The running instance

The operator evaluates against a live instance throughout the build — a
first-class artifact, not a side effect. Every guarantee here degrades
gracefully to "the operator gets the command."

- **Boot it early.** T1 is the walking skeleton (design's convention);
  `scripts/checks/t1.sh` is the one idempotent boot/refresh command
  (kill port → rebuild → boot). Prereqs it needs (env vars, service start
  commands, log-noise filters) go in `.janus/env.md` — repo-level, create
  if absent, ≤10 lines; session memory doesn't travel with the repo, and
  handoff references this file instead of copying it.
- **Eval card per tick.** After ticking, one line for the operator: what
  landed → what's now testable → the exact probe command. At a cluster
  boundary, the fuller version: announce the rebuild/reboot and list
  everything that works now.
- **Current before testable.** Never invite testing of X against a process
  that predates X. Refresh the instance first, or hand over the refresh
  command — and say plainly whether the running instance includes the
  change yet.
- **No in-flight leak.** Run the operator-facing instance WITHOUT
  auto-reload (nodemon/vite/debug servers redeploy on save — half-written
  code would reach the operator mid-task); promote by restarting at task
  completion. If reload can't be disabled, say so: their instance then
  tracks saves, not ticked tasks.
- **Their sessions are theirs.** ANNOUNCE before any restart or state
  flush that would kill live operator sessions — never yank a server they
  are using.
- **Reported failures reconcile against the design first.** Show them the
  contract line and their own output; open rework only when behavior
  contradicts the DESIGN, not the operator's expectation.

## Code style

Match the surrounding repo's conventions — naming, structure, test framework,
formatting. Comments only for constraints the code can't express (why, not
what). No headers, banners, or attribution.

## Cluster boundaries

At a natural task-cluster boundary (a shared component landed and its
consumers are done; or several tasks ticked in one session), suggest
`/janus:handoff` followed by an operator `/clear` — short sessions don't
drift, and the ledger makes resuming cheap.

## Ending every response

End by naming the next concrete action: the next ledger task ("next: task 4 —
<goal>"), `/janus:handoff` + `/clear` at a cluster boundary, or — when every
box is ticked — `/janus:verify`.
