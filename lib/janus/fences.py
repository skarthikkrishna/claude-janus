"""Agent fences (spec 7.7, 8.2, 8.5).

For a tool call by an agent (agent_id present) in a bound session:
- No held order: only `janus order <token>` (and SubagentHandback) is considered;
  everything else is denied.
- Holding an order, builder: file writes under its work tree within its scope,
  or under its draft directory; Bash must start `cd '<work tree>' && ` and must
  not contain a D13 word; reads under its work tree and the feature's state.
  In scope is `allow`, which skips the permission prompt (7.7).
- Holding an order, other roles: writes under the draft directory only; Bash is
  exactly one janus verb.
- In place (the operator's checkout), a builder may not write a path the operator
  excluded or has uncommitted edits in, and its shell may not undo or move files.
- Every tool call of an order's holder counts as a turn. Past the role's cap only
  the write of status.json is allowed.
String rules are a guard rail in front of reconciliation, not a boundary.
"""
import os
import re

from janus import hostos, ledger, machine, orders, paths, provision, requests, session, store
from janus.hook.decision import Decision

D13_WORDS = ("push", "commit", "gh", "remote", "fetch", "pull")
D13 = re.compile(r"(?<![A-Za-z0-9_-])(%s)(?![A-Za-z0-9_-])" % "|".join(D13_WORDS))
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
               "NotebookEdit": "notebook_path"}
READ_TOOLS = {"Read": "file_path", "Grep": "path", "Glob": "path", "LS": "path"}
ALWAYS = {"SubagentHandback"}  # hands back to a workflow; writes nothing [probed]


TURN_CAPS = {"builder": 40, "planner": 30, "reviewer": 25, "judge": 12, "cartographer": 30}


def turns_path(home, tok):
    return home.local("turns") / (tok + ".json")


def count_turn(home, tok):
    """Hook-counted turns (D7): one per tool call of the holder. Returns the count."""
    p = turns_path(home, tok)
    p.parent.mkdir(parents=True, exist_ok=True)
    with hostos.lock(p.with_suffix(".lock"), timeout=5):
        try:
            n = int(p.read_text()) + 1
        except (OSError, ValueError):
            n = 1
        store.write_text(p, str(n), durable=False)
    return n


def turns(home, tok):
    try:
        return int(turns_path(home, tok).read_text())
    except (OSError, ValueError):
        return 0


def held_order(state, agent_id):
    for tok, o in state["orders"].items():
        if o["status"] == "released" and o.get("agent") == agent_id:
            return tok
    return None


def _target(payload, key):
    v = (payload.get("tool_input") or {}).get(key)
    if not isinstance(v, str) or not v:
        return None
    if not os.path.isabs(v):
        v = os.path.join(payload.get("cwd") or "/", v)
    return v


def _within_scope(path, worktree, owns, new):
    if not paths.is_within(path, worktree):
        return False
    rel = os.path.relpath(paths.real(path), paths.real(worktree))
    for prefix in list(owns) + list(new):
        if prefix in (".", "") or rel == prefix.rstrip("/") or rel.startswith(prefix.rstrip("/") + "/"):
            return True
    return False


def check(payload, ctx, lease):
    """Decision for an agent's tool call in a bound session."""
    tool, ti = payload.get("tool_name"), payload.get("tool_input") or {}
    agent_id = payload["agent_id"]
    if tool in ALWAYS:
        return Decision.allow()
    if not lease.get("feature"):
        return Decision.deny("janus: no feature is bound; an agent may do nothing here. Stop now.")
    home = session.home_of(lease, ctx.environ)
    st = ledger.Ledger(home.feature(lease["feature"]), fold=machine.FOLD).view().state
    tok = held_order(st, agent_id)

    if tok is None:
        if tool == "Bash":
            req = requests.parse(ti.get("command"))
            if req and req[0] == "order":
                return None  # the request verb decides (orders.request)
        return Decision.deny("janus: you hold no order. Your first action is `janus order "
                             "<the token in your prompt>`. Stop now if you have none.")

    role = orders.parse_token(tok)["role"]
    draft = orders.draft_dir(home, tok)
    worktree = provision.workdir(home, st)
    if count_turn(home, tok) > TURN_CAPS[role]:
        p = _target(payload, WRITE_TOOLS.get(tool, "file_path")) if tool in WRITE_TOOLS else None
        if p and paths.same_path(p, draft / "status.json"):
            return Decision.allow()
        return Decision.deny("janus: turn cap reached. Write %s/status.json and stop." % draft)
    if role == "builder":
        return _builder(payload, tool, ti, home, lease, st, worktree, draft)
    return _reader_role(payload, tool, ti, home, lease, worktree, draft)


