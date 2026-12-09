"""P5-03: workflows/slice.js under node with a stubbed agent(): the reject-then-rework
path, an early stop, converge. Skipped where node is absent (spec 20)."""
import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(HERE, "workflows", "slice.js")
HARNESS = r"""
const fs = require('fs')
const src = fs.readFileSync(process.argv[1], 'utf8').replace(/^export const meta = .*$/m, '')
const replies = JSON.parse(process.argv[2]), calls = []
const agent = async (prompt, opts) => { calls.push([prompt, opts.agentType]); return replies[prompt] || 'STATUS done' }
const phase = () => {}
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
new AsyncFunction('args', 'agent', 'phase', src)(JSON.parse(process.argv[3]), agent, phase)
  .then(r => console.log(JSON.stringify({ result: r, calls })))
"""
ARGS = {"grant": "g1", "scope": "f1.s1", "judge": True, "converge": "t00.r3",
        "steps": ["t01.1", "=t02.1"]}


@unittest.skipIf(shutil.which("node") is None, "node is not installed")
class SliceScript(unittest.TestCase):
    def run_js(self, replies, args=ARGS):
        p = subprocess.run(["node", "-e", HARNESS, SCRIPT, json.dumps(replies), json.dumps(args)],
                           capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_reject_then_rework_then_converge(self):
        out = self.run_js({"f1.s1.t01.j1": "STATUS reject"})
        self.assertEqual([c[0] for c in out["calls"]], [
            "f1.s1.t01.b1", "f1.s1.t01.j1", "f1.s1.t01.b2", "f1.s1.t01.j2",
            "f1.s1.t02.j1", "f1.s1.t00.r3"])  # step 2's builder was done: judge first
        self.assertEqual(out["calls"][0][1], "janus:builder")
        self.assertEqual(out["calls"][-1][1], "janus:reviewer")
        self.assertEqual(out["result"], {"done": True})

    def test_early_stops(self):
        out = self.run_js({"f1.s1.t01.b1": "wrote it\nSTATUS needs_context"})
        self.assertEqual(out["result"], {"stopped": "f1.s1.t01.b1", "status": "needs_context"})
        out = self.run_js({"f1.s1.t01.j1": "STATUS reject", "f1.s1.t01.j2": "STATUS reject"})
        self.assertEqual(out["result"]["stopped"], "f1.s1.t01.j1")
        out = self.run_js({"f1.s1.t01.b1": "STATUS refused"})
        self.assertEqual(len(out["calls"]), 1)
        # a judged step skips its judge; without `judge` no judge runs at all
        out = self.run_js({}, args=dict(ARGS, steps=["=t02.2-"], converge=None))
        self.assertEqual(out["calls"], [])
        out = self.run_js({}, args=dict(ARGS, judge=False, converge=None))
        self.assertEqual([c[0] for c in out["calls"]], ["f1.s1.t01.b1"])

    def test_args_as_a_string_and_size(self):
        out = self.run_js({}, args=json.dumps(ARGS))  # args arrive as a JSON string
        self.assertEqual(out["result"], {"done": True})
        # 16.2: the script's text is echoed into the main session on every run: keep it small
        self.assertLess(os.path.getsize(SCRIPT), 1600)


if __name__ == "__main__":
    unittest.main()
