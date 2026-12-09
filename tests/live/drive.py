"""Drives a live janus session in tmux by answering its cards (P5-09, P6-07).

    python3 tests/live/drive.py <name> --minutes 60 --cap 7 [--rotate-after 3] [--grant slice|one-shot]

Answers by card header: Size -> Feature, Standard, Ask me; Q<n> -> the first option (the
reviewer's recommendation); Spec/Plan/Slice/Ship/Release/Confirm -> approve-type options;
a park card stops the driver. When the session sits idle at its prompt with nothing
running, it types `continue` (the Stop continuation is bounded per prompt). With
--rotate-after N, once N tasks are done it lowers the conductor's hard threshold so the
next prompt requires rotation, opens a second session in a new tmux window and types
/janus there. Logs to ~/.janus-probes-tmp/live-<name>/drive.log.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True, check=False).stdout


def keys(target, *k):
    subprocess.run(["tmux", "send-keys", "-t", target, *k], check=False)


def type_line(target, text):
    if "Enter to select" in screen(target):  # a card is up: an Enter would answer it (seen live)
        return
    keys(target, "C-u")
    subprocess.run(["tmux", "send-keys", "-t", target, "-l", text], check=False)
    time.sleep(0.5)
    keys(target, "Enter")
    for i in range(4):  # an Enter that lands while the UI redraws is lost: check and resend
        time.sleep(2)
        if not re.search(r"\n❯ %s\s*\n" % re.escape(text), screen(target)):
            break
        if "Enter to select" in screen(target):
            break
        if i < 2:
            keys(target, "Enter")
        else:  # seen live: the input stuck until Escape; clear it and type again
            keys(target, "Escape")
            time.sleep(1)
            keys(target, "C-u")
            subprocess.run(["tmux", "send-keys", "-t", target, "-l", text], check=False)
            time.sleep(1)
            keys(target, "Enter")


def ghost_only(target):
    """The prompt holds only Claude Code's dimmed prompt suggestion (seen live: it reads as
    typed text, so the session never looked idle and Enter on it did nothing)."""
    raw = sh("tmux", "capture-pane", "-e", "-t", target, "-p")
    lines = [l for l in raw.splitlines() if "❯" in l]
    if not lines:
        return False
    rest = re.sub(r"\x1b\[2m.*?\x1b\[0m", "", lines[-1].split("❯", 1)[1])
    return re.sub(r"\x1b\[[0-9;]*m", "", rest).strip() == ""


def screen(target):
    return sh("tmux", "capture-pane", "-t", target, "-p")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--cap", type=float, default=7.0)
    ap.add_argument("--rotate-after", type=int, default=0)
    ap.add_argument("--grant", default="slice")
    a = ap.parse_args()
    root = os.path.expanduser("~/.janus-probes-tmp/live-%s" % a.name)
    os.environ["JANUS_HOME"] = os.path.join(root, "janus")
    from janus import ledger, machine, meter, paths
    home = paths.state_home("default")
    log = open(os.path.join(root, "drive.log"), "a")
    target = "janus-%s" % a.name
    rotated, idle_since = False, None
    t_end = time.time() + a.minutes * 60

    def note(*x):
        line = time.strftime("%H:%M:%S ") + " ".join(str(y) for y in x)
        log.write(line + "\n")
        log.flush()
        print(line, flush=True)

    def state():
        fs = sorted((home.path / "features").glob("*/ledger.jsonl")) if (home.path / "features").exists() else []
        if not fs:
            return None
        return ledger.Ledger(home.feature(fs[0].parent.name), fold=machine.FOLD).view().state

    def spent():
        return sum(r.get("usd") or 0 for r in meter.month_rows(home))

    while time.time() < t_end:
        time.sleep(4)
        if spent() > a.cap:
            note("STOP: spend %.2f over the cap %.2f" % (spent(), a.cap))
            break
        st = state()
        if st and st.get("stage") == "done":
            note("DONE", json.dumps({"tasks": st.get("tasks_done"), "ship": st.get("ship")}))
            break
        s = screen(target)
        if "Enter to select" in s or "Esc to cancel" in s:
            idle_since = None
            head = re.findall(r"^\s*Ask\s+(?:·\s+)?(\S.*)$", s, re.M)
            h = head[-1] if head else ""
            if "Size" in h and "Preset" in h:
                if "Submit answers" in s:
                    if not re.search(r"Size:\s+Feature", s):
                        note("STOP: the intake card would submit without Feature")
                        break
                    keys(target, "Enter")
                elif re.search(r"❯ 1\. Small fix", s):
                    keys(target, "Down", "Enter")
                else:
                    keys(target, "Enter")
                note("card intake", h.strip()[:40])
            elif "Parked" in h:
                note("STOP: park card\n" + "\n".join(l for l in s.splitlines() if l.strip())[-1500:])
                break
            elif "Plan" in h:
                want = "Approve and run to ship prep" if a.grant == "one-shot" else "Approve and run this slice"
                opts = re.findall(r"(\d)\. (Approve and run to ship prep|Approve and run this slice|Approve, stepwise)", s)
                n = next((int(i) for i, lbl in opts if lbl == want), 1)
                keys(target, *(["Down"] * (n - 1) + ["Enter"]))
                if "Submit answers" in screen(target) or "Where" in h:
                    time.sleep(1)
                    keys(target, "Enter")
                    time.sleep(1)
                    keys(target, "Enter")
                note("card plan ->", want)
            elif "Slice" in h:
                opts = re.findall(r"(\d)\. (Approve and commit|Approve)\b", s)
                keys(target, "Enter")  # the first option: Approve and commit on a repo's last slice
                note("card slice ->", opts[:1])
            elif not h:
                note("unknown card, waiting:", s.splitlines()[-6:])
                time.sleep(10)
                continue
            else:
                keys(target, "Enter")  # Q<n>: the recommendation; Spec, Ship, Release, Confirm, Setup
                if "Submit answers" in screen(target):
                    time.sleep(1)
                    keys(target, "Enter")
                note("card", h.strip()[:60])
            time.sleep(3)
            continue
        tail = "\n".join(s.rstrip().splitlines()[-8:])  # old transcript lines are not activity
        busy = re.search(r"esc to interrupt|◯ janus:|◯ slice|thinking|· ↓", tail)
        prompt_empty = re.search(r"\n❯ \s*\n", s) or ghost_only(target)
        # a forced rotation fires mid-run, even while a workflow runs in the background
        due = a.rotate_after and not rotated and st and len(st.get("tasks_done") or []) >= a.rotate_after
        if prompt_empty and (not busy or due):
            idle_since = idle_since or time.time()
            if time.time() - idle_since > (5 if due else 45):
                if due:
                    prof = home.local("profiles")
                    for f in prof.glob("*.json"):
                        d = json.loads(f.read_text())
                        if "thresholds" in d:
                            d["thresholds"]["hard"] = 1000
                            f.write_text(json.dumps(d))
                    note("ROTATE: hard threshold lowered; typing a prompt in session 1")
                    type_line(target, "continue")
                    time.sleep(20)
                    subprocess.run(["tmux", "new-window", "-t", target, "-c", os.path.join(root, "src", "app") if os.path.isdir(os.path.join(root, "src", "app")) else os.path.join(root, "src", os.listdir(os.path.join(root, "src"))[0])] +
                                   ["env", "-i", "HOME=" + os.environ["HOME"], "PATH=" + os.environ["PATH"],
                                    "TERM=xterm-256color", "JANUS_HOME=" + os.environ["JANUS_HOME"],
                                    "GIT_CONFIG_GLOBAL=" + os.path.join(root, "gitconfig"), "GIT_CONFIG_NOSYSTEM=1",
                                    "claude", "--plugin-dir", PLUGIN, "--model", "haiku",
                                    "--setting-sources", "project", "--strict-mcp-config"], check=False)
                    time.sleep(8)
                    target = "%s:1" % ("janus-%s" % a.name)
                    keys(target, "Down", "Enter")  # trust the folder
                    time.sleep(5)
                    for f in prof.glob("*.json"):  # restore, so session 2 is not rotated too
                        d = json.loads(f.read_text())
                        if "thresholds" in d:
                            d["thresholds"]["hard"] = 150000
                            f.write_text(json.dumps(d))
                    type_line(target, "/janus")
                    rotated = True
                    note("ROTATE: session 2 typed /janus")
                else:
                    type_line(target, "continue")
                    note("nudge: continue (tasks done %s, stage %s)" % (
                        len((st or {}).get("tasks_done") or []), (st or {}).get("stage")))
                idle_since = None
        else:
            idle_since = None
    note("END spend %.3f" % spent())


if __name__ == "__main__":
    main()
