# How it works

This document explains the plugin from the basic concepts to the internals. It starts with the small fix, then covers features, evaluation, cards, and enforcement. A reference for commands and state is at the end.

## Concepts

The rest of this document uses the following terms:

| Term | Meaning |
|---|---|
| Operator | You. You open gates on cards, and you set the criteria under which some gates pass without a card. |
| Main session | The Claude Code session you type in. While bound to the plugin, it runs `janus` commands, starts the agents the plugin names, and shows the plugin's cards. |
| Change | One piece of work, sized as a small fix or a feature. Each change has a slug and its own ledger. |
| Stage | Where a change is in its workflow, such as `build` or `diff_review`. |
| Card | A question the plugin puts on screen through Claude Code's `AskUserQuestion` tool. You answer by choosing an option. |
| Gate | A point where a change stops until a condition holds. Deterministic gates are checks in code. Cognitive gates are your answers on cards, or agent reviews. |
| Park | A stop with a reason and a card of options. Every park card includes `Abandon`. |
| Task | One unit of work for one builder agent. |
| Owner | A named part of a repository's code, with its files and the names it exposes. A repository's owners form its ownership map. |
| Slice | A group of tasks in one repository. |
| Acceptance check | A command with an expected exit code, and optionally expected output, that shows a requirement is met. |
| Ratchet | A check, such as a linter, that passes when a change adds no new finding. |
| Order | The compiled instructions for one agent's step. |
| Ledger | The append-only event log that holds a change's state. |

## Small fix

A small fix is a change to one repository, of at most 5 files and 150 changed lines.

<img src="assets/small-path.svg" alt="Small fix: /janus, then the intake card gate, then a builder in a worktree, the approved checks, and the judge under the Strict preset, then the diff card gate, then the commit" width="720">

A small fix moves through these stages:

| Stage | Moves on when |
|---|---|
| `setup` | You approve the setup card. This stage runs only the first time the plugin works in a repository. |
| `prepare` | `janus prepare` fetches the base branch, creates a worktree, runs the first check, and records each ratchet's baseline |
| `build` | The builder reports done, its changes stay inside its files, and the approved checks pass |
| `diff_review` | You answer the diff card |
| `ship_prep` | A commit appears on the branch, and its tree matches the tree the plugin checked |
| `done` | |

On the setup card, the plugin proposes checks it found in the repository's build files. Each check is an exact command line, stored by hash once you approve it.

The diff card shows the change and a commit message drafted from the repository's history:

<img src="assets/diff-card.svg" alt="The diff card: 8 files, +73 −1, on feature/fix, a list of changed files, the commit message Return hello, and four options: Approve and commit, Approve, Request changes, Park" width="560">

| Option | Result |
|---|---|
| `Approve and commit` | The plugin commits on the feature branch, with your git identity and the repository's commit hooks |
| `Approve` | You make the commit yourself |
| `Request changes` | Your next message goes to the builder as a note |
| `Park` | The run stops without a decision |

A change over the size limit parks with the reason `resize`. Its card offers to raise the limit for this change, or to continue as a feature. Work already built stays in the worktree.

By default, the builder works in a git worktree under `~/.janus`. When the intake card offers `Here, on <branch>`, you can choose to work in your checkout on the current branch instead.

## Features

A feature moves through these stages: `spec`, `design`, `build`, `slice_ready`, `ship_prep`, `awaiting_external`, and `done`. The last two repeat for each repository.

<img src="assets/feature-path.svg" alt="Feature workflow: spec, then the challenge and spec cards; one design, then the plan card; each slice builds its tasks through builder, checks, and judge, then close runs the acceptance checks and ratchets; the slice card opens the next slice or leads to the commit" width="720">

A feature answers three questions in order. A card closes each one:

| Question | Written by | Checked in code | Card |
|---|---|---|---|
| What to build | The planner writes the spec | Every requirement has an id and an example | `spec` |
| How to build it | The planner writes the design | Coverage, one owner per task, paths inside the owner | `plan` |
| Was it built well | Nothing to write | Acceptance checks, ratchets, ownership, traceability | `slice` or `ship` |

### Spec

Each requirement is one line, `R<n>: <statement>`. Each example of the requirement is a line under it, with one of three prefixes:

| Prefix | Meaning | Example |
|---|---|---|
| `Observe:` | New behavior that a command, or a step in the running app, can show | "`mytool export --format csv` prints `id,name` first" |
| `Keep:` | Behavior that works today and must still work afterward | "`run()` still returns `app`" |
| `By eye:` | Something only a person can judge | "Error messages read plainly to a non-engineer" |

The spec ends with `## Out of scope`. Items listed there aren't requirements.

Under the Standard and Strict presets, the reviewer agent challenges the spec first. The challenge card shows at most 3 questions at a time, each with a recommended answer. You then approve the spec on the spec card.

### Design

The planner designs the whole feature once. It writes five files:

| File | Contents |
|---|---|
| `design.md` | The approach, in prose |
| `delta.json` | Ownership changes: each concept is `new`, `changed`, or `mapped` |
| `tasks.jsonl` | Tasks. Each names one owner, the owners it uses, its files, its checks, and the requirements it covers. |
| `slices.json` | Slices, each in one repository. A library comes before the apps that use it. |
| `acceptance.json` | A command for each `Observe:` and `Keep:` example, or a written reason when no command can show it |

An acceptance entry is an argument list with an expected exit code, run without a shell. An entry can name a `start` command for a running app. The plugin starts the app, retries the check once a second until it passes or times out, and then stops the app.

The plugin refuses a design, with one line per problem, unless all of the following hold:

- Every requirement is covered by a task, or by a slice gate such as "the library is released first."
- Every slice has tasks.
- Every task has exactly one owner, and every name it uses has one owner.
- No concept and no path belongs to two owners.
- A new owner gives a reason no existing owner fits.
- A task's files lie inside its owner's files. Test files are exempt.
- A task has at most 8 files, and the delta at most 12 rows.
- Every `Observe:` and `Keep:` example has an acceptance entry.

The plan card shows the tasks, up to 8 lines of ownership changes, and the acceptance checks under `Done when`. For example:

```
New owner   RetryBudget   src/retry/budget.py   counts attempts, refuses past the limit
Changed     HttpClient    now asks RetryBudget before each retry
Uses        Clock, Policy (no second copy)
```

### Grants

A grant is the permission you give on the plan card for the plugin to continue without asking at each task:

| Plan card option | What runs |
|---|---|
| `Approve and run to ship prep` | Every slice, then the ship card. Offered only for designs of 15 tasks or fewer. It never commits on its own. |
| `Approve and run this slice` | One slice, then the slice card |
| `Approve, stepwise` | One task each time you type `go` |

Slice and one-shot grants run as a Claude Code workflow, `janus:slice`. The hook builds the workflow's arguments from the ledger. If the workflow stops early, the plugin starts a fresh one rather than resuming the old run. Any park ends a grant.

### Ownership map

The plugin keeps each repository's map at `knowledge/<repo>/owners.json`, in its own state. The map is built one feature at a time. The first time a feature touches a repository, the cartographer agent maps only the code near the spec.

The plugin reads definitions in Python with the `ast` module. For Java, Kotlin, JavaScript, TypeScript, and Go, it uses universal-ctags when installed, and its own patterns otherwise. A file it can't read is marked unread. When a feature ships, the delta's rows are written into the map.

A builder's order lists the signatures of the owners its task uses, under `USE, DO NOT RE-IMPLEMENT`. It doesn't include their bodies.

## Evaluation

The plugin checks the work at three points: before any code is written, after each task, and when a slice closes.

### Before the work starts

`janus prepare` runs every acceptance check on the untouched code:

- An `Observe:` check must fail, because the behavior doesn't exist yet. A check that already passes tests nothing.
- A `Keep:` check must pass, because it describes behavior that exists today.

A check with the wrong result sends the design back to the planner, with the check named. If `janus prepare` runs short of time, it reports what it finished, and the next call continues.

### After each task

When a builder stops, the hook runs these steps in order:

1. Record the agent's spend.
2. Read the builder's `status.json`.
3. Compare the worktree with the last snapshot, to find every file the builder changed.
4. Check that each new function or class lies in its owner's files.
5. Run the approved checks, including ratchets.
6. Run the built-in scan, if the repository has no duplicate-code tool.
7. Take a new snapshot.
8. Start the judge, if the preset uses one.

