<img src="assets/lockup.svg" alt="janus logo: a row of pipeline stages, two done and held at an orange gate, three dimmed until sign-off" width="430">

Janus, named after the Roman god of transitions, is a Claude Code plugin I'm trying to build that moves agent-written changes through a fixed set of deterministic and cognitive gates that require operator review and control. The broader intent here is to have a harness that I can reliably lean on when trying to do agentic development.

## Motivation

I tried several agent harnesses before writing this one. They used more tokens than I wanted. The last one I used loaded about 11k tokens of instructions into every session.

They also didn't fit how I work. I think about changes at two sizes: a quick fix, and a feature I want designed before it's built. My work spans several repositories, and I want to decide when anything gets committed.

Some of the more robust harnesses had a heavier reliance on prose. And a model can talk itself out of a verbal instruction (as I saw time and again). I wanted gates that hooks and tools check, so approvals don't depend on the model.

I was also curious how complex a harness like this gets when one person builds it.

## Prior art

I borrowed ideas from these projects:

- [Spec Kit](https://github.com/github/spec-kit): one clarifying question at a time, and four ways a build can diverge from its spec.
- [Squad](https://github.com/github/squad): approvals bound to a hash, and a reviewer who is never the author.
- [AWS AI-DLC](https://github.com/awslabs/aidlc-workflows): an engine that returns one next step, and verification commands a person approves.
- [Superpowers](https://github.com/obra/superpowers): one implementer per task, followed by a fresh reviewer.
- [bmad-loop](https://github.com/bmad-code-org/bmad-loop): a task is done only when an event and passing checks say so.

## Getting started

### Install

You need the following:

| Requirement | Version |
|---|---|
| Claude Code | With plugin and hook support |
| Python | 3.11 or later, standard library only |
| git | 2.29 or later |
| Operating system | Linux. Tested only under WSL2. |

[universal-ctags](https://github.com/universal-ctags/ctags) is optional. The plugin installs nothing. On WSL2, keep your repositories on the Linux file system, not under `/mnt/c`.

From a clone of this repository, run:

```sh
claude plugin marketplace add /path/to/claude-janus
claude plugin install janus@claude-janus --scope user
janus doctor
```

### Quickstart

Start Claude Code in a repository, or in a folder that holds several. Then type:

```
/janus make greet return hello instead of hi
```

Answer the cards as they appear:

1. On the register card, choose `Register these`.
2. On the intake card, choose `Small fix`.
3. On the setup card, review the proposed checks and choose `Approve`.
4. On the diff card, choose `Approve and commit`.

Type `status` to see where the change stands, or `stop` to end the run.

## Workflow

<img src="assets/feature-path.svg" alt="Feature workflow: spec, then the challenge and spec cards; one design, then the plan card; each slice builds its tasks through builder, checks, and judge, then close runs the acceptance checks and ratchets; the slice card opens the next slice or leads to the commit" width="720">

Orange bars are gates. Agents do the work between them. A gate waits for your answer on a card, or passes on criteria you approved earlier.

- A **small fix** goes from the intake card to a builder, the repository's checks, and the diff card.
- A **feature** gets a spec, one design, and one or more slices. A slice is a group of tasks in one repository.
- If something fails, the run stops with a card of options.

The plugin keeps its state under `~/.janus`, never in your repository. It never pushes.

## Evaluation

The plugin checks the work at three points:

| When | What runs |
|---|---|
| Before any code is written | Each acceptance check runs on the untouched code. A check for new behavior must fail there. |
| After each task | The approved checks, a file-ownership check, and a judge agent if the preset uses one |
| When a slice closes | The acceptance checks, linters as ratchets over the whole change, and a table of requirements met |

A ratchet passes when a change adds no new finding, even if the repository already has some.

Each agent was calibrated on problems with known answers. The judge scored 20 of 20 in three runs. One live feature run went from the intake card to the commit in about 8 minutes, for 0.83 USD. [Benchmarks](BENCHMARKS.md) has the details.

## Documentation

- [How it works](HOW-IT-WORKS.md) covers stages, cards, checks, and the state the plugin keeps.
- [Benchmarks](BENCHMARKS.md) reports the most recent calibration and live run.
- [Contributing](CONTRIBUTING.md) covers the test suite and code conventions.

## License

MIT. Created by Karthik Krishna Subramanian ([skarthikkrishna](https://github.com/skarthikkrishna)). See [LICENSE](LICENSE).
