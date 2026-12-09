# Benchmarks

This document reports the most recent measurements of the plugin:

- **Calibration** runs each agent on a set of problems with known answers, before the agent is used inside the plugin.
- **A live run** tests the whole plugin on a real change, in a real Claude Code session.

## Method

| Item | Value |
|---|---|
| Dates | 2026-12-08 and 2026-12-09 |
| Platform | Linux under WSL2, Claude Code 2.1.339 and 2.1.340 |
| Currency | US dollars, at Anthropic's list prices |
| Meter accuracy | Within 0.06% of Claude Code's reported cost, across 110 calibration sessions |
| Test suite | About 760 tests, covering the original requirements and defects found during the build |

## Calibration

A harness runs each agent on every item in its set. The agent gets the same instructions, model, and effort it gets inside the plugin. The harness then scores each result in code, with no model involved.

### Builder

The builder writes the code and tests for one task. It runs on Haiku 5.5 at low effort.

The set has 10 small tasks on synthetic repositories: 4 in Python, 4 in JavaScript, and 2 in Java with Gradle. One task, for example, asks for `toRoman(n)` that handles 1 to 3999 and rejects anything else. A task passes when the builder reports done, edits only the files its task allows, and passes the visible checks and a set of hidden tests.

| Measure | Result |
|---|---|
| Score | 10 of 10. The pass mark is 8. |
| Cost of the run | 0.029 USD |
| Turns per task | 6.9 on average |
| Starting prompt | 6.2k to 6.7k tokens |
| Longest task | 15.5 seconds |

Each task supplies the code it needs and a precise contract, as the plugin's orders do. The set therefore shows little about where the model starts to fail.

### Judge

The judge reads one task's diff and decides whether it meets the task's requirements. It runs on Sonnet 5.5 at low effort.

The set has 20 diffs: 8 correct solutions, 2 that correctly leave out work marked out of scope, and 10 with one planted bug each. An item passes when the verdict is right and cites evidence that can be checked. That evidence is a command, or a requirement plus a file and line in the changed code.

Earlier runs of the set led to two details in the judge's instructions:

- **Each diff line carries its line number in the file.** Without these numbers, the judge cited a line's position in the diff. Correct verdicts then failed the evidence check, because the cited line didn't match the file.
- **The judge checks each requirement's boundaries**: zero, empty input, out-of-range values, and invalid input. One planted bug was `toRoman(0)` returning an empty string, because the guard was `n < 0` instead of `n < 1`.

| Measure | Result |
|---|---|
| Score | 20 of 20 in each of three runs. The pass mark is 16. |
| Cost per run | 0.30 USD, then 0.13 USD twice with a warm prompt cache |
| Cost per verdict | About 0.0065 USD |
| Turns per verdict | 2.4 on average |

With the same instructions, Haiku 5.5 scored 20, 19, and 19. It missed the zero boundary in two of three runs, so the judge runs on Sonnet.

### Reviewer

The reviewer reads a spec before anything is built and asks about what the spec leaves open. It runs on Opus 5.5 at medium effort.

The set has 5 short specs, each with 4 planted gaps. A gap is a missing rule, an unhandled case, or a risky step with no safeguard. A gap counts as found when one of the reviewer's questions names its location and uses one of its key words. A high-severity question that matches no gap counts as noise.

| Measure | Result |
|---|---|
| Gaps found | 17 of 20. The pass mark is 16. |
| Noise questions | 2. The limit is 3. |
| Cost | 0.64 USD for the set, about 0.13 USD per spec |
| Per spec | 4.2 turns and about 35 seconds on average |

The reviewer missed these gaps:

- How to roll back after renaming a database column
- What safeguards a nightly job that deletes data should have
- Who may export customer email addresses, and whether they are masked

A test checks the scoring rule itself. Under the rule, a reviewer that asks every kind of question about every requirement finds none of the gaps.

## Live run

The most recent live run took one feature from prompt to commit on a small Python repository. It covered the spec challenge, `Observe:` and `Keep:` checks, ownership, a ratchet with an existing finding, and the judge.

### Setup

| Item | Value |
|---|---|
| Repository | `app`, a small Python package with two modules: `app/main.py` and `app/text.py` |
| Approved checks | `test`, which runs the unit tests, and `lint`, a ratchet |
| Existing finding | `lint` reports every `TODO` comment, and `app/main.py` has one |
| Request | Add `shout(text)`, which normalizes whitespace, upper-cases, and appends one `!`. Add `python3 -m app shout <words>`. Reuse the existing normalizer. Keep `run()` returning `app`. |
| Preset and grant | Standard, with a slice grant |
| Main session | Haiku |
| Cards | Answered by a driver script, which picks the recommended option |

### Result

The run went from the intake card to the commit in about 8 minutes and cost 0.83 USD. The following table lists what happened at each gate:

| Gate | What happened |
|---|---|
| Spec | The planner wrote 5 requirements, 2 of them `Keep:` requirements for `run()` and the normalizer. The reviewer's challenge asked 2 questions, about usage errors and input that already ends in `!`. It ruled a third, low-severity question by its recommendation. The spec grew to 7 requirements. |
| Design | The delta changed two owners and added one, `CliEntry`. The reviewer asked which owner holds the new test files. After that answer, the planner split the work into 3 tasks. |
| Before work | The planner wrote 13 acceptance checks. The 10 `Observe:` checks failed on the untouched code, and the 3 `Keep:` checks passed, as required. |
| Each task | `lint` exited 1 on every task because of the old `TODO`, and passed each time with no new finding. No definition landed outside its owner. The judge approved two tasks. It raised a concern on the third, whose tests covered only `shout`, because the CLI tests belonged to the next task. A concern doesn't stop the run. |
| Slice close | All 13 acceptance checks passed, and the ratchet found nothing new. Every requirement was marked met. |
| Reviews | The final review for unrequested work found nothing. |
| Commit | One commit on `feature/add-a-shout-text`, with 4 files and 91 added lines. The main checkout and the old `TODO` were untouched. |

Spend by agent was planner 0.47 USD, reviewer 0.27, judge 0.05, main session 0.03, builder 0.007, and cartographer 0.004.

### Defects found

The attempt before this one parked at design, after 1.07 USD:

| Defect | Fix |
|---|---|
| Two designs in a row broke rules the plugin enforces but the planner's instructions didn't state: an owner description over 160 characters, and `owns` naming files that don't exist yet | The planner's instructions now state both rules |

### Known gaps

- **Commit message.** On a single-repository feature, the drafted subject is the request text, cut at the length limit. In this run, it stopped mid-phrase. You can replace it with `set message:` before you commit.
- **Ownership.** No task tried to define code outside its owner, so the ownership check passed without being tested on a violation.

## Cost

| Item | USD |
|---|---|
| Builder calibration | 0.029 |
| Judge calibration, three runs | 0.56 |
| Reviewer calibration | 0.64 |
| Live run, including the parked attempt | 1.90 |
