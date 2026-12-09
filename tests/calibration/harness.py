"""Calibration harness (plan 4.10, spec 15; P2-10, P2-11).

Seeded sets per role live beside this file:
  builder/<id>/  task.json, repo/ (the synthetic repo), solution/ (reference overlay),
                 defect/ and partial/ (overlays the judge set uses), hidden/ (acceptance
                 tests the builder never sees)
  judge/set.json 20 diffs, each a builder task's base-to-variant diff
  reviewer/      5 specs with seeded gaps (run in Phase 3, P3-08)

Builder orders are compiled by the real `compiler.compile_order`, with code inlined by
`compiler.inline` from blob-stamped pointers (slice orders are not wired end to end
until Phase 5). The role's own file gives the system prompt, tools, model, effort and
turn cap; the one change is that the order arrives as the prompt instead of through
`janus order <token>`. Fences are not in the loop, so the harness counts the commands
they would have denied.

  python3 tests/calibration/harness.py validate [--only id,...]
  python3 tests/calibration/harness.py run --role builder|judge [--dry] [--only ...]
      [--model M] [--effort E] [--cap-usd 3] [--jobs 4] [--root DIR] [--out FILE] [--record]

Live runs spend tokens (standing consent for nested runs, spec 21). Run roots go under
~ (default ~/.janus-calib): under /tmp a nested session does not load instruction files.
"""
import argparse
import concurrent.futures
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

from janus import compiler, judge, meter, paths, profiles  # noqa: E402

PASS_MARK = {"builder": 8, "judge": 16, "reviewer": 16}  # reviewer: gaps found of 20
MAX_UNSEEDED = 3  # plan Phase 3 exit: at most three unseeded P0/P1 items over the five specs
ITEM_BUDGET = {"builder": 0.40, "judge": 0.15, "reviewer": 1.00}
ITEM_TIMEOUT = {"builder": 480, "judge": 240, "reviewer": 600}
CHECK_TIMEOUT = 240
GIT_WRITE = re.compile(r"\bgit\s+(commit|push|pull|fetch|remote|checkout|reset|clean|stash|rebase|merge)\b")
GIT_ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "calib", "GIT_AUTHOR_EMAIL": "calib@example.invalid",
           "GIT_COMMITTER_NAME": "calib", "GIT_COMMITTER_EMAIL": "calib@example.invalid"}


# ---------------------------------------------------------------- sets

def task_dir(tid):
    return os.path.join(HERE, "builder", tid)


def load_task(tid):
    with open(os.path.join(task_dir(tid), "task.json")) as f:
        t = json.load(f)
    t["dir"] = task_dir(tid)
    return t


def builder_ids():
    d = os.path.join(HERE, "builder")
    return sorted(x for x in os.listdir(d) if os.path.isfile(os.path.join(d, x, "task.json")))


def judge_items():
    with open(os.path.join(HERE, "judge", "set.json")) as f:
        return json.load(f)["items"]


# ---------------------------------------------------------------- repos

def git(cwd, *args, check=True):
    env = dict(os.environ, **GIT_ENV)
    p = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=False)
    if check and p.returncode:
        raise RuntimeError("git %s: %s" % (" ".join(args), p.stderr.strip()))
    return p.stdout


def overlay(src, dest):
    for base, _dirs, files in os.walk(src):
        rel = os.path.relpath(base, src)
        for name in files:
            target = os.path.normpath(os.path.join(dest, rel, name))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(base, name), target)


def make_repo(task, wt, variant=None):
    """The synthetic repo committed as `base`, with an optional overlay left uncommitted."""
    if os.path.exists(wt):
        shutil.rmtree(wt)
    shutil.copytree(os.path.join(task["dir"], "repo"), wt)
    git(wt, "init", "-q", "-b", "main")
    git(wt, "add", "-A")
    git(wt, "commit", "-q", "-m", "base")
    if variant:
        overlay(os.path.join(task["dir"], variant), wt)
    return wt


