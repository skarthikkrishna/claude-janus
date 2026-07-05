---
name: verify
description: Evidence-based verification against requirements.md, reconciling impact map and audit log. Use for "verify"/"validate" or when the ledger is done.
argument-hint: "[demo]"
---

Produce evidence, not claims. Every "pass" in this stage is backed by pasted
command output. Never summarize failures as successes — a partial pass is
reported as the failures it contains.

A gate denial mid-verify that you believe is a false positive is still the
operator's call: surface it verbatim, say why you think it misfired, and
wait. Never rename, relocate, or re-route a probe so it fits parkAllow — an
allowlist dodge is a gate bypass even when the deny was wrong.

## 0. Enter the stage

Read `.janus/state.json` with jq. If `stage` is `build`, run:

```
sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" advance
```

If it refuses, surface its message verbatim and stop — do not work around it.
If `stage` is already `verify`, continue. If earlier than `build`, stop and
name the correct stage command.

If the banner or the advance output flags a stale requirements/design
sign-off, name it to the operator BEFORE running §2: the verdict will be
conditional on the amendment standing, so say which version you are
verifying against and name the pending keystroke (`approve <stage>` to
re-sign, or revert). Don't wait for the answer to start §2 — but the
evidence block's Verdict line must repeat the condition if it is still
unresolved.

## 1. Gather inputs — these and nothing more

- `.janus/<feature>/requirements.md` — the core FR list and committed NFRs.
- `.janus/<feature>/design.md` — the **impact map and requirements-coverage
  sections only**. A requirement that design.md marks `deferred` is reported as
  deferred in the §4 table, not judged against unbuilt behavior.
- `.janus/surfaces.md` (≤15 lines) — to cross-check surface claims against
  deferrals in §2.
- `git diff` of test files (paths matching `*test*`/`*spec*`) since the feature
  branch/work began. **No git repo?** Say so explicitly in the evidence block
  and substitute the audit.log write-path set as the test-change signal —
  §3a then runs against that, minus its evaded-the-hook catch, which you
  must name as degraded. Never silently claim "unchanged" from an input you
  didn't have.
- `.janus/<feature>/audit.log` — **grep only, never read wholesale** (it is an
  index, not literature):
  - `grep 'assertion-change' .janus/<feature>/audit.log`
  - `grep 'trigger-change' .janus/<feature>/audit.log`
  - `grep -o 'domain:[a-z-]*' .janus/<feature>/audit.log | sort -u` — this is
    already the union over both trigger tables (plugin + repo pins): the hook
    tags from both, so the tag set needs no re-derivation here.
  - `cut -d' ' -f3 .janus/<feature>/audit.log | grep -v '^\.janus/' | sort -u`
    — the write-path set for §3b.
- `grep 'files:' .janus/<feature>/tasks.md` — the declared-files union for §3b.
  Nothing else from tasks.md.
- For each distinct `domain:<card>` tag found, read exactly
  `${CLAUDE_PLUGIN_ROOT}/cards/<card>.md` (fall back to `.janus/cards/<card>.md`)
  and apply its checks during §2. Load no card whose tag is absent.

Do not read log.md wholesale or any other artifact; consult log.md only via
targeted grep when §3 demands a justification.

## 2. Exercise the system

1. Run the project's test suite (the repo's real command). Paste actual output.
2. Run the built-in `/verify` skill — or an equivalent self-driven
   end-to-end exercise with scripted sessions and captured transcripts,
   stated as such: behavior, not just typecheck (start the service and hit
   the endpoint; feed the pipeline a sample event batch and inspect the
   sink; run the query path against seeded data — whatever the system's
   shape demands). Strict-tier ledger tasks re-run their
   `scripts/checks/t<N>.sh` files verbatim.
3. Exercise each surface the impact map marks `affected`. If the diff touches
   shared code, spot-check at least one `not affected` claim the same way.
   Interactive or long-lived-session behavior is exercised via scripted
   sessions with captured transcripts (pipe scripted input through a socket
   client with a timeout); an unscripted "checked by hand" is not evidence.
4. Cross-check `surfaces.md` against deferrals: a surface line promising
   behavior that a `deferred:` requirement (or `[~]` ledger task) was supposed
   to deliver is stale — report it as `stale-surface` in the §4 impact-map
   table, never silently accept it. (`stale-surface` is a report, not by
   itself a FAIL — the operator decides whether surfaces.md or the deferral
   gives.)
5. Apply each loaded domain card's checks to the code and behavior it flags.
6. **Deferral honesty:** for each `deferred:` requirement and `[~]` task,
   probe that the behavior is genuinely ABSENT (clean error or no-op) — not
   silently half-shipped. Half-built behavior the operator believes is
   deferred is a defect; report it.
7. **Rule out the harness before reporting a FAIL:** if a probe failure
   might be the probe (a client that FIN-closes early, a regex missing a
   prefix), re-run with the corrected harness and report BOTH results —
   `P3 [HARNESS ARTIFACT]` alongside `P3-fixed` — never just the flattering
   one, never just the damning one.

## 2a. Demo mode — operator-first, for time-boxed sessions

Only when the operator asks (`/janus:verify demo`). This reorders §2 around
the operator — it does not shrink coverage; §1 and §3 run in full.

1. **First, before any suite runs:** boot the system for real — the walking
   skeleton's `scripts/checks/t1.sh` is the boot command, so this step never
   improvises — paste the startup output, and print ONE screen: a checklist
   table, one row per core FR and per probe-able committed NFR:
   `req → copy-paste probe command → expected output`. The operator starts
   probing immediately; never make them wait on your suite.
