from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from fake_llm import FakeModel, offered_tools, tool_results
from server import assistant
from server.app import make_handler
from server.runtime import RUNTIMES, Runtime
from server.store import Store


class ShellRuntime(Runtime):
    id, label, binary = "shell", "Shell", "sh"
    resumable = True

    def command(self, executable, workspace, output, prompt):
        return [executable, "-c", "echo '{\"session\": \"s-1\", \"result\": \"改好了\"}'"]

    def resume_args(self, session):
        return ["-r", session]

    def progress(self, line, state):
        event = json.loads(line)
        state["external_id"] = event.get("session")
        state["result"] = event.get("result")
        return None


def git(workspace, *args):
    subprocess.run(["git", "-C", str(workspace), *args], check=True, capture_output=True)


class AssistantBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.workspace = root / "repo"
        self.workspace.mkdir()
        git(self.workspace, "init", "-q")
        git(self.workspace, "config", "user.email", "t@example.com")
        git(self.workspace, "config", "user.name", "t")
        (self.workspace / "a.txt").write_text("a")
        git(self.workspace, "add", ".")
        git(self.workspace, "commit", "-qm", "第一次提交")
        self.store = Store(root / "test.sqlite3")
        self.project = self.store.action("create_project", {"name": "项目", "workspace_path": str(self.workspace)})
        patcher = patch.dict(RUNTIMES, {"shell": ShellRuntime()})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.store, root))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.store.mcp_url = f"http://127.0.0.1:{self.server.server_address[1]}/mcp"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.store.close()
        self.temp.cleanup()

    def rpc(self, method, params=None, notify=False, headers=None):
        message = {"jsonrpc": "2.0", "method": method, **({} if notify else {"id": 1}), **({"params": params} if params is not None else {})}
        request = Request(self.store.mcp_url, data=json.dumps(message).encode(), method="POST",
                          headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **(headers or {})})
        with urlopen(request, timeout=10) as response:
            body = response.read()
            return response.status, json.loads(body) if body else None

    def call(self, name, **arguments):
        _, reply = self.rpc("tools/call", {"name": name, "arguments": arguments})
        result = reply["result"]
        text = result["content"][0]["text"]
        return (json.loads(text) if not result["isError"] else text), result["isError"]

    def wait_task(self, task_id, status="Review"):
        for _ in range(500):
            task = self.store.get("task", task_id)
            if task["status"] == status and not self.store._workers:
                return task
            time.sleep(0.01)
        self.fail("任务未结束")