def _builder(payload, tool, ti, home, lease, st, worktree, draft):
    from janus import tasks as tasks_mod
    t = tasks_mod.current(home, st)  # S task: owns "." (6.1); a feature task its own (5.4)
    owns, new = list(tasks_mod.owned(t)), list(t.get("new") or [])
    here = provision.in_place(st)
    if tool in WRITE_TOOLS:
        p = _target(payload, WRITE_TOOLS[tool])
        if p and paths.is_within(p, draft):
            return Decision.allow()
        if p and _within_scope(p, worktree, owns, new):
            if here:  # 11: ownership in place is what the builder wrote
                from janus import inplace
                rel = os.path.relpath(paths.real(p), paths.real(worktree)).replace(os.sep, "/")
                if rel in inplace.excluded(home, st):
                    return Decision.deny("janus: %s is the operator's (excluded); leave it." % rel)
                if inplace.operator_edited(home, st, worktree, rel):
                    return Decision.deny("janus: %s has the operator's uncommitted edits; it is "
                                         "not yours to change. Say so in your status note." % rel)
                inplace.record(home, st, [rel])
            return Decision.allow()
        return Decision.deny("janus: %s is outside this task. You may edit under %s, and write "
                             "status.json under %s." % (p, worktree, draft))
    if tool == "Bash":
        cmd = ti.get("command") or ""
        prefix = "cd '%s' && " % worktree
        if not cmd.startswith(prefix):
            return Decision.deny("janus: every shell command must start with: %s"
                                 "(for example: %snpm test)" % (prefix, prefix))
        m = D13.search(cmd[len(prefix):])
        if m:
            return Decision.deny("janus: `%s` is not allowed for a builder: janus commits and "
                                 "talks to remotes, never an agent." % m.group(1))
        if here:
            from janus import inplace
            m = inplace.DENY.search(cmd[len(prefix):]) or inplace.DENY_FORMS.search(cmd[len(prefix):])
            if m:
                return Decision.deny("janus: `%s` is not allowed here: this is the operator's "
                                     "checkout, and only janus may undo or move files in it."
                                     % m.group(1))
        return Decision.allow()
    if tool in READ_TOOLS:
        p = _target(payload, READ_TOOLS[tool])
        if p is None and tool in ("Grep", "Glob", "LS"):
            return Decision.deny("janus: give %s a path under %s." % (tool, worktree))
        if p and (paths.is_within(p, worktree) or paths.is_within(p, home.feature(lease["feature"]).dir)
                  or paths.is_within(p, draft) or paths.is_within(p, home.local("orders"))):
            return Decision.allow()
        return Decision.deny("janus: read only under %s." % worktree)
    return Decision.deny("janus: a builder may not use %s." % tool)


def _reader_role(payload, tool, ti, home, lease, worktree, draft):
    """Planner, reviewer, judge, cartographer (D12): draft writes, one janus verb."""
    if tool in WRITE_TOOLS:
        p = _target(payload, WRITE_TOOLS[tool])
        if p and paths.is_within(p, draft):
            return Decision.allow()
        return Decision.deny("janus: write only under %s." % draft)
    if tool == "Bash":
        if requests.words(ti.get("command")):
            return None if requests.parse(ti.get("command")) else Decision.allow()
        return Decision.deny("janus: your shell may run exactly one janus verb.")
    if tool in READ_TOOLS:
        p = _target(payload, READ_TOOLS[tool])
        if p and (paths.is_within(p, home.path / "wt" / lease["feature"])
                  or paths.is_within(p, home.feature(lease["feature"]).dir) or paths.is_within(p, draft)):
            return Decision.allow()
        return Decision.deny("janus: read only the feature's work trees and state.")
    return Decision.deny("janus: this role may not use %s." % tool)