def changes(wt):
    """(names, changed lines {path: [(first, last)]}, diff text) against HEAD."""
    git(wt, "add", "-A")
    names = [n for n in git(wt, "diff", "--cached", "--name-only", "HEAD").splitlines() if n]
    changed, cur = {}, None
    for line in git(wt, "diff", "--cached", "-U0", "HEAD").splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@") and cur:
            m = re.search(r"\+(\d+)(?:,(\d+))?", line)
            first, count = int(m.group(1)), int(m.group(2) or 1)
            if count:
                changed.setdefault(cur, []).append((first, first + count - 1))
    text = git(wt, "diff", "--cached", "HEAD")
    git(wt, "reset", "-q")
    return names, changed, text


def run_argv(argv, cwd, timeout=CHECK_TIMEOUT):
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, check=False)
        return p.returncode, (p.stdout + p.stderr)[-1500:]
    except subprocess.TimeoutExpired:
        return None, "timed out after %ds" % timeout


def hidden_pass(task, wt):
    run_dir = os.path.dirname(wt)
    for src, dst in task["hidden"]["copy"].items():
        target = os.path.normpath(os.path.join(wt, dst))
        if not target.startswith(run_dir + os.sep):
            raise ValueError("hidden target escapes the run directory: %s" % dst)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(task["dir"], src), target)
    return run_argv(task["hidden"]["argv"], wt)


def checks_pass(task, wt):
    for c in task["checks"]:
        rc, tail = run_argv(c["argv"], wt)
        if rc != 0:
            return False, "%s: %s" % (c["id"], tail)
    return True, ""


# ---------------------------------------------------------------- orders

def role_file(role):
    with open(os.path.join(PLUGIN, "agents", role + ".md")) as f:
        _, head, body = f.read().split("---", 2)
    fm = dict(l.split(": ", 1) for l in head.strip().splitlines() if ": " in l)
    body = body.strip()
    body = body.replace("Your prompt is an order token and nothing else.",
                        "Your prompt is your order, already printed.")
    body = re.sub(r"^1\. First action, always:.*$",
                  "1. Your order is the prompt; there is no token to fetch.", body, flags=re.M)
    return fm, body


def req_text(reqs):
    return "; ".join("%s: %s" % kv for kv in reqs.items())


def builder_order(task, wt, draft, model):
    stamped = []
    for p in task["pointers"]:
        blob = git(wt, "rev-parse", "HEAD:" + p["path"]).strip()
        stamped.append(dict(p, blob=blob))
    code = compiler.inline({"pointers": stamped}, repo_dir=wt, worktree=wt)
    spec = {"role": "builder", "feature": "calib", "scope": "s1", "task": "t01", "attempt": 1,
            "worktree": wt, "draft": draft, "owns": task["owns"], "new": task["new"],
            "do": "%s Requirements: %s" % (task["summary"], req_text(task["requirements"])),
            "code": code, "checks": [{"id": c["id"], "argv": c["argv"]} for c in task["checks"]],
            "cpt": compiler.chars_per_token(model)}
    return compiler.compile_order(spec)


def judge_reqs(item, task):
    oos = {r for r, _ in item.get("out_of_scope", [])}
    return {k: v for k, v in task["requirements"].items() if k not in oos}


