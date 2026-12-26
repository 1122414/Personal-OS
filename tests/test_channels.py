import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_fakes import FakeAgentProcess
from server import channel_health, teams
from server.partner_bridge import PartnerBridge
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
            with self.assertRaisesRegex(ValueError, "Cursor 命令行认证失败"):
                store.action("create_mission", {"standalone": True, "runtime": "cursor", "mode": "single",
                             "goal": "列出两个标题", "request_id": "cursor-catalog-rejected"})
            self.assertEqual(store.all("mission"), [])
            self.assertEqual(store.all("agent_run"), [])
            store.agent_models("cursor", refresh=True)
            self.assertFalse(status()["login_needed"])
            channel_health.check_catalog(store, {"runtime": "cursor", "stamp": status()["stamp"]})
            self.assertEqual(status()["catalog_check"]["count"], 1)
            self.assertIsNone(status()["last_response_at"])

    def test_cli_activity_requires_a_start_receipt_and_current_channel(self):
        run = {"runtime": "cursor", "channel_stamp": "v1", "status": "Running", "process_started_at": "05"}
        previous = {**run, "status": "Finished", "finished_at": "04"}
        other = [{**run, **change} for change in ({"process_started_at": None}, {"transport": "mcp"},
                 {"channel_stamp": "v0"}, {"chatgpt": True}, {"runtime": "kimi"}, {"status": "Canceled"})]
        state = channel_health.snapshot("cursor", "v1", [*other, run, previous], [], {}, {})
        self.assertEqual(state["running_count"], 1)
        self.assertEqual(state["last_response_at"], "04")
        self.assertEqual(channel_health.snapshot("cursor", "v1", other, [], {}, {})["running_count"], 0)

    def test_cursor_status_cannot_overrule_a_refused_model_list(self):
        key = ("cursor", "same-client")
        checks = {(*key, "catalog"): {"at": "02", "count": 0, "issue": "login"},
                  (*key, "login"): {"at": "03", "state": "reported"}}
        def state(runs=()):
            return channel_health.snapshot(*key, runs, [], checks, {})
        self.assertTrue(state()["login_needed"])
        self.assertTrue(state()["catalog_denied"])
        self.assertFalse(state()["last_response_at"])
        run = dict(runtime="cursor", channel_stamp=key[1], status="Finished", finished_at="04", process_started_at="01")
        self.assertFalse(state([run])["login_needed"])
        self.assertTrue(state([{**run, "transport": "mcp"}])["login_needed"])
        checks[(*key, "catalog")] = {"at": "04", "count": 2}
        failed = {**run, "status": "Failed", "failure_reason": "login", "finished_at": "01"}
        self.assertFalse(state([failed])["login_needed"])
        self.assertIsNone(state([failed])["last_failure"])
        self.assertFalse(state([failed])["last_response_at"])
        self.assertTrue(state([{**failed, "finished_at": "05"}])["login_needed"])

    def test_cursor_relogin_requires_a_positive_refresh_instead_of_an_empty_result(self):
        store = Store(self.root / "catalog-recheck.db")
        self.addCleanup(store.close)
        with patch.object(RUNTIMES["cursor"], "command_path", return_value=__file__), patch(
                "server.runtime._cli_output", side_effect=["Your stored authentication is invalid.",
                "Network unavailable", "sample - Sample (default)"]):
            self.assertEqual(store.agent_models("cursor", refresh=True).get("issue"), "login")
            def status():
                return next(r for r in store.state(include_reports=False)["runtime"]["agents"] if r["id"] == "cursor")
            self.assertTrue(status()["catalog_denied"])
            self.assertEqual(store.agent_models("cursor", refresh=True)["models"], [])
            self.assertTrue(status()["login_needed"])
            self.assertEqual(len(store.agent_models("cursor")["models"]), 1)
            self.assertFalse(status()["login_needed"])
            self.assertFalse(status()["last_response_at"])

    def test_cursor_browser_login_is_desktop_only_and_verifies_the_same_launcher(self):
        store = Store(self.root / "login-browser.db")
        self.addCleanup(store.close)
        path = self.root / ".local/share/cursor-agent/versions/test/cursor-agent"
        path.parent.mkdir(parents=True)
        path.write_text("""#!/bin/sh
test "$#" = 1 || exit 2
case "$1" in
  login) echo 'private-login-url' >&2; touch "$HOME/signed-in" ;;
  models) test -f "$HOME/signed-in" && echo 'sample - Sample (default)' ;;
  *) exit 3 ;;
esac
""")
        path.chmod(0o700)
        launcher = self.root / ".local/bin/cursor-agent"
        launcher.parent.mkdir()
        launcher.symlink_to(path)
        payload = {"stamp": command_stamp(path), "confirmed": True}
        with patch.dict(os.environ, {"HOME": str(self.root), "CURSOR_API_KEY": ""}), patch.object(
                RUNTIMES["cursor"], "command_path", return_value=str(launcher)):
            with self.assertRaises(ValueError):
                store.action("login_cursor", payload)
            store.partner_bridge = PartnerBridge(store)
            for extra in ({"stamp": "stale"}, {"confirmed": 1}, {"args": ["--key"]}):
                with self.assertRaises(ValueError):
                    store.action("login_cursor", {**payload, **extra})
            with patch.dict(os.environ, {"CURSOR_API_KEY": "fixture"}), self.assertRaises(ValueError):
                store.action("login_cursor", payload)
            self.assertFalse((self.root / "signed-in").exists())
            with patch("server.store.subprocess.Popen") as spawn:
                proc = spawn.return_value
                proc.wait.return_value = 1
                with self.assertRaisesRegex(ValueError, "登录未完成"):
                    store.action("login_cursor", payload)
                self.assertEqual(spawn.call_count, 1)
                self.assertEqual(spawn.call_args.args[0], [str(path.resolve()), "login"])
                self.assertIsNone(store._cursor_login)
            self.assertEqual(store.action("login_cursor", payload)["models"][0]["id"], "sample")
            self.assertNotIn("private-login-url", json.dumps(store.state(include_reports=False)))
            self.assertFalse(store.all("agent_run"))
            launcher.unlink()
            other = self.root / "other"
            other.write_bytes(path.read_bytes())
            other.chmod(0o700)
            launcher.symlink_to(other)
            with self.assertRaises(ValueError):
                store.action("login_cursor", {**payload, "stamp": command_stamp(other)})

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

    def test_scoped_chatgpt_route_rejects_keys_and_never_exposes_status_text(self):
        client = RUNTIMES["codex"].for_mission()
        client.chatgpt = True
        exe = self.root / "local-test-client"
        for answer in ("Logged in using an API key", "account unknown", "Not logged in using ChatGPT",
                       "Logged in using ChatGPT with API_KEY"):
            exe.write_text(f'#!/bin/sh\ntest "$4" = status || touch sent\necho "{answer} private@example.invalid"\n')
            exe.chmod(0o700)
            result = execute(client, str(exe), "must stay local", self.root, self.fail, self.fail)
            self.assertFalse(result.succeeded)
            self.assertIn("ChatGPT", result.error)
            self.assertNotIn("private", result.error)
            self.assertFalse((self.root / "sent").exists())
        cmd = client.turn_command(str(exe), self.root, exe, "retry", session="one")
        self.assertIn("--ignore-user-config", cmd)
        self.assertNotIn("--ignore-user-config", RUNTIMES["codex"].turn_command(str(exe), self.root, exe, "normal"))

    def test_standalone_chatgpt_pins_both_leads_and_workers_without_changing_other_routes(self):
        exe = self.root / "fixture"
        exe.write_text(f"#!{sys.executable} -I\n" + r'''
import json, os, sys
assert not any(k in os.environ for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY"))
args = sys.argv[1:]
if args[-2:] == ["login", "status"]:
    assert args == ["-c", 'model_provider="openai"', "login", "status"]
    print("Logged in using ChatGPT", file=sys.stderr)
    sys.exit(0)
assert args[0] == "exec" and "--ignore-user-config" in args
prompt = sys.stdin.read()
if "--ephemeral" in args:
    assert args[args.index("-s")+1] == "read-only"
    decision = ("write", "codex") if '"event": "start"' in prompt else ("deliver", "")
    text = json.dumps(dict(action=decision[0], channel=decision[1], reason="测试", job="写标题"))
else:
    assert args[args.index("-s")+1] == "workspace-write"
    text = "海风"
print(json.dumps({"type":"thread.started","thread_id":"session-standalone"}))
print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":text}}))
print(json.dumps({"type":"turn.completed"}))
''')
        exe.chmod(0o700)
        store = Store(self.root / "scoped.db")
        self.addCleanup(store.close)
        store.action("save_settings", {"codex_command": str(exe)})
        params = dict(members=["codex"], confirmed=True, adaptive=True, codex_chatgpt=True)
        project = store.action("create_project", {"name": "separate"})
        with self.assertRaises(ValueError):
            store.action("set_partner_team", {**params, "project_id": project["id"], "project_version": project["updated_at"]})
        team = store.action("set_partner_team", params)["team"]
        pool = teams.authorized_pool(None, store._settings(), team["version"])
        self.assertTrue(pool["codex"]["chatgpt"])
        with self.assertRaises(ValueError):
            teams.planner_route({"runtime": "kimi"}, pool)
        self.assertNotIn("chatgpt", teams.local_route("codex", "", store._settings()))
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fixture", "OPENAI_BASE_URL": "fixture", "CODEX_API_KEY": "fixture"}):
            for lead, question in (("qing", "帮我写标题，你来统筹"), ("yan", "只让 Codex 写标题")):
                receipt = store.action("chat_partner", dict(request_id="team-verify-" + lead, partner=lead, question=question))
                key = receipt["work_id"]
                for _ in range(500):
                    if key not in store._workers:
                        break
                    time.sleep(.02)
                item = store.get("mission", key)
                self.assertEqual(item["status"], "NeedsReview", item["note"])
                self.assertEqual(item["result"], "海风")
                self.assertTrue(item["planner_choice"]["chatgpt"])
                self.assertEqual(item["authority"], "D" if lead == "qing" else "A")
        runs = store.all("agent_run")
        self.assertEqual(len(runs), 2)
        self.assertTrue(all(r["chatgpt"] for r in runs))
        args = ("codex", command_stamp(str(exe)), runs, [], {}, {})
        self.assertIsNone(channel_health.snapshot(*args)["last_response_at"])
        self.assertTrue(channel_health.snapshot(*args, chatgpt=True)["last_response_at"])
        store.channel_checks["codex", command_stamp(str(exe)), "login"] = {"at": "9999", "state": "required"}
        query = {"partner": "yan", "request_id": "scoped-health", "question": "你能派 Codex 干活吗？"}
        turn = store.get("partner_turn", store.action("chat_partner", query)["id"])
        self.assertIn("持续统筹 D · Codex (ChatGPT)", turn["answer"])
        self.assertTrue(turn["channels"][0]["last"])
        self.assertFalse(turn["channels"][0]["login_needed"])
        ordinary = store.action("chat_partner", {**query, "project_id": project["id"],
                                "project_version": project["updated_at"], "request_id": "ordinary-health"})
        ordinary = store.get("partner_turn", ordinary["id"])
        self.assertTrue(ordinary["channels"][0]["login_needed"])
        self.assertFalse(ordinary["channels"][0]["last"])
        self.assertEqual(len(store.all("agent_run")), 2)

    def test_kimi_registry_and_local_read_failures_are_not_auth_or_quota_errors(self):
        class Process(FakeAgentProcess):
            def behave(self, prompt):
                return "", message, 1

        with patch("server.runtime.subprocess.Popen", Process):
            for message, hint in (("Permission denied (os error 13) opening /private/owner/workspaces.json", "工作区登记"),
                                  ("Failed to read /private/owner/settings: Operation not permitted (os error 1)", "文件访问"),
                                  ("403 Permission denied by service", "")):
                logs = []
                outcome = execute(RUNTIMES["kimi"].for_mission(), "fixture", "test", self.root, lambda _: None, logs.append)
                self.assertFalse(outcome.succeeded)
                if hint:
                    self.assertIn(hint, outcome.error)
                    self.assertNotIn("/private/owner", str(logs) + outcome.error)
                else:
                    self.assertEqual(outcome.error, message)

    def test_kimi_code_label_requires_the_matching_provider_and_never_switches_the_default(self):
        config = self.root / "config.toml"
        with patch.dict(os.environ, {"KIMI_CODE_HOME": str(self.root)}):
            for base, key, matches in (("https://api.kimi.com/coding/v1", "", True),
                                       ("https://example.invalid", "", False),
                                       ("https://api.kimi.com/coding/v1", "fixture-key", False)):
                config.write_text(f"""default_model = "custom"
[providers."managed:kimi-code"]
type = "kimi"
base_url = "{base}"
api_key = "{key}"
oauth = {{ storage = "fixture-reference" }}
[models."kimi-code/kimi-for-coding"]
provider = "managed:kimi-code"
[models.custom]
provider = "other"
""")
                found = RUNTIMES["kimi"].models("unused")
                self.assertEqual(found["default"], "custom")
                self.assertEqual("登录配置" in found["models"][0]["label"], matches)
                self.assertNotIn("fixture", json.dumps(found))

    @unittest.skipUnless(sys.platform == "darwin", "requires sandbox-exec")
    def test_kimi_mission_registry_uses_private_home_and_cannot_write_elsewhere(self):
        home, work, outside = [self.root / folder for folder in ("home", "job", "other")]
        for folder in (home / ".kimi-code", work, outside):
            folder.mkdir(parents=True)
        stub = self.root / "client"
        stub.write_text("""#!/bin/sh
set -e
echo 'test' > "$KIMI_CODE_HOME/workspaces.json"
echo 'test' > "$TMPDIR/probe"
echo '{"role":"assistant","content":"saved"}'
""")
        stub.chmod(0o700)
        for folder in (home / ".kimi-code", outside):
            with patch.dict(os.environ, {"HOME": str(home), "KIMI_CODE_HOME": str(folder), "LC_ALL": "C"}):
                outcome = execute(RUNTIMES["kimi"].for_mission(), str(stub), "test", work,
                                  lambda _: None, lambda _: None, model="kimi-code/kimi-for-coding")
            if folder == outside:
                self.assertFalse(outcome.succeeded)
                self.assertIn("工作区登记", outcome.error)
                self.assertFalse((outside / "workspaces.json").exists())
            else:
                self.assertTrue(outcome.succeeded, outcome.error)
                self.assertEqual(outcome.result, "saved")
                self.assertTrue((folder / "workspaces.json").exists())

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
