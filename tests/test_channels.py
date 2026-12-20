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