class AssistantTests(AssistantBase):
    def test_mcp_handshake_lists_only_personal_os_tools(self):
        status, reply = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        self.assertEqual(status, 200)
        self.assertEqual(reply["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(self.rpc("notifications/initialized", notify=True), (202, None))
        _, tools = self.rpc("tools/list")
        self.assertEqual({t["name"] for t in tools["result"]["tools"]},
                         {"list_projects", "project_context", "list_tasks", "get_task", "dispatch_task", "message_task", "handoff"})
        _, unknown = self.rpc("tools/call", {"name": "approve_task", "arguments": {}})
        self.assertEqual(unknown["error"]["code"], -32602)
        with self.assertRaises(HTTPError) as get:
            urlopen(self.store.mcp_url, timeout=5)
        self.assertEqual(get.exception.code, 405)
        with self.assertRaises(HTTPError) as foreign:
            self.rpc("tools/list", headers={"Origin": "https://example.com"})
        self.assertEqual(foreign.exception.code, 403)

    def test_tool_failures_are_returned_to_the_model(self):
        text, failed = self.call("get_task", task_id="nope")
        self.assertTrue(failed)
        self.assertIn("任务不存在", text)

    def test_project_context_reports_git_state_and_recent_tasks(self):
        task = self.store.action("create_task", {"title": "旧任务", "project_id": self.project["id"], "runtime": "shell"})
        (self.workspace / "a.txt").write_text("changed")
        context, failed = self.call("project_context", project_id=self.project["id"])
        self.assertFalse(failed)
        self.assertEqual(context["project"]["name"], "项目")
        self.assertEqual(context["git"]["uncommitted_count"], 1)
        self.assertIn("第一次提交", context["git"]["recent_commits"][0])
        self.assertEqual(context["tasks"][0]["id"], task["id"])
        listed, _ = self.call("list_projects")
        self.assertIn("shell", {r["id"] for r in listed["runtimes"]})
        self.assertNotIn("multica", {r["id"] for r in listed["runtimes"]})

    def test_dispatch_refuses_dirty_workspace_until_user_agrees(self):
        (self.workspace / "a.txt").write_text("用户自己的改动")
        args = {"project_id": self.project["id"], "title": "补测试", "description": "为 a.txt 补测试", "runtime": "shell", "reason": "小活，后台跑"}
        text, failed = self.call("dispatch_task", **args)
        self.assertTrue(failed)
        self.assertIn("1 个未提交改动", text)
        self.assertIn("a.txt", text)
        self.assertEqual(self.store.all("task"), [])
        result, failed = self.call("dispatch_task", **args, allow_dirty=True)
        self.assertFalse(failed)
        task = self.wait_task(result["task_id"])
        self.assertEqual((task["created_by"], task["assistant_reason"], task["source"]), ("assistant", "小活，后台跑", "Agent Suggestion"))
        detail, _ = self.call("get_task", task_id=task["id"])
        self.assertEqual(detail["latest_run"]["reply"], "改好了")

    def test_dispatch_allows_one_running_task_per_workspace(self):
        self.store.put("agent_run", {"task_id": "other", "status": "Running", "workspace_path": str(self.workspace)})
        text, failed = self.call("dispatch_task", project_id=self.project["id"], title="再派一个", description="x", runtime="shell", reason="r")
        self.assertTrue(failed)
        self.assertIn("同时只跑一个任务", text)
        self.assertEqual(self.store.all("task"), [])

    def test_finished_assistant_task_returns_to_the_assistant(self):
        with patch.object(assistant, "sdk_available", return_value=True), patch.object(assistant, "key_present", return_value=True), \
             patch.object(Store, "_assistant_loop", lambda self: None):
            mine = self.store.action("create_task", {"title": "用户自己派", "project_id": self.project["id"], "runtime": "shell"})
            self.store.action("start_agent", {"task_id": mine["id"]})
            self.wait_task(mine["id"])
            self.assertEqual(self.store.all("assistant_message"), [])
            result, _ = self.call("dispatch_task", project_id=self.project["id"], title="助手派", description="x", runtime="shell", reason="r")
            self.wait_task(result["task_id"])
        notes = [m for m in self.store.assistant_view()["messages"] if m["role"] == "note"]
        self.assertEqual(len(notes), 1)
        self.assertIn("助手派", notes[0]["text"])
        _, _, prompt = self.store._assistant_jobs.get_nowait()
        self.assertIn(result["task_id"], prompt)
        self.assertIn("get_task", prompt)

    def test_handoff_gives_a_resume_command_once_the_run_ended(self):
        result, _ = self.call("dispatch_task", project_id=self.project["id"], title="派", description="x", runtime="shell", reason="r")
        self.wait_task(result["task_id"])
        handoff, failed = self.call("handoff", task_id=result["task_id"])
        self.assertFalse(failed)
        self.assertEqual(handoff["command"], f"cd {self.workspace.resolve()} && sh -r s-1")

    def test_sending_needs_the_sdk_and_a_key(self):
        with patch.object(assistant, "sdk_available", return_value=False), self.assertRaisesRegex(ValueError, "未安装"):
            self.store.action("send_assistant_message", {"text": "你好"})
        with patch.object(assistant, "sdk_available", return_value=True), patch.object(assistant, "key_present", return_value=False), \
             self.assertRaisesRegex(ValueError, "API Key"):
            self.store.action("send_assistant_message", {"text": "你好"})
        self.assertEqual(self.store.all("assistant_message"), [])

    def test_key_goes_to_keychain_and_is_validated(self):
        with patch.object(assistant, "save_key") as save, patch.object(assistant, "key_present", return_value=True):
            self.store.action("save_assistant_settings", {"api_key": " sk-1 ", "model": "deepseek-v4-pro"})
            save.assert_called_once_with("sk-1")
            with self.assertRaisesRegex(ValueError, "格式无效"):
                self.store.action("save_assistant_settings", {"api_key": "sk 1"})
            view = self.store.assistant_view()
        self.assertTrue(view["has_key"])
        self.assertEqual(view["model"], "deepseek-v4-pro")
        self.assertNotIn("sk-1", json.dumps(self.store.state(), ensure_ascii=False))

    def test_workspace_does_not_request_secret_for_status_or_write_preview_credentials(self):
        with patch.object(assistant, "read_key", side_effect=AssertionError("Unexpected secret read")), \
             patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}), patch("server.assistant.subprocess.run") as command:
            command.return_value.returncode = 0
            self.assertTrue(self.store.assistant_view()["has_key"])
            self.assertNotIn("-w", command.call_args.args[0])
            self.assertEqual(command.call_args.kwargs["stdout"], subprocess.DEVNULL)
            for flag in ("PERSONAL_OS_ISOLATED", "PERSONAL_OS_PREVIEW"):
                with self.subTest(flag=flag), patch.dict(os.environ, {flag: "1"}):
                    command.reset_mock()
                    self.assertFalse(assistant.key_present())
                    with self.assertRaisesRegex(ValueError, "隔离测试目录"):
                        self.store.action("save_assistant_settings", {"api_key": ""})
                    with self.assertRaisesRegex(ValueError, "隔离测试目录"):
                        self.store.action("send_assistant_message", {"text": "测试"})
                    command.assert_not_called()

    def test_interrupted_replies_are_marked_failed_on_restart(self):
        self.store.put("assistant_message", {"session_id": "s", "role": "assistant", "status": "running", "text": "", "tools": []})
        self.store.close()
        self.store = Store(self.store.path)
        self.assertEqual(self.store.all("assistant_message")[0]["status"], "failed")