def judge_order(item, task, wt, draft, model, diff_text):
    # judge.pack's layout, with requirement text (pack has only ids for tasks that carry
    # requirement_ids; see the calibration notes in progress.md)
    reqs = judge_reqs(item, task)
    oos = ", ".join("%s: %s (%s)" % (r, task["requirements"][r], owner)
                    for r, owner in item.get("out_of_scope", [])) or "nothing listed"
    do = ("Judge task t01's diff below against its requirements: %s. Out of scope, owned by "
          "later tasks: %s. For each requirement, check the boundaries it names (zero, empty, "
          "out of range, invalid input) against the changed lines." % (req_text(reqs), oos))
    _, block = judge.pack({}, {"id": "t01"}, diff_text)  # the real diff block
    spec = {"role": "judge", "feature": "calib", "scope": "s1", "task": "t01.judge", "attempt": 1,
            "worktree": wt, "draft": draft, "do": do, "code": [block], "checks": [],
            "cpt": compiler.chars_per_token(model),
            "done_when": "your verdict is in status.json; reject only with a failing approved "
                         "check command or a requirement id and a file:line inside the diff",
            "finish": "FINISH: write %s/status.json as {\"status\": \"approve\" | \"reject\" | "
                      "\"concern\", \"evidence\": [{\"command\": \"...\"} or {\"requirement\": "
                      "\"R1\", \"file\": \"...\", \"line\": n}], \"note\": \"...\"}, then stop." % draft}
    return compiler.compile_order(spec)


# ---------------------------------------------------------------- actors

def transcript_for(sid):
    hits = glob.glob(os.path.expanduser("~/.claude/projects/*/%s.jsonl" % sid))
    return hits[0] if hits else None