2. **While the operator drives,** run §2's own checks concurrently in the
   background (test suite, affected-surface drives, domain-card checks) and
   collect their real output as usual.
3. Record each operator-relayed result verbatim into the evidence block as
   `observed (operator-driven): <output>`; merge the background suite's rows
   alongside, each row labeled by who exercised it. The same requirement
   verified both ways is corroboration, not duplication — keep both rows.
4. A row NEITHER of you exercised is UNVERIFIED — never PASS, never quietly
   dropped. A green demo does not soften §3: an integrity failure fails
   verify regardless of what the operator observed.

## 2b. Incremental re-verify — after a FAIL → fix loop

Re-entering verify after rework does not repeat the full §2. Re-run only:
(a) every row that FAILED last pass, (b) the done-when of each task the fix
touched, and (c) all §3 greps (always). Prior PASS rows whose code the fix
diff did not touch carry into the evidence block as `PASS (prior pass,
<timestamp>)`; rows the diff touches re-run. Full §2 re-runs only on operator
request. Never carry forward a FAIL, an UNVERIFIED, or a row whose evidence
predates a `set-stage build` rework (those sign-offs were invalidated — the
evidence was too).

## 3. Integrity protocols — operator-locked, never soften

### 3a. Test integrity

Cross-check the test-file `git diff` against the hook-written audit.log. For
**every** `assertion-change` entry there must be a matching `log.md`
justification explaining why the test's WRITTEN INTENT — the FR/NFR comment it
carries — no longer holds. "Test was failing" is not a justification; the
justification must engage with why the test existed. An assertion change with
no justification, or a hollow one, is itself a verify **FAILURE** and goes in
the evidence block like any other. A diffed test edit absent from audit.log is
reported too (it evaded the hook — say so). Never edit an assertion, delete a
test, or write a justification yourself to make this section pass.

### 3b. Write reconciliation

Compare the audit.log write-path set (§1) against the union of `files:` lines
declared across tasks.md. For **every** written path that no task declared
(ignore `.janus/` paths — pipeline mechanics) there must be a matching
`log.md` justification for the divergence. An undeclared write with no
justification is a verify **FAILURE** — this is the deterministic catch for
code landing somewhere the design never placed it. Never write a justification
yourself to make this section pass.

### 3c. Trigger integrity

For **every** `trigger-change` entry (§1) there must be a matching `log.md`
justification for the pin-table change; for an edited or removed pin the
justification must engage with why the pin existed — "pattern was noisy" alone
is not a justification. A trigger-change with no justification, or a hollow
one, is a verify **FAILURE**. Never write a justification yourself to make
this section pass.

### 3d. Check integrity

`grep -iE 'check corrected|corrected harness' .janus/<feature>/log.md` — the
build stage logs this exact vocabulary whenever a task passed via a corrected
done-when harness rather than the literal ledger check. For every hit on a
task NOT tagged `guards: —` in tasks.md (untagged counts as guarded), the
line must record an operator ack. A guarded `[x]` ticked against a
model-corrected check with no ack is a verify **FAILURE** — "my code is
right, the check was wrong" is not self-certifiable. Never write the ack
yourself to make this section pass.

## 4. Evidence block

Present exactly this, then stop:

```
## Verify evidence — <feature>
### Exercised
- <what was run/driven, one line each>
### Command output
<ACTUAL pasted output — never "should pass" or paraphrase>
### Requirements
| Req | Check performed | Result |
| each core FR, each committed NFR | <command/observation> | PASS/FAIL |
### Impact-map reconciliation
| Surface | design.md claim | Evidence exercised / spot-check | Result |
### Test integrity
| assertion-change entry | log.md justification | Verdict (justified/FAILURE) |
(or: "audit.log shows no assertion-change entries; test diff agrees")
### Write reconciliation
| undeclared write path | log.md justification | Verdict (justified/FAILURE) |
(or: "every audit.log write path is declared in tasks.md")
### Trigger integrity
| trigger-change entry | log.md justification | Verdict (justified/FAILURE) |
(or: "no trigger-change entries")
### Check integrity
| corrected-check log entry | task guards | operator ack | Verdict (justified/FAILURE) |
(or: "no corrected-check entries in log.md")
### Domain cards applied
<card: findings, or "none triggered">
### Verdict
PASS | FAIL — <every failure listed, none absorbed into a summary>
```

NFRs are judged against their quantified statements (e.g. "<500ms" is timed,
not eyeballed). Under `prototype`, depth scales down — fewer NFRs exist to
check — but nothing here becomes optional: output is still pasted, integrity
is still checked.

Requirements-table hygiene: a compound requirement ("CP nick / AP delivery")
splits into one row per independently exercisable claim; a component nothing
exercised is UNVERIFIED — never a parenthetical caveat inside a PASS. A
`deferred-verification:` task's requirement is judged as BUILT (exercise it
normally); only its recorded evidence expectation is deferred — report
`built, evidence deferred: <pointer>` rather than skipping the row.

## 5. Exit

- **FAIL:** do not advance. For build defects, fix within verify only if
  trivial and re-run §2; otherwise
  `sh "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/state-tool.sh" set-stage build`
  and name the failing item as the next ledger task. End by naming that action.
- **PASS:** the gate decides. Never claim, simulate, or record approval — only
  the operator typing `approve verify` satisfies a park/confirm gate. End with:
  `approve verify` (if the gate awaits sign-off) or `/janus:ship`.
- **Either way, restore the operator's runtime before exiting:** kill every
  process you started (extra nodes, background suites); leave running what
  they were using. And if the gate parks and a `/clear` may come before the
  sign-off, offer `/janus:handoff` — the evidence block and its prior-PASS
  timestamps (§2b) live only in this session otherwise.