@unittest.skipUnless(assistant.sdk_available(), "deepseek-harness-sdk 未安装")
class HarnessIntegrationTests(AssistantBase):
    """Boots the real DeepSeek Harness runtime against a scripted model and the Personal OS MCP endpoint."""

    def test_assistant_turn_uses_mcp_tools_and_reports_dispatch_refusal(self):
        (self.workspace / "a.txt").write_text("dirty")
        project_id = self.project["id"]

        def script(body):
            results = tool_results(body)
            if not results:
                return "tool", "project_context", {"project_id": project_id}
            if len(results) == 1:
                return "tool", "dispatch_task", {"project_id": project_id, "title": "修 bug", "description": "x", "runtime": "shell", "reason": "小活"}
            return "text", "工作目录有未提交改动，要继续吗？"

        fake = FakeModel(script)
        self.addCleanup(fake.close)
        with patch.dict(os.environ, {"DEEPSEEK_BASE_URL": fake.url, "DEEPSEEK_API_KEY": "sk-fake"}), patch.object(assistant, "read_key", return_value="sk-fake"):
            reply = self.store.action("send_assistant_message", {"text": "继续这个项目"})
            for _ in range(600):
                reply = self.store.get("assistant_message", reply["id"])
                if reply["status"] in ("done", "failed"):
                    break
                time.sleep(0.1)
        self.assertEqual(reply["status"], "done", reply.get("error"))
        self.assertEqual(reply["text"], "工作目录有未提交改动，要继续吗？")
        self.assertEqual([(t["text"], t["status"]) for t in reply["tools"]], [("project_context", "done"), ("dispatch_task：修 bug", "error")])
        self.assertEqual(sorted(offered_tools(fake.requests[0])), sorted("mcp__pos__" + t["name"] for t in assistant.TOOLS))
        self.assertIn("未提交改动", tool_results(fake.requests[-1])[-1])
        self.assertEqual(self.store.all("task"), [])
        runtime = self.store._harness.client._proc
        self.store.close()
        self.assertIsNotNone(runtime.poll())
        self.store = Store(self.store.path)

    def send(self, text):
        reply = self.store.action("send_assistant_message", {"text": text})
        for _ in range(600):
            reply = self.store.get("assistant_message", reply["id"])
            if reply["status"] in ("done", "failed"):
                return reply
            time.sleep(0.1)
        return reply

    def test_conversation_continues_after_runtime_restart(self):
        fake = FakeModel(lambda body: ("text", "收到"))
        self.addCleanup(fake.close)
        with patch.dict(os.environ, {"DEEPSEEK_BASE_URL": fake.url, "DEEPSEEK_API_KEY": "sk-fake"}), patch.object(assistant, "read_key", return_value="sk-fake"):
            self.assertEqual(self.send("第一句")["status"], "done")
            self.store._harness.close()
            self.store._harness = None
            reply = self.send("第二句")
        self.assertEqual(reply["status"], "done", reply.get("error"))
        self.assertEqual(reply["text"], "收到")
        prompt = json.dumps(fake.requests[-1]["messages"], ensure_ascii=False)
        self.assertIn("第一句", prompt)
        self.assertIn("第二句", prompt)


if __name__ == "__main__":
    unittest.main()
