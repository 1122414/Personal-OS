import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_fakes import FakeAgentProcess
from server.runtime import RUNTIMES, command_stamp, execute
from server.store import Store


class ChannelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_login_check_only_executes_approved_status_arguments_and_keeps_no_output(self):
        store = Store(self.root / "login.db")
        self.addCleanup(store.close)
        path = self.root / "agent"
        path.write_text('#!/bin/sh\ntest "$*" = status || exit 1\necho "Logged in as hidden@example.invalid"\n')
        path.chmod(0o700)
        with patch.object(RUNTIMES["cursor"], "command_path", return_value=str(path)):
            payload = {"runtime": "cursor", "stamp": command_stamp(path)}
            with self.assertRaises(ValueError):
                store.action("check_agent_login", {**payload, "args": ["exec"]})
            with self.assertRaises(ValueError):
                store.action("check_agent_login", {**payload, "runtime": "kimi"})
            self.assertEqual(store.action("check_agent_login", payload)["state"], "reported")
            state = store.state(include_reports=False)
            agent = next(a for a in state["runtime"]["agents"] if a["id"] == "cursor")
            self.assertEqual(agent["login_check"]["state"], "reported")
            self.assertFalse(agent["last_response_at"])
            self.assertNotIn("hidden@example.invalid", json.dumps(state))
            self.assertFalse(state["agent_runs"])
            path.write_text('#!/bin/sh\necho "Not logged in"\n')
            with self.assertRaises(ValueError):
                store.action("check_agent_login", payload)
            payload["stamp"] = command_stamp(path)
            self.assertEqual(store.action("check_agent_login", payload)["state"], "required")
            with patch("server.channel_health.subprocess.run", side_effect=AssertionError("passive refresh")):
                self.assertTrue(next(a for a in store.state(include_reports=False)["runtime"]["agents"]
                                     if a["id"] == "cursor")["login_needed"])

    def test_live_catalog_login_error_and_recovery_do_not_invent_task_success(self):
        store = Store(self.root / "catalog.db")
        self.addCleanup(store.close)
        with patch.object(RUNTIMES["cursor"], "command_path", return_value=__file__), patch(
                "server.store.discover_models", side_effect=[{"issue": "login", "models": []}, {"models": [{"id": "x"}]}]):
            def status():
                return next(r for r in store.state(include_reports=False)["runtime"]["agents"] if r["id"] == "cursor")

            store.agent_models("cursor", refresh=True)
            self.assertTrue(status()["login_needed"])
            store.agent_models("cursor", refresh=True)
            self.assertFalse(status()["login_needed"])
            self.assertEqual(status()["catalog_check"]["count"], 1)
            self.assertIsNone(status()["last_response_at"])

    def test_saved_scope_survives_restart_but_cannot_follow_changed_executable(self):
        exe = self.root / "launcher"
        exe.write_text("#!/bin/sh\nexit 1\n")
        exe.chmod(0o700)
        with patch.object(RUNTIMES["codex"], "command_path", return_value=str(exe)):
            store = Store(self.root / "teams.db")
            try:
                store.action("set_partner_team", {"confirmed": True, "members": ["codex"], "adaptive": True})
            finally:
                store.close()
            store = Store(self.root / "teams.db")
            self.addCleanup(store.close)
            self.assertEqual(store.state(include_reports=False)["runtime"]["teams"], {"standalone": {"valid": True}})
            exe.write_text("#!/bin/sh\nexit 123\n")
            self.assertFalse(store.state(include_reports=False)["runtime"]["teams"]["standalone"]["valid"])
            result = store.action("chat_partner", {"partner": "yan", "request_id": "changed-team",
                                  "question": "帮我完成这项工作，你来统筹"})
            self.assertTrue(store.get("partner_turn", result["id"])["rejected"])
            self.assertFalse(store.all("mission"))

    def test_gemini_uses_print_protocol_specific_conversation_and_strict_terminal_receipt(self):
        runtime = RUNTIMES["gemini"]
        seen = []

        class Process(FakeAgentProcess):
            def behave(self, prompt):
                seen.append(self.command)
                return reply, "", 0

        with patch("server.runtime.subprocess.Popen", Process):
            for reply, expected in ((json.dumps({"conversation_id": "prior-1", "status": "SUCCESS", "response": "已收到"}), True),
                                    ("单纯打印一句成功", False), ('{"status":"ERROR","error":"quota"}', False),
                                    ('{"status":"SUCCESS","response":""}', False)):
                outcome = execute(runtime, "/test/agy", "测试", self.root, lambda _: None, lambda _: None,
                                  session="prior-1", model="test-model")
                self.assertEqual(outcome.succeeded, expected)
                if expected:
                    self.assertEqual((outcome.result, outcome.external_id), ("已收到", "prior-1"))
                self.assertIn("--sandbox", seen[-1])
                self.assertIn("--model", seen[-1])
                self.assertNotIn("--continue", seen[-1])
                self.assertEqual(seen[-1][-2:], ["--conversation", "prior-1"])

    def test_glm_does_not_assume_the_users_default_claude_is_a_coding_plan(self):
        runtime = RUNTIMES["glm"]
        with patch("server.runtime.shutil.which", return_value="/bin/sh"):
            self.assertIsNone(runtime.command_path({}))
            self.assertIsNone(runtime.command_path({"glm_command": "claude"}))
            self.assertIsNone(runtime.command_path({"glm_command": "/bin/sh"}))
            dedicated = self.root / "glm"
            dedicated.write_text("#!/bin/sh\n")
            dedicated.chmod(0o700)
            self.assertEqual(runtime.command_path({"glm_command": str(dedicated)}), str(dedicated))
            self.assertEqual(runtime.models(str(dedicated))["models"], [])

    def test_zero_exit_without_an_answer_is_not_a_receipt(self):
        class Process(FakeAgentProcess):
            def behave(self, prompt):
                return reply, "", 0

        with patch("server.runtime.subprocess.Popen", Process), patch("server.runtime.SANDBOX_EXEC", "/bin/sh"):
            for name in ("codex", "kimi", "cursor", "claude", "workbuddy", "glm", "gemini"):
                for reply in ("", "Startup only", '{"type":"system","subtype":"init","session_id":"demo"}'):
                    with self.subTest(runtime=name, reply=reply):
                        outcome = execute(RUNTIMES[name], "/test", "demo", self.root, lambda _: None, lambda _: None)
                        self.assertFalse(outcome.succeeded)
                        self.assertFalse(outcome.result)
                        self.assertTrue(outcome.error)
            reply = json.dumps({"role": "assistant", "content": "即将写入", "tool_calls": [{"function": {"name": "Write"}}]})
            result = execute(RUNTIMES["kimi"], "/test", "demo", self.root, lambda _: None, lambda _: None)
            self.assertFalse(result.succeeded)
            self.assertTrue(result.incomplete)

    def test_mission_channel_has_a_private_scratch_directory_and_does_not_force_cursor_trust(self):
        seen = []

        class Process(FakeAgentProcess):
            def behave(self, prompt):
                seen.append((self.command, self.kwargs["env"]["TMPDIR"]))
                return '{"type":"result","result":"收到"}', "", 0

        manual = RUNTIMES["cursor"]
        with patch("server.runtime.subprocess.Popen", Process), patch("server.runtime.SANDBOX_EXEC", "/bin/sh"):
            result = execute(manual.for_mission(), "/test", "demo", self.root, lambda _: None, lambda _: None)
        self.assertTrue(result.succeeded)
        command, scratch = seen[0]
        self.assertIn(str(Path(scratch).resolve()), command[2])
        self.assertNotIn('(subpath "' + str(Path("/tmp").resolve()) + '")', command[2])
        self.assertNotIn("--trust", command)
        self.assertNotIn("--force", command)
        self.assertEqual(command[command.index("--sandbox") + 1], "enabled")
        self.assertFalse(manual.managed)

    def test_changed_executable_invalidates_previous_success(self):
        executable = self.root / "agy"
        executable.write_text("#!/bin/sh\n")
        executable.chmod(0o700)
        store = Store(self.root / "db.sqlite3")
        self.addCleanup(store.close)
        store.action("save_settings", {"gemini_command": str(executable)})

        def agent():
            return next(a for a in store.state()["runtime"]["agents"] if a["id"] == "gemini")

        self.assertTrue(agent()["available"])
        self.assertIsNone(agent()["last_response_at"])
        store.put("agent_run", {"runtime": "gemini", "status": "Finished", "process_started_at": "start",
                                "finished_at": "end", "channel_stamp": command_stamp(executable)})
        self.assertEqual(agent()["last_response_at"], "end")
        executable.write_text("#!/bin/sh\necho changed\n")
        self.assertIsNone(agent()["last_response_at"])
