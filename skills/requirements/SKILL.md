---
name: requirements
description: Elicit FRs, NFRs, entities, and the API contract into requirements.md. Use at the requirements stage, or to define/scope what a feature must do.
---

## Preconditions

Read state:

```
jq -r '{feature, stage, preset}' .janus/state.json
```

If `stage` is not `requirements`, say so, do nothing else, and point to
`/janus:status`. If the file is missing, point to `/janus:init`.

## Ground rules

- **Inputs:** operator answers + `state.json`. Read nothing else — no codebase
  scans, no other artifacts. Requirements come from the operator, not the repo.
- **Write incrementally** to `.janus/<feature>/requirements.md`: append each
  section as soon as its conversation settles, never in one dump at the end.
  Teeth: the first Write may contain only sections whose conversation has
  actually happened; sections 4–6 (entities, API, data flow) are each SHOWN
  in the chat before they land in the file. A six-section first Write is the
  fait-accompli this rule exists to prevent.
- **Never skip a section silently.** An omitted section is written as
  `N/A: <reason>`.
- **Unresolved state lives in the artifact, not the conversation.** A section
  blocked on an operator disposition is written with an explicit
  `⚠ OPEN: <question>` marker and updated when decided — it must survive a
  `/clear`.
- **Depth scales with preset.** `prototype`: ~10 lines total — core FRs, 1–2
  quantified NFRs, entity list; sections 3/5/6 usually `N/A`. `standard`/`strict`:
  full structure below. Ceiling for everyone: 120 lines + 10 per core FR (150
  at the default core of 3) — the banner flags overage mechanically; trim
  verbosity, never scope, to get back under. Below the floor is undocumented
  slop; above the ceiling is bureaucracy.
- **Scope dispositions are the operator's.** Adding an FR, cutting one below
  the line, deferring, or trading one for another is decided by an operator
  answer — never resolve your own scope question, however obvious the answer
  looks. Ask, then wait. This covers FR-level cuts exactly as much as big
  calls like language or stack.
- Open by inviting a free-text brief ("paste anything you already have — a
  spec, notes, test cases"); an operator with a prepared brief should never
  be funneled through multiple-choice. Then ask targeted questions for the
  gaps, a few at a time — not a form to fill. Never re-ask what the operator
  already answered.

## Elicitation — this exact order

### 1. Functional requirements
"Users/clients should be able to …" statements. Interview like a product owner:
"does the system need to do X?", "what happens when Y?", "who besides the end
user touches this?". Then **force prioritization to a small core set** — a
long undifferentiated list is an anti-pattern. Default core is 3 FRs; the
operator sets the size ("all five are core" is a legitimate answer — it just
costs lines and wall-clock, say so once and comply). Everything else goes
under a `Below the line` heading: parked, one line each, explicitly out of
scope for this feature. Number the FRs (FR1…) — later stages reference them.

### 2. Non-functional requirements
"The system should be …" statements — **quantified and in-context** ("search
p95 <500ms", not "low latency"; "survives loss of one node", not "reliable").
Walk this checklist with the operator and commit to the **3–5 that matter for
this system** (note the rest as not driving the design): CAP posture
(consistency vs availability), environment constraints, scalability shape
(bursty? read- vs write-heavy?), latency on the paths that matter, durability,
security, fault tolerance, compliance. Number them (NFR1…).

### 3. Capacity estimation
Default: `N/A: no quantity here changes the architecture.` Do the math **only**
when a number picks between designs — e.g. does the click-event stream fit one
aggregator node or must it shard; does the dataset fit in memory. If you do it,
show the arithmetic and the decision it settles, nothing more. If the
operator's answer changes the numbers without resolving the contradiction,
redo the arithmetic and ask again — a reshaped envelope is not a disposition.

### 4. Core entities
The nouns the API exchanges and the system persists — a first-draft list with
one line each, **not a schema**; fields come later in design.

### 5. API / system interface
The contract that satisfies the FRs — check each FR is reachable through it.
Default REST; deviate (GraphQL/RPC/WebSockets/queue contract) only with a
stated reason written next to the choice. Endpoints derive from the entities.
**Identity comes from auth (token/session), never from request bodies** — no
`userId` parameters the client asserts about itself.

### 6. Data flow
Only for pipeline-shaped systems (ingest → transform → sink): list the stages
and what moves between them, one line per hop. Otherwise `N/A: not
pipeline-shaped.`

## Artifact shape

```markdown
# Requirements — <feature>
## Functional requirements   (FR1…, then "Below the line")
## Non-functional requirements   (NFR1…, quantified)
## Capacity estimation
## Core entities
## API / system interface
## Data flow
```

## Exit — the confirm conversation

When all six sections are written:

1. Present `requirements.md` to the operator in full and invite challenges —
   walk the core FRs and each committed NFR, asking "is this the cut line?".
   Amend the file as the conversation moves.
2. State plainly which committed NFRs `verify` will and will not be able to
   prove in this environment (functional behavior: yes; a 5M-connection or
   partition-tolerance claim on a laptop: no) — the operator signs knowing
   what the evidence can cover.
3. The gate is satisfied **only** by the operator literally typing
   `approve requirements`. Never claim, simulate, record, or infer approval.
   Wait indefinitely; silence is never consent. While waiting you may refine
   the file on request.
4. Once the banner shows the sign-off (the banner is the record — never
   announce "sign-off recorded" yourself), run:

   ```
   sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" advance
   ```

   If it refuses, surface its message verbatim and stop — never work around it.

Downstream stages treat this file as the source of truth; `verify` checks
against it. Post-approval amendments are expected, not forbidden — they are
flagged as stale in the banner/status, and the operator re-approves.

End every response by naming the next concrete action: the next unanswered
question, `approve requirements`, or `/janus:design` after a successful advance.
