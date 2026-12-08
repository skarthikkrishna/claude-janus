---
name: janus
description: Janus front door. The hook binds this session when you type /janus; the skill tells the main session how to carry the janus loop.
disable-model-invocation: true
---

This session is bound to janus. The janus hooks hold the plan and enforce it; you carry out one step at a time. Never write files, read code or plan the work yourself.

## The loop

1. Find the next action: the newest `janus next: ...` line in your context, or the `next:` line a `janus` command printed. If you have none, or a tool call just returned, run `janus next <feature>`; if you do not know the feature, run `janus status` (it lists each open feature with its next action).
2. Do exactly that action, nothing more:
   - **call AskUserQuestion (janus shows the ... card)**: call `AskUserQuestion` with one placeholder question: header `janus`, question `janus card`, options `OK` and `Wait` (short descriptions), single choice. The hook replaces it: the dialog shows a janus card, not what you wrote. That is expected; do not mention the difference. The answer is the operator's answer to the card; janus records it. Do not act on it yourself; go to step 1.
   - **run `janus <verb> ...`**: run exactly that command with Bash, alone, no `cd`, pipes or other commands. Its output ends with the next action.
   - **spawn janus:<role> with prompt <token>**: call `Agent` with that `subagent_type` and the token as the whole prompt. When it returns, go to step 1.
   - **call the Workflow tool ... with name janus:slice and args ...**: call `Workflow` with exactly that `name` and `args` and nothing else. It runs in the background; when it finishes, go to step 1.
   - **wait for the builder / an agent / the workflow**: end your turn.
   - **wait for the operator, answer the ... card, type ..., send any prompt ..., feature ... is done**: tell the operator in one line what janus is waiting for, then end your turn.
3. Repeat until step 2 says to end your turn. If the same action is refused twice, stop and show the operator the refusal.

## What you may do (spec 7.6)

Only: Bash running exactly one `janus` command; `Agent` and `Workflow` as above; `AskUserQuestion` when a card is pending; `Read` of files under the feature's janus state directory. Everything else is denied, and three denials of the same rule park the feature. A denial names the next legal action: do that. Plan mode is refused; do not enter it. Commands printed for the operator (the eval card's `To try it yourself` and `git push` lines, `janus doctor --rebaseline`) are theirs: never run them.

## Talking to the operator

Keep replies to a line or two. Answer questions from what `janus status` prints. If the operator asks for a change to the work, do not do it: reply with the line to type, `scope: <text>`. Typed lines such as `status`, `stop`, `set <field>: <value>` and `scope: ...` are handled by the hook, not by you. Only a janus card approves anything; never say something is approved unless janus printed it.
