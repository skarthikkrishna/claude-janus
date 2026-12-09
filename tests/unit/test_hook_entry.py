"""P1-03: shim pass-through, hook entry, decisions, heartbeats, hooks.json, doctor."""
import io
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from janus import doctor, hook, paths
from janus.hook import decision
from janus.hook.decision import Decision
from support import fixtures

ROOT = Path(__file__).resolve().parents[2]
SHIM = ROOT / "hooks" / "shim.sh"
EVENTS_SEEN = set(hook.EVENTS) | {"Notification", "PostToolUseFailure"}


def well_formed(event, result):
    code, out, err = result
    if code == 2:
        return bool(err.strip()) and not out
    if code != 0 or err:
        return False
    if not out:
        return True
    doc = json.loads(out)
    hso = doc.get("hookSpecificOutput")
    if hso is not None and hso.get("hookEventName") != event:
        return False
    return set(doc) <= {"hookSpecificOutput", "systemMessage", "decision", "reason",
                        "suppressOriginalPrompt"}


class Tmp(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.tmp = Path(self._d.name)
        self.data = self.tmp / "plugin-data"
        self.env = {"CLAUDE_PLUGIN_DATA": str(self.data), "JANUS_HOME": str(self.tmp / "jh"),
                    "PATH": os.environ.get("PATH", "")}

    def tearDown(self):
        self._d.cleanup()
        hook.HANDLERS.clear()

    def bind(self, sid):
        p = paths.plugin_data(self.env).lease(sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}")


class DecisionTest(unittest.TestCase):
    def test_deny_and_block_are_exit_2_with_reason(self):
        self.assertEqual(decision.render("PreToolUse", Decision.deny("no")), (2, "", "no\n"))
        self.assertEqual(decision.render("SubagentStop", Decision.block("again"))[0], 2)

    def test_rewrite_carries_no_permission_decision(self):
        code, out, _ = decision.render("PreToolUse", Decision.rewrite({"questions": []}))
        hso = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(hso, {"hookEventName": "PreToolUse", "updatedInput": {"questions": []}})

    def test_prompt_block_and_context(self):
        d = Decision.block("status text")
        d.suppress = True
        out = json.loads(decision.render("UserPromptSubmit", d)[1])
        self.assertEqual(out, {"decision": "block", "reason": "status text",
                               "suppressOriginalPrompt": True})
        out = json.loads(decision.render("SessionStart", Decision(context="ctx"))[1])
        self.assertEqual(out["hookSpecificOutput"]["additionalContext"], "ctx")

    def test_misuse_refused(self):
        for event, d in [("Stop", Decision.allow()), ("PreToolUse", Decision.block("x")),
                         ("PostToolUse", Decision(context="x")), ("PreToolUse", Decision.deny(""))]:
            with self.assertRaises(decision.BadDecision, msg=(event, d.kind)):
                decision.render(event, d)


class EntryTest(Tmp):
    def test_every_baseline_fixture_yields_a_well_formed_decision(self):
        payloads = [p for name in fixtures.sets() if "-" not in name for p in fixtures.load(name)]
        self.assertGreater(len(payloads), 20)
        for p in payloads:
            if p.event not in hook.EVENTS:
                continue
            r = hook.run(p.event, json.dumps(p.data), self.env)
            self.assertTrue(well_formed(p.event, r), (p.scenario, p.event, p.n, r))

    def test_raising_handler_fails_closed(self):
        def boom(payload, ctx):
            raise RuntimeError("bug")
        for ev in ("PreToolUse", "Stop", "SubagentStop", "UserPromptSubmit"):
            hook.HANDLERS[ev] = boom
        code, _, err = hook.run("PreToolUse", '{"session_id":"s1","tool_name":"Read"}', self.env)
        self.assertEqual(code, 2)
        self.assertIn("janus doctor", err)
        self.assertEqual(hook.run("SubagentStop", '{"session_id":"s1"}', self.env)[0], 2)
        out = json.loads(hook.run("UserPromptSubmit", '{"session_id":"s1"}', self.env)[1])
        self.assertEqual(out["decision"], "block")
        # second stop in a row: do not loop the session on a broken handler
        self.assertEqual(hook.run("Stop", '{"session_id":"s1","stop_hook_active":true}',
                                  self.env), (0, "", ""))
        self.assertIn("RuntimeError: bug", (self.data / "errors.log").read_text())

    def test_bad_decision_from_handler_fails_closed(self):
        hook.HANDLERS["PreToolUse"] = lambda p, c: Decision.block("wrong kind")
        self.assertEqual(hook.run("PreToolUse", '{"session_id":"s1"}', self.env)[0], 2)

    def test_unparseable_payload_denies(self):
        self.assertEqual(hook.run("PreToolUse", "{not json", self.env)[0], 2)
        self.assertEqual(hook.run("PostToolUse", "{not json", self.env), (0, "", ""))

    def test_heartbeat_enter_then_exit(self):
        seen = []
        hook.HANDLERS["PreToolUse"] = lambda p, c: seen.append(
            (paths.plugin_data(self.env).heartbeat("s1", "PreToolUse").read_text().split()[0],
             c.remaining())) or Decision()
        hook.run("PreToolUse", '{"session_id":"s1","tool_name":"Bash"}', self.env)
        self.assertEqual(seen[0][0], "enter")
        self.assertGreater(seen[0][1], 300)  # Bash gets the long deadline
        hb = paths.plugin_data(self.env).heartbeat("s1", "PreToolUse").read_text()
        self.assertTrue(hb.startswith("exit "))

    def test_bad_session_id_writes_no_heartbeat(self):
        hook.run("PreToolUse", '{"session_id":"../x"}', self.env)
        self.assertFalse((self.data / "heartbeat").exists())

    def test_deadline_rule(self):
        self.assertEqual(hook.deadline_for("PreToolUse", "Read"), 10.5)
        self.assertEqual(hook.deadline_for("PreToolUse", "Bash"), 355)
        self.assertEqual(hook.deadline_for("SubagentStop"), 235)


class HooksJsonTest(unittest.TestCase):
    def test_every_event_routed_to_the_shim_with_its_timeout(self):
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
        self.assertEqual(set(hooks), set(hook.EVENTS))
        for ev, entries in hooks.items():
            self.assertEqual(len(entries), 1, ev)
            h = entries[0]["hooks"][0]
            self.assertEqual(h["command"], 'sh "${CLAUDE_PLUGIN_ROOT}/hooks/shim.sh" ' + ev)
            want = hook.TIMEOUTS["PreToolUse:Bash"] if ev == "PreToolUse" else hook.TIMEOUTS[ev]
            self.assertEqual(h["timeout"], want, ev)
            self.assertEqual(h.get("onFailure"), "block" if ev == "PreToolUse" else None, ev)


class ShimTest(Tmp):
    def shim(self, event, payload, **env):
        e = {**self.env, "CLAUDE_PLUGIN_ROOT": str(ROOT), "JANUS_PYTHON": "/nonexistent-python",
             **env}
        return subprocess.run(["sh", str(SHIM), event], input=payload, env=e,
                              capture_output=True, text=True, timeout=30, check=False)

    def test_unbound_session_exits_without_python(self):
        p = json.dumps({"session_id": "s1", "tool_name": "Read",
                        "tool_input": {"file_path": "/home/x/janus/README.md"}})
        self.assertEqual(self.shim("PreToolUse", p).returncode, 0)
        p = json.dumps({"session_id": "s1", "prompt": "fix the janus readme"})
        self.assertEqual(self.shim("UserPromptSubmit", p).returncode, 0)

    def test_pass_conditions_reach_python(self):
        cases = [
            ("UserPromptSubmit", {"session_id": "s1", "prompt": "/janus fix it"}),
            ("PreToolUse", {"session_id": "s1", "tool_input": {"command": "janus order t1"}}),
            ("PreToolUse", {"session_id": "s1", "tool_input": {"file_path": "/h/.janus/x"}}),
            ("PreToolUse", {"session_id": "s1", "tool_input": {"command": "echo $JANUS_HOME"}}),
            ("PreToolUse", {"session_id": "s1",
                            "tool_input": {"file_path": self.env["JANUS_HOME"] + "/w"}}),
        ]
        for event, payload in cases:
            self.assertNotEqual(self.shim(event, json.dumps(payload)).returncode, 0, payload)

    def test_bound_session_reaches_python(self):
        self.bind("abc-123")
        p = json.dumps({"session_id": "abc-123", "tool_name": "Read"})
        self.assertNotEqual(self.shim("PreToolUse", p).returncode, 0)
        p = json.dumps({"session_id": "other", "tool_name": "Read",
                        "tool_input": {"content": "\"session_id\": \"abc-123\""}})
        self.assertEqual(self.shim("PreToolUse", p).returncode, 0)

    def test_session_id_with_spaces_after_colon(self):
        self.bind("abc")
        self.assertNotEqual(self.shim("Stop", '{ "session_id" : "abc" }').returncode, 0)
        self.assertEqual(self.shim("Stop", '{"session_id":"a/../abc"}').returncode, 0)

    def test_shim_runs_python_and_relays_the_decision(self):
        self.bind("s1")
        r = self.shim("PreToolUse", "{\"session_id\":\"s1\", broken", JANUS_PYTHON=sys.executable)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("janus doctor", r.stderr)
        r = self.shim("PreToolUse", json.dumps({"session_id": "s1", "tool_name": "Read"}),
                      JANUS_PYTHON=sys.executable)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_exit_path_median(self):
        payload = json.dumps({"session_id": "s1", "tool_name": "Read",
                              "tool_input": {"file_path": "/src/" + "x" * 2000}})
        e = {**self.env, "CLAUDE_PLUGIN_ROOT": str(ROOT)}
        times = []
        for _ in range(40):
            t = time.perf_counter()
            subprocess.run(["sh", str(SHIM), "PreToolUse"], input=payload, env=e,
                           capture_output=True, text=True, timeout=30, check=False)
            times.append((time.perf_counter() - t) * 1000)
        med = statistics.median(times)
        sys.stderr.write("\n[shim exit-path median %.1f ms over %d runs] " % (med, len(times)))
        self.assertLess(med, 30)


class DoctorTest(Tmp):
    def test_python_floor(self):
        self.assertEqual(doctor.check_python((3, 9, 6), "/usr/bin/python3")[0], doctor.FAIL)
        status, text = doctor.check_python((3, 11, 0), "/x/python3")
        self.assertEqual(status, doctor.OK)
        self.assertIn("/x/python3", text)

    def test_plugin_registered_and_duplicate_detected(self):
        cfg = self.tmp / "cfg"
        cfg.mkdir()
        env = {"CLAUDE_CONFIG_DIR": str(cfg)}
        self.assertEqual(doctor.check_plugin(environ=env)[0], doctor.OK)
        (cfg / "settings.json").write_text(json.dumps(
            {"enabledPlugins": {"janus@a": True, "janus@b": True, "janusx@c": True}}))
        status, text = doctor.check_plugin(environ=env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("janus@a", text)

    def test_plugin_missing_hooks(self):
        root = self.tmp / "plug"
        (root / "hooks").mkdir(parents=True)
        (root / "hooks" / "hooks.json").write_text('{"hooks": {}}')
        self.assertEqual(doctor.check_plugin(root, environ={})[0], doctor.FAIL)

    def test_heartbeats(self):
        self.assertEqual(doctor.check_heartbeats(self.env)[0], doctor.OK)  # nothing bound
        self.bind("s1")
        self.assertEqual(doctor.check_heartbeats(self.env)[0], doctor.FAIL)  # bound, silent
        hook.run("Stop", '{"session_id":"s1"}', self.env)
        self.assertEqual(doctor.check_heartbeats(self.env)[0], doctor.OK)
        hb = paths.plugin_data(self.env).heartbeat("s1", "Stop")
        hb.write_text("enter %.3f 1\n" % (time.time() - 1000))
        status, text = doctor.check_heartbeats(self.env)
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("s1/stop", text)

    def test_heartbeats_found_from_a_terminal(self):
        cfg = self.tmp / "cfg"
        pd = cfg / "plugins" / "data" / "janus-inline"
        (pd / "sessions").mkdir(parents=True)
        (pd / "sessions" / "s9.json").write_text("{}")
        env = {"CLAUDE_CONFIG_DIR": str(cfg)}
        self.assertEqual(doctor.bound_sessions(env), {"s9"})

    def test_locking_and_wsl_drive(self):
        self.assertEqual(doctor.check_locking(self.tmp / "home" / "ws")[0], doctor.OK)
        self.assertFalse((self.tmp / "home").exists())  # the doctor creates nothing
        self.assertEqual(doctor.check_wsl_drive("/mnt/c/x", wsl=True)[0], doctor.FAIL)
        self.assertEqual(doctor.check_wsl_drive(self.tmp, wsl=True)[0], doctor.OK)

    def test_run_prints_every_check(self):
        out = io.StringIO()
        doctor.run({**self.env, "CLAUDE_CONFIG_DIR": str(self.tmp)}, out=out)
        names = [line.split()[1] for line in out.getvalue().splitlines()]
        self.assertEqual(names[:3], ["Python", "Plugin", "Heartbeats"])
        self.assertIn("Locking", names)


if __name__ == "__main__":
    unittest.main()