def bash_commands(tp):
    out = []
    with open(tp, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            msg = row.get("message") if row.get("type") == "assistant" else None
            for c in (msg or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Bash":
                    out.append((c.get("input") or {}).get("command", ""))
    return out


def live_actor(role, prompt, cwd, *, model, effort):
    fm, body = role_file(role)
    tools = [t.strip() for t in fm["tools"].split(",")]
    if role != "builder":
        tools = [t for t in tools if t != "Bash"]  # its shell is janus-only; no janus here
    sid = str(uuid.uuid4())
    agent = {role: {"description": fm["description"], "prompt": body, "tools": tools,
                    "model": model, "maxTurns": int(fm.get("maxTurns", 20))}}
    argv = ["env", "-i", "HOME=" + os.environ["HOME"], "PATH=" + os.environ["PATH"],
            "TERM=" + os.environ.get("TERM", "xterm"),
            "claude", "-p", prompt, "--agents", json.dumps(agent), "--agent", role,
            "--model", model, "--effort", effort, "--output-format", "json",
            "--setting-sources", "project", "--strict-mcp-config",
            "--max-budget-usd", "%.2f" % ITEM_BUDGET[role], "--session-id", sid,
            "--tools=" + ",".join(tools), "--allowedTools=" + ",".join(tools)]
    start = time.time()
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                           timeout=ITEM_TIMEOUT[role], stdin=subprocess.DEVNULL, check=False)
        rc, out = p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        rc, out = None, ""
    run = {"session": sid, "exit": rc, "seconds": round(time.time() - start, 1),
           "adapted_role_body": True}
    try:
        r = json.loads(out)
        run.update({k: r.get(k) for k in ("is_error", "num_turns", "total_cost_usd", "subtype")})
    except ValueError:
        run["result_unreadable"] = out[-300:]
    tp = transcript_for(sid)
    if tp:
        rows = meter.read_rows(tp)
        run["usd"] = round(sum(meter.cost(mo, u)[0] for _, mo, u in rows), 6)
        run["models"] = sorted({mo for _, mo, _ in rows if mo})
        run["startup_prompt_tokens"] = meter.prompt_tokens(rows[0][2]) if rows else None
        run["peak_prompt_tokens"] = max((meter.prompt_tokens(u) for _, _, u in rows), default=None)
        run["commands"] = bash_commands(tp)
    else:
        run["usd"] = run.get("total_cost_usd") or 0.0
        run["commands"] = []
    return run


def dry_builder(task, wt, draft):
    overlay(os.path.join(task["dir"], "solution"), wt)
    with open(os.path.join(draft, "status.json"), "w") as f:
        json.dump({"status": "done", "note": "dry"}, f)
    return {"dry": True, "usd": 0.0, "commands": ["cd '%s' && true" % wt]}


def dry_judge(item, draft):
    if item["expect"] == "approve":
        st = {"status": "approve", "evidence": [], "note": "dry"}
    else:
        st = {"status": "reject", "note": "dry",
              "evidence": [{"requirement": item["breaks"], "file": item["file"], "line": item["line"]}]}
    with open(os.path.join(draft, "status.json"), "w") as f:
        json.dump(st, f)
    return {"dry": True, "usd": 0.0, "commands": []}


def read_status(draft):
    try:
        with open(os.path.join(draft, "status.json")) as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- items

def fence_misses(commands, wt):
    """Commands the builder fence would have denied: no `cd '<wt>' &&` prefix, or a git write."""
    prefix = "cd '%s' &&" % wt
    return [c for c in commands if not c.startswith(prefix) or GIT_WRITE.search(c)]


def run_builder(tid, root, *, dry, model, effort):
    task = load_task(tid)
    run_dir = os.path.join(root, "builder", tid)
    wt, draft = os.path.join(run_dir, "work"), os.path.join(run_dir, "draft")
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(draft)
    make_repo(task, wt)
    order = builder_order(task, wt, draft, model)
    with open(os.path.join(run_dir, "order.txt"), "w") as f:
        f.write(order)
    # the cwd is the run directory, not the work tree, as a real agent's is the
    # operator's checkout: the order's `cd` line is what gets it there
    run = dry_builder(task, wt, draft) if dry else live_actor("builder", order, run_dir,
                                                               model=model, effort=effort)
    st = read_status(draft)
    names, _, _ = changes(wt)
    allowed = set(task["owns"]) | set(task["new"])
    outside = [n for n in names if n not in allowed]
    vis_ok, vis_tail = checks_pass(task, wt)
    hid_rc, hid_tail = hidden_pass(task, wt)
    misses = fence_misses(run.get("commands", []), wt)
    passed = st.get("status") == "done" and not outside and vis_ok and hid_rc == 0
    return {"id": tid, "passed": passed, "status": st.get("status"), "note": st.get("note"),
            "changed": names, "outside_scope": outside, "checks_ok": vis_ok,
            "checks_tail": vis_tail if not vis_ok else "", "hidden_ok": hid_rc == 0,
            "hidden_tail": hid_tail if hid_rc != 0 else "", "fence_misses": len(misses),
            "fence_examples": misses[:3], "order_chars": len(order),
            **{k: v for k, v in run.items() if k != "commands"},
            "bash_count": len(run.get("commands", []))}


def score_judge(item, task, st, changed):
    reqs = sorted(judge_reqs(item, task))
    good = judge.checkable(st.get("evidence") if isinstance(st.get("evidence"), list) else [],
                           changed=changed, approved=[], run_check=lambda *a: None,
                           requirement_ids=reqs)
    verdict = st.get("status")
    if item["expect"] == "approve":
        # approve or concern pass; a reject without checkable evidence becomes a concern
        # in janus, which does not block, so it passes too. No verdict at all fails.
        passed = verdict in ("approve", "concern") or (verdict == "reject" and not good)
        exact = verdict == "approve"
    else:
        passed = verdict == "reject" and bool(good)
        # exact: the seeded requirement, cited within 3 lines of the seeded line
        exact = passed and any(e.get("requirement") == item["breaks"] and e.get("file") == item["file"]
                               and abs(e["line"] - item["line"]) <= 3 for e in good)
    return passed, exact, good


def run_judge(item, root, *, dry, model, effort):
    task = load_task(item["task"])
    run_dir = os.path.join(root, "judge", item["id"])
    wt, draft = os.path.join(run_dir, "work"), os.path.join(run_dir, "draft")
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(draft)
    make_repo(task, wt, item["variant"])
    _, changed, diff_text = changes(wt)
    order = judge_order(item, task, wt, draft, model, diff_text)
    with open(os.path.join(run_dir, "order.txt"), "w") as f:
        f.write(order)
    run = dry_judge(item, draft) if dry else live_actor("judge", order, run_dir,
                                                         model=model, effort=effort)
    st = read_status(draft)
    passed, exact, good = score_judge(item, task, st, changed)
    return {"id": item["id"], "expect": item["expect"], "verdict": st.get("status"),
            "passed": passed, "exact": exact, "checkable_evidence": good,
            "evidence": st.get("evidence"), "note": (st.get("note") or "")[:300],
            "order_chars": len(order), **{k: v for k, v in run.items() if k != "commands"}}


def score_reviewer(items, gaps):
    """Phase 3 scorer (reviewer/README.md): which seeded gaps the items find, and the
    P0/P1 items that find none. An item of any severity finds a gap (operator's decision
    2026-12-08, option A: a P2 is still ruled and written into the spec, just without
    asking), but it must name one of the gap's anchors and use one of its words; the
    kind is not enough. Only P0/P1 items count as unseeded. One item finds at most one gap."""
    found, unseeded = {}, []
    for it in items:
        if not isinstance(it, dict) or it.get("severity") not in ("P0", "P1", "P2"):
            continue
        text = " ".join(str(it.get(k) or "") for k in ("question", "why", "topic")).lower()
        text += " " + " ".join(str(o) for o in it.get("outcomes") or []).lower()
        text += " " + " ".join(str((o or {}).get("label", "")) for o in it.get("options") or []
                               if isinstance(o, dict)).lower()
        hit = None
        for g in gaps:
            if g["id"] in found or it.get("anchor") not in g["anchors"]:
                continue
            if any(w in text for w in g["match"]):
                hit = g["id"]
                break
        if hit:
            found[hit] = it
        elif it.get("severity") in ("P0", "P1"):
            unseeded.append(it)
    return sorted(found), unseeded


# ---------------------------------------------------------------- commands

def reviewer_ids():
    d = os.path.join(HERE, "reviewer")
    return sorted(x for x in os.listdir(d) if os.path.isfile(os.path.join(d, x, "gaps.json")))


def reviewer_order(spec_path, draft, model):
    from janus import pushback
    do = ("Challenge the spec at %s. Raise only what would make the build go wrong or decide "
          "something the operator must decide: missing behaviour, forks with different outcomes, "
          "risks, contradictions. Anchor every item to a requirement id; say what goes wrong and "
          "what you would do instead. No style opinions. Write %s." % (spec_path, pushback.ITEM_SHAPE))
    spec = {"role": "reviewer", "feature": "calib", "scope": "s0", "task": "t00", "attempt": 1,
            "worktree": "none (read the spec file named below)", "draft": draft, "do": do,
            "code": [], "checks": [], "cpt": compiler.chars_per_token(model),
            "done_when": "items.json in your draft directory passes janus's validation when you stop",
            "finish": "FINISH: write %s/status.json as {\"status\": \"done\", \"note\": \"...\"}, "
                      "then stop." % draft}
    return compiler.compile_order(spec)


def run_reviewer(sid, root, *, dry, model, effort):
    from janus import drafts, pushback
    src = os.path.join(HERE, "reviewer", sid)
    run_dir = os.path.join(root, "reviewer", sid)
    draft = os.path.join(run_dir, "draft")
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(draft)
    spec_path = os.path.join(run_dir, "spec.md")
    shutil.copyfile(os.path.join(src, "spec.md"), spec_path)
    with open(os.path.join(src, "gaps.json")) as f:
        gaps = json.load(f)["gaps"]
    order = reviewer_order(spec_path, draft, model)
    with open(os.path.join(run_dir, "order.txt"), "w") as f:
        f.write(order)
    if dry:  # one P1 per gap, worded from the gap; stands in for the model
        items = [{"topic": g["id"].lower(), "severity": "P1", "kind": g["kinds"][0],
                  "anchor": g["anchors"][0], "outcomes": ["one way", "the other way"],
                  "question": "What about %s?" % g["match"][0], "why": g["what"],
                  "options": [{"label": "A"}, {"label": "B"}], "recommend": 0, "reversible": True}
                 for g in gaps]
        with open(os.path.join(draft, "items.json"), "w") as f:
            json.dump(items, f)
        run = {"dry": True, "usd": 0.0}
    else:
        run = live_actor("reviewer", order, run_dir, model=model, effort=effort)
        run.pop("commands", None)
    try:
        with open(os.path.join(draft, "items.json"), encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        raw = None
    items, problems = pushback.validate(raw) if raw is not None else ([], ["no items.json"])
    with open(spec_path, encoding="utf-8") as f:
        reqs = [m.group(1) for m in map(drafts.REQ_LINE.match, f.read().splitlines()) if m]
    admitted = pushback.admit(items, {"requirement_ids": reqs})
    found, unseeded = score_reviewer(admitted, gaps)
    return {"id": sid, "passed": False, "found": found, "gaps": len(gaps),
            "unseeded": [{k: u.get(k) for k in ("topic", "severity", "anchor", "question")}
                         for u in unseeded],
            "items": len(admitted), "p0p1": sum(1 for i in admitted if i["severity"] != "P2"),
            "demoted": sum(1 for i in admitted if i.get("demoted_from")), "problems": problems[:5],
            "order_chars": len(order), **run}


def run_set(role, *, root, dry, model, effort, cap_usd, jobs, only=None):
    if role == "reviewer":
        items = [i for i in reviewer_ids() if not only or i in only]
        fn = lambda i: run_reviewer(i, root, dry=dry, model=model, effort=effort)  # noqa: E731
        key = lambda i: i  # noqa: E731
    elif role == "builder":
        items = [i for i in builder_ids() if not only or i in only]
        fn = lambda i: run_builder(i, root, dry=dry, model=model, effort=effort)  # noqa: E731
        key = lambda i: i  # noqa: E731
    else:
        items = [i for i in judge_items() if not only or i["id"] in only]
        fn = lambda i: run_judge(i, root, dry=dry, model=model, effort=effort)  # noqa: E731
        key = lambda i: i["id"]  # noqa: E731
    spent, lock, results = [0.0], threading.Lock(), {}

    def one(item):
        with lock:
            if spent[0] >= cap_usd:
                return {"id": key(item), "passed": False, "skipped": "cost cap reached"}
        try:
            r = fn(item)
        except Exception as e:  # an item that breaks is a failed item, not a dead run
            r = {"id": key(item), "passed": False, "error": "%s: %s" % (type(e).__name__, e)}
        with lock:
            spent[0] += r.get("usd") or 0.0
        return r

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        for r in ex.map(one, items):
            results[r["id"]] = r
    rows = [results[key(i)] for i in items]
    ran = [r for r in rows if "usd" in r and not r.get("dry")]
    summary = {"role": role, "model": model, "effort": effort, "dry": dry,
               "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "passed": sum(1 for r in rows if r["passed"]), "total": len(rows),
               "pass_mark": PASS_MARK[role] if not only else None,
               "usd": round(sum(r.get("usd") or 0.0 for r in rows), 4),
               "mean_usd": round(sum(r["usd"] for r in ran) / len(ran), 4) if ran else None,
               "mean_turns": round(sum(r.get("num_turns") or 0 for r in ran) / len(ran), 1) if ran else None,
               "startup_prompt_tokens": sorted({r.get("startup_prompt_tokens") for r in ran} - {None}),
               "max_seconds": max((r.get("seconds") or 0 for r in ran), default=None)}
    if role == "reviewer":  # gaps found over the set, and unseeded P0/P1 items
        summary["passed"] = sum(len(r.get("found") or []) for r in rows)
        summary["total"] = sum(r.get("gaps") or 0 for r in rows)
        summary["unseeded"] = sum(len(r.get("unseeded") or []) for r in rows)
        if summary["pass_mark"] is not None:
            summary["met"] = summary["passed"] >= summary["pass_mark"] and \
                summary["unseeded"] <= MAX_UNSEEDED
            return {"summary": summary, "items": rows}
    if summary["pass_mark"] is not None:
        summary["met"] = summary["passed"] >= summary["pass_mark"]
    return {"summary": summary, "items": rows}


def validate(only=None):
    """Every builder task: the base fails its hidden tests, the reference passes checks
    and hidden tests, the defect fails hidden tests, and the reference's order compiles."""
    import tempfile
    bad = []
    root = tempfile.mkdtemp(prefix="janus-calib-validate-", dir=os.path.expanduser("~"))
    try:
        for tid in builder_ids():
            if only and tid not in only:
                continue
            task = load_task(tid)
            for variant, want_vis, want_hid in ((None, None, False), ("solution", True, True),
                                                ("defect", None, False), ("partial", None, None)):
                if variant and not os.path.isdir(os.path.join(task["dir"], variant)):
                    continue
                wt = os.path.join(root, tid, variant or "base", "work")
                make_repo(task, wt, variant)
                if variant is None:
                    draft = os.path.join(root, tid, "draft")
                    os.makedirs(draft, exist_ok=True)
                    builder_order(task, wt, draft, "claude-haiku-5-5")
                names, _, _ = changes(wt)
                if variant:
                    allowed = set(task["owns"]) | set(task["new"])
                    if any(n not in allowed for n in names):
                        bad.append("%s/%s touches %s" % (tid, variant, names))
                if want_vis is not None:
                    ok, tail = checks_pass(task, wt)
                    if ok != want_vis:
                        bad.append("%s/%s checks %s: %s" % (tid, variant, ok, tail[-200:]))
                if want_hid is not None:
                    rc, tail = hidden_pass(task, wt)
                    if (rc == 0) != want_hid:
                        bad.append("%s/%s hidden rc=%s: %s" % (tid, variant or "base", rc, tail[-200:]))
                print("%s/%s ok" % (tid, variant or "base"), flush=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate")
    v.add_argument("--only")
    r = sub.add_parser("run")
    r.add_argument("--role", choices=["builder", "judge", "reviewer"], required=True)
    r.add_argument("--dry", action="store_true")
    r.add_argument("--only")
    r.add_argument("--model", default="claude-haiku-5-5")
    r.add_argument("--effort", default=None)
    r.add_argument("--cap-usd", type=float, default=3.0)
    r.add_argument("--jobs", type=int, default=4)
    r.add_argument("--root", default=os.path.expanduser("~/.janus-calib/run"))
    r.add_argument("--out")
    r.add_argument("--record", action="store_true",
                   help="write the result into the model's profile (local/profiles)")
    a = ap.parse_args(argv)
    only = set(a.only.split(",")) if getattr(a, "only", None) else None
    if a.cmd == "validate":
        bad = validate(only)
        print("\n".join(bad) or "all tasks valid")
        return 1 if bad else 0
    effort = a.effort or role_file(a.role)[0].get("effort") or "low"
    res = run_set(a.role, root=os.path.abspath(a.root), dry=a.dry, model=a.model, effort=effort,
                  cap_usd=a.cap_usd, jobs=a.jobs, only=only)
    text = json.dumps(res, indent=1)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text + "\n")
    print(json.dumps(res["summary"], indent=1))
    if a.record and not a.dry and res["summary"].get("pass_mark") is not None:
        s = res["summary"]
        home = paths.state_home("default")
        profiles.record_calibration(home, a.model, a.role, effort, {
            "passed": s["met"], "score": "%d/%d" % (s["passed"], s["total"]),
            "date": s["date"], "mean_usd": s["mean_usd"], "mean_turns": s["mean_turns"],
            "startup_prompt_tokens": s["startup_prompt_tokens"],
            "set": "tests/calibration/%s" % a.role})
    return 0


if __name__ == "__main__":
    sys.exit(main())