The hook records each step in the ledger before starting the next. A killed hook resumes from the last recorded step. A check that would run past the hook's time limit stops and resumes on the next call.

A failed check sends the builder back once, with up to 600 characters of the error. A second failure parks the change.

### Ratchets

A ratchet compares findings, not exit codes. Each line of the tool's output is one finding, with line and column numbers removed. The baseline is what the tool reports on the untouched code. A task passes when it adds no finding beyond the baseline.

The setup card proposes a ratchet only for a tool the repository already configures:

| Build file | Tool | Proposed check |
|---|---|---|
| `pom.xml` | PMD, Checkstyle, SpotBugs | `pmd:cpd-check` (as `duplication`), `pmd:check`, `checkstyle:check`, `spotbugs:check` |
| `build.gradle` | `pmd`, `checkstyle`, `de.aaschmid.cpd`, `com.github.spotbugs` plugins | `pmdMain`, `checkstyleMain`, `cpdCheck` (as `duplication`), `spotbugsMain` |
| `package.json` | A script that runs jscpd | That script (as `duplication`) |
| `pyproject.toml` | ruff, vulture | `ruff check .`, `vulture` |

The setup card names Sonar when it's configured, but the plugin doesn't run it, because a scan needs your server and token.

A repository without a `duplication` check gets the built-in scan. Every line the scan puts on a card starts with `built-in scan:`. The scan reports two things:

- **Duplicates**: six or more added lines that already exist elsewhere in the repository. Spacing, comments, strings, and numbers are ignored. The builder is sent back once.
- **Unused names**: an added function or class that nothing refers to. These never block, because a later task may call them.

To turn the scan off for a repository, set `"hygiene": false` on its record in `workspace.json`.

### Judge

The judge gives one verdict on one task's diff: `approve`, `reject`, or `concern`. It answers two questions:

- Does the diff meet its requirements?
- Does it call the owners its task uses, instead of copying them?

Each verdict cites evidence that can be checked, such as a command, or a requirement plus a file and line in the changed code. A ratchet's exit code is never evidence. A rejection parks the change.

### When a slice closes

After a slice's last task is accepted, the main session runs `janus close`. Closing does the following:

