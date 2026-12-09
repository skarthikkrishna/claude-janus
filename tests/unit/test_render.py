"""P1-12: render. Golden files (UPDATE_GOLDEN=1 rewrites them) and the tool's limits."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from janus import cards, machine, render
from janus.render import RenderError

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "render"


def state(stage="build", park=None, slug="fix"):
    st = machine.FOLD.initial()
    st.update(feature="f1", slug=slug, stage=stage, park=park, repo="app")
    return st


class GoldenTest(unittest.TestCase):
    def check(self, name, text):
        p = GOLDEN / name
        if os.environ.get("UPDATE_GOLDEN") == "1":
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        self.assertTrue(p.exists(), "golden %s missing (UPDATE_GOLDEN=1 to create)" % name)
        self.assertEqual(text, p.read_text(), "golden %s differs (UPDATE_GOLDEN=1 to accept)" % name)

    def test_diff_digest(self):
        files = [("src/app.py", 3, 1)] + [("tests/t%d.py" % i, 10, 0) for i in range(7)]
        self.check("diff_digest.txt", render.digest_diff(files, "feature/fix", "Return hello") + "\n")
        self.check("diff_digest_one.txt", render.digest_diff([("README.md", 1, 1)], "feature/x", "") + "\n")

    def test_repo_digest(self):
        rows = [{"id": "app", "remote": "github.com/acme/app", "default_branch": "main",
                 "role": "service", "needs": [], "set_fields": ["role"]},
                {"id": "ops", "remote": None, "default_branch": None, "role": "infra",
                 "needs": ["base"], "set_fields": []}]
        self.check("repo_digest.txt", render.digest_repos(rows) + "\n")
        self.assertIn("set path:", render.digest_repos([]))

    def test_park_digest(self):
        self.check("park_digest.txt", render.digest_park("fetch_stale", "prepare",
                                                         "Last good fetch: 3h ago.") + "\n")
        self.assertIn("weird thing", render.digest_park("weird_thing", "build"))

    def test_eval_card(self):
        committed = {"feature": "f1", "slug": "fix", "repo": "app", "branch": "feature/fix",
                     "worktree": "/home/USER/.janus/default/wt/fix/app",
                     "files": [("src/app.py", 3, 1), ("tests/test_app.py", 12, 0)],
                     "checks": "test passed", "try": ["python3 -m pytest -q"],
                     "commit": "0123456789abcdef0123", "by": "janus", "committer": "Ada Operator",
                     "remote": "origin", "checkout_changed": ["notes.txt"]}
        pending = {"feature": "f2", "slug": "typo", "repo": "app", "branch": "feature/typo",
                   "worktree": None, "files": [("README.md", 1, 1)], "cleaned": True}
        self.check("eval_card.txt", render.eval_card(committed) + "\n\n" +
                   render.eval_card(pending) + "\n")

    def test_status_lines(self):
        lines = [
            render.status_line(machine.FOLD.initial(), "type /janus"),
            render.status_line(state("build"), "wait for the builder (f1.s0.t01.b1)"),
            render.status_line(state("diff_review"), "answer the diff card"),
            render.status_line(state("build", {"reason": "resize", "stage": "build"}),
                               "answer the park card"),
        ]
        self.check("status_lines.txt", "\n".join(lines) + "\n")
        for line in lines:
            self.assertIn("  |  ", line)  # every status line ends with its verbs

    def test_status_text(self):
        feats = [("fix", state("diff_review")),
                 ("other", dict(state("prepare", slug="other"), feature="f2"))]
        text = render.status_text(feats, "default", lambda st: machine.next_action(st).text)
        self.check("status_text.txt", text)
        self.check("status_text_empty.txt", render.status_text([], "default", None))


class LimitTest(unittest.TestCase):
    def q(self, header="Approve", text="Approve the diff?", n=2):
        return render.question(header, text, [("Opt %d" % i, "d") for i in range(n)])

    def test_the_tools_limits(self):
        render.tool_input([self.q(text="q%d" % i) for i in range(4)])
        with self.assertRaises(RenderError):
            render.tool_input([self.q(text="q%d" % i) for i in range(5)])
        with self.assertRaises(RenderError):
            render.tool_input([])
        for n in (2, 3, 4):
            render.tool_input([self.q(n=n)])
        for n in (1, 5):
            with self.assertRaises(RenderError, msg=n):
                render.tool_input([self.q(n=n)])
        render.tool_input([self.q(header="x" * 12)])
        with self.assertRaises(RenderError):
            render.tool_input([self.q(header="x" * 13)])

    def test_janus_rules(self):
        with self.assertRaises(RenderError):  # duplicate labels
            render.tool_input([render.question("H", "t", [("A", ""), ("A", "")])])
        with self.assertRaises(RenderError):  # answers are keyed by question text
            render.tool_input([self.q(), self.q()])
        with self.assertRaises(RenderError):
            render.tool_input([self.q(text="x" * (render.MAX_QUESTION_CHARS + 1))])
        doc = render.tool_input([self.q()])
        doc["questions"][0]["multiSelect"] = True
        with self.assertRaises(RenderError):
            render.validate(doc)

    def test_park_card_labels_fit(self):
        render.tool_input([render.question("Parked", render.digest_park("resize", "build"),
                                           [(l, "") for l in machine.LABELS["park"]])])
        render.tool_input([render.question("Diff", "d", [(l, "") for l in machine.LABELS["diff"]])])

    def test_canonical_is_stable(self):
        a = render.tool_input([self.q()])
        b = json.loads(json.dumps(a))
        self.assertEqual(render.canonical(a), render.canonical(b))

    def test_clip(self):
        self.assertEqual(render.clip("abcdef", 4), "abc…")
        self.assertEqual(render.clip(" ab ", 4), "ab")


class SurfaceTest(unittest.TestCase):
    def test_from_entrypoint(self):
        for ep, want in (("cli", "terminal"), ("claude-desktop", "desktop"),
                         ("claude-vscode", "ide"), ("sdk-cli", "headless"), ("", "unknown")):
            self.assertEqual(render.surface({"CLAUDE_CODE_ENTRYPOINT": ep}), want, ep)

    def test_from_transcript_when_env_is_silent(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write(json.dumps({"type": "user"}) + "\n")
            f.write(json.dumps({"type": "assistant", "entrypoint": "cli"}) + "\n")
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(render.surface({}, f.name), "terminal")
        self.assertEqual(render.surface({}, "/nonexistent"), "unknown")

    def test_status_message_only_on_terminal(self):
        self.assertEqual(render.status_message("terminal", "x"), "x")
        for s in ("desktop", "ide", "headless", "unknown"):
            self.assertEqual(render.status_message(s, "x"), "")



class PlanWhere(unittest.TestCase):
    def test_a_fourth_eligible_repo_is_named_as_getting_a_worktree(self):
        d = {"path": "x", "tasks": 3, "size": "L", "slice": 1, "worktree_only": ["d"],
             "where": [{"repo": r, "branch": "b"} for r in "abc"]}
        doc = cards.build({"kind": "plan", "labels": ["Approve and run this slice",
                                                      "Approve, stepwise", "Request changes"],
                           "detail": d}, machine.FOLD.initial())
        self.assertEqual([q["header"] for q in doc["questions"]],
                         ["Plan", "Where 1", "Where 2", "Where 3"])
        self.assertIn("d will get a worktree", doc["questions"][0]["question"])

if __name__ == "__main__":
    unittest.main()