1. Checks each change that other repositories depend on. See [Changes other repositories depend on](#changes-other-repositories-depend-on).
2. For a repository's last slice, runs the acceptance checks on the built code. A red `Keep:` check is reported as a regression.
3. For a repository's last slice, runs each ratchet once more over the whole change.
4. For the feature's last slice, writes the traceability table, `trace.json`. Each requirement is `met`, `failed`, `untested`, or `by eye`.

A red check, a new finding, or an untested requirement goes back to the planner as new tasks, behind another plan card. This happens at most twice per slice. After that, the open items go on the slice card for you to decide.

After the last slice closes cleanly, the reviewer reads the whole change once. It looks only for work that no requirement asked for.

### Presets

You choose a preset on the intake card. The checks in code run under every preset. The presets differ only in which agent reviews run:

| Preset | Judge on small fixes | Judge on feature tasks | Reviewer's challenge | Reviewer's final pass |
|---|---|---|---|---|
| `standard` (default) | no | yes | yes | yes |
| `prototype` | no | no | no | no |
| `strict` | yes | yes | yes | yes |

## Cards and approval

A card has up to 4 questions, with 2 to 4 options each. The following diagram shows how an answer becomes an approval:

<img src="assets/card-check.svg" alt="How an answer becomes an approval: the hook issues the card; the main session calls AskUserQuestion with a placeholder; the PreToolUse hook swaps in the real card and records its hash; you choose an option; the PostToolUse hook accepts it only if four checks hold; then the gate opens" width="720">

Typed text never approves a gate. CLI commands, subagents, permission modes, and scheduled prompts can't approve one either. If you don't answer a card, the gate stays pending until your next prompt.

The plugin uses the following cards:

| Card | Appears | Options |
|---|---|---|
| `register` | The first time in a folder | `Register these`, `Not now` |
| `intake` | At the start of a change | Size, preset, delegation, and where to work |
| `setup` | The first time in a repository | `Approve`, `Not now` |
| `challenge` | After the reviewer reads the spec or the design | Up to 3 questions, then `Accept all recommendations` or `Go through them` |
| `spec` | When the spec is ready | `Approve`, `Request changes`, `Park` |
| `plan` | When the design is ready, or new tasks are added | The three grants, and `Request changes` |
| `diff` | When a small fix is built | `Approve and commit`, `Approve`, `Request changes`, `Park` |
| `slice` | When a slice closes | `Approve`, `Request changes`, `Park`. A repository's last slice adds `Approve and commit`. |
| `ship` | After a one-shot grant | `Commit for me`, `I'll commit`, `Park` |
| `release` | When an app slice waits for a library | `Released`, `Released, no pin change needed`, `Park` |
| `hand_edit` | When the worktree changed between two orders | `Adopt my edit`, `Exclude it` |
| `clean` | After `janus clean` on a finished change | `Remove the work trees`, `Not now` |

Park, recover, restore, confirm, takeover, and abandon cards each have a fixed set of options.

### Gates that pass without a card

Some gates pass on criteria you approved earlier:

| You approve | On | What then passes without a card |
|---|---|---|
| A slice or one-shot grant | The plan card | Each task, when the builder reports done, stays inside its files, the checks pass, and the judge approves if the preset uses one. Any park ends the grant. |
| `Decide reversible things for me` | The intake card | Reviewer questions marked reversible, ruled by the reviewer's recommendation. Questions about migrations, data deletion, or public interfaces are still asked. |
| Nothing | | Low-severity reviewer questions, ruled by recommendation and written into the spec |

The spec, the plan, and the commit always need your answer. Each slice card does too, unless you chose a one-shot grant.

### Status line

In the terminal, a bound session shows one status line. The line ends with the commands you can type next. On other surfaces, type `status` to see it.

<img src="assets/status-line.svg" alt="Three status lines: the builder is working; the diff card is waiting for an answer; the run is parked because the change is over the small-fix limit" width="720">

### Supplying values with `set`

Some values only you can supply, such as a base branch or a commit message. You type them as `set <field>: <value>`. A hook can't tell your typing from a scheduled prompt, so every `set` raises a confirmation card.

## Changes other repositories depend on

Some tasks change code that other repositories use. The plugin tracks each one as an obligation:

| Step | When | What happens |
|---|---|---|
| Predict | The design arrives | Tasks that change exported code in a repository with consumers are flagged |
| Acknowledge | The plan card | Approving the card acknowledges them. `set note:` adds a migration note. |
| Arm | A builder stops | A change wider than the one acknowledged parks |
| Discharge | The slice closes | An approved check, or a `git grep` for each changed name in each consumer. Hits go on the slice card. |

A search never discharges an obligation when the consumers are unknown or outside the workspace.

An app's slice waits in `awaiting_external` until the library change lands. The plugin detects this after a fetch, by ancestry or by a matching patch or tree. You can also confirm it on the release card.

The plugin reads exported names from these sources:

- Java public and protected signatures, marked as low reliability
- JavaScript and TypeScript exports
- Python `__all__`, or public names
- OpenAPI, protobuf, and Terraform variables and outputs
- Declared configuration keys

Each repository's commit message is drafted from its own slices.

## Agents

Five agents do the work. Each one starts with `janus order <token>` and finishes by writing `status.json`.

| Agent | Does | Model and effort | Turn limit |
|---|---|---|---|
| Planner | Writes the spec and the design | Opus, medium | 30 |
| Reviewer | Challenges the spec and design, and reads the finished change for unrequested work | Opus, medium | 25 |
| Builder | Writes the code and tests for one task | Haiku, low | 40 |
| Judge | Gives one verdict on one task's diff | Sonnet, low | 12 |
| Cartographer | Maps the code near a feature | Haiku, low | 30 |

Each order is capped at 1,500 tokens of instructions and 2,500 tokens of inlined code.

## Enforcement

### Hooks

`hooks/hooks.json` sends every hook event to one shell script, `hooks/shim.sh`. In a session that isn't using the plugin, the script exits without starting Python. Otherwise it passes the event to `python3 -m janus.hook`.

Three rules hold throughout:

- Only hook processes write the ledger. The `janus` CLI reads and prints.
- The ledger holds the plan. The main session gets one next action at a time.
- If the hooks aren't running, the CLI exits with code 3.

### Fence

While an agent holds an order, the `PreToolUse` hook limits what it can do:

| | Builder | Other agents |
|---|---|---|
| File writes | Inside its worktree, within its task's files, or in its draft directory | Only in its draft directory |
| Shell | Each command starts with `cd '<worktree>' && `. Commands that contain push, commit, gh, remote, fetch, or pull are refused. | Exactly one `janus` command |

The fence is a first line of defense. Reconciliation is the boundary.

### Reconciliation

Each time a builder stops, the plugin compares the worktree's git tree with the last snapshot. It uses its own git index, so your index is untouched. Any write outside the task's files is caught, however it was made, and the change parks.

### Ledger

Each change has a ledger, `features/<slug>/ledger.jsonl`. The change's state is the result of replaying its events. Every append goes through one function, `transact`:

1. Take an exclusive file lock.
2. Replay the ledger.
3. Check the guard for the transition. If it fails, nothing is written.
4. Write the new events with `fsync`.

The lock means two hooks can't both win the same race. The ledger shows corruption, but it doesn't resist deliberate editing.

### Session rotation

Because the ledger holds the state, a main session can be replaced at any time. The plugin reads the session's context size from its transcript:

- Above about 60k tokens, after the prompt cache has expired, the status line suggests a fresh session.
- At 150k tokens, the plugin stops starting agents in that session.

To continue, open a new session and type `/janus`. The new session gets a summary of under 3,000 characters, built from the ledger.

### Cost limits

The plugin meters its spend from session transcripts. `budget.monthly_usd` in `workspace.json` sets the monthly limit, 2,000 by default. At 80%, the change parks with a `Continue` option. At 100%, it parks until the month changes or you raise the limit.

## Reference

### Commands in a bound session

Each line must be the whole message:

| Line | Effect |
|---|---|
| `/janus <text>` | Start a change, or resume the open one |
| `/janus new <text>` | Start a second change while one is open |
| `/janus <slug>` | Bind to that change |
| `/janus leave` | Unbind, after a confirmation card |
| `status`, `why <id>` | Show where things stand |
| `stop` | End the current grant and park |
| `go` | Run the next task under a stepwise grant |
| `set <field>: <value>` | Supply a value, after a confirmation card |
| `scope: <text>` | Change scope, after a confirmation card. The spec reopens. |
| `undo <id>`, `defer <id>` | Undo or defer a decision, after a confirmation card |

Typed approval, such as `approve setup`, is refused.

### Terminal commands

| Command | Prints |
|---|---|
| `janus doctor` | Installation and state checks. `--rebaseline` records the footprint baseline. |
| `janus status` | Open changes, their stage, and their next action |
| `janus next <feature>` | The next action |
| `janus card <feature>` | The pending card |

The hook carries out these requests, and the CLI prints the result: `order`, `prepare`, `close`, `commit`, `ship`, `clean`, `recover`, `restore`, `grep`, and `show`.

### Settings

| Setting | Effect |
|---|---|
| `budget.monthly_usd` in `workspace.json` | Monthly spend limit. Default 2,000. |
| `conductor` in `workspace.json` | The model and effort expected for the main session. Default Opus, medium. A mismatch warns, or parks with `"enforce": true`. |
| `"hygiene": false` on a repository record | Turns off the built-in scan |
| `JANUS_HOME` | The state home. Default `~/.janus`. |
| `JANUS_WORKSPACE` | Selects a workspace by name, when there is more than one |

### Where state lives

The plugin keeps its state under `~/.janus/<workspace>/`:

```
~/.janus/<workspace>/
├── workspace.json          repositories, conductor, budget
├── workspace.local.json    paths on this machine
├── graph/                  dependency facts per repository
├── knowledge/<repo>/       knowledge cards and owners.json
├── features/<slug>/        ledger, spec, design, trace.json
├── ledger/                 cards from before any change, such as registration
├── wt/<slug>/<repo>/       git worktrees
├── local/                  orders, drafts, cards, meter, logs, locks
└── objects/<repo>/         snapshot objects
```

On WSL2, the plugin refuses a state home under `/mnt/c`. In testing, that file system lost about 3 of every 4 concurrent appends.

Inside your repository's `.git`, the plugin adds only what `git worktree add`, `git fetch`, and `git commit` would add. Session leases live in the plugin's data directory, which Claude Code removes when you uninstall the plugin.
