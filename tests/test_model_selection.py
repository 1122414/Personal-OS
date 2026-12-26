"""Only synthetic local catalogs. Never read a developer's model credentials or contact providers."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_fakes import FakeAgentProcess
from server.runtime import RUNTIMES, can_resume, discover_models, execute, model_choice
from server.store import Store


class ModelSelectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(self.root / "codex"),
                                                 "KIMI_CODE_HOME": str(self.root / "kimi")}))
        for channel in ("kimi", "codex"):
            (self.root / channel).mkdir()
        (self.root / "codex/config.toml").write_text('model="astra"\n')
        self.cache = self.root / "codex/models_cache.json"
        self.cache.write_text(json.dumps({"models": [
            {"slug": "astra", "display_name": "Astra", "supported_reasoning_levels": [
                {"effort": k} for k in ("low", "medium", "high", "xhigh", "max", "ultra", "persistent", "bad-flag")]},
            {"slug": "small", "supported_reasoning_levels": [{"effort": "low"}]},
            {"slug": "internal", "visibility": "hide"}, None]}))
        (self.root / "kimi/config.toml").write_text("""
default_model = "kimi/k3"
[providers.local]
type = "kimi"
api_key = "not-for-display"
[providers.other]
type = "openai"
[models."kimi/k3"]
provider = "local"
support_efforts = ["low", "high", "max"]
[models.speed]
provider = "local"
[models.custom]
provider = "other"
support_efforts = ["max"]
""")

    def test_catalog_filters_and_refreshes_without_a_cli_call(self):
        codex, kimi = RUNTIMES["codex"], RUNTIMES["kimi"]
        with patch("server.runtime._cli_output", side_effect=AssertionError):
            listing = discover_models(codex, "/test")
            self.assertEqual([m["id"] for m in listing["models"]], ["astra", "small"])
            self.assertEqual(listing["models"][0]["efforts"], ["low", "medium", "high", "xhigh", "max", "ultra", "persistent"])
            self.assertEqual(model_choice(codex, "", "persistent"), {"model": "astra", "effort": "persistent"})
            listing = discover_models(kimi, "/test")
            self.assertNotIn("not-for-display", json.dumps(listing))
            self.assertEqual([m["efforts"] for m in listing["models"]], [["low", "high", "max"], [], []])
            self.cache.write_text('{"models":[]}')
            with self.assertRaises(ValueError):
                model_choice(codex, "astra", "persistent")
            self.assertEqual(model_choice(codex, "custom"), {"model": "custom"})

    def test_unknown_or_conflicting_options_cannot_reach_a_process(self):
        for channel, name, level in [
            ("kimi", "kimi/k3", "persistent"), ("kimi", "speed", "high"), ("kimi", "custom", "max"),
            ("codex", "small", "max"), ("codex", "astra", 'low" -c other'), ("codex", "astra", ["high"]),
            ("cursor", "", "high"), ("cursor", "a[effort=high]", "max"), ("cursor", "a[context=1m] --flag", "low"),
            ("multica", "custom", ""), ("glm", "--flag", ""), ("claude", {}, "high")]:
            with self.subTest(channel=channel, level=level), self.assertRaises(ValueError):
                model_choice(RUNTIMES[channel], name, level)

    def test_codex_first_and_resume_and_cli_overrides(self):
        for session in ("", "previous"):
            cmd = RUNTIMES["codex"].turn_command("codex", self.root, self.root / "out", "", session,
                                                "astra", keep_session=True, effort="persistent")
            start = 3 if session else 2
            self.assertEqual(cmd[start:start + 4], ["-m", "astra", "-c", 'model_reasoning_effort="persistent"'])
            self.assertEqual("resume" in cmd, bool(session))
        for channel in ("claude", "glm", "gemini", "workbuddy"):
            cmd = RUNTIMES[channel].turn_command("cli", self.root, self.root, "p", "s", "chosen", effort="high")
            self.assertEqual(cmd[1:5], ["--model", "chosen", "--effort", "high"])
        cursor = RUNTIMES["cursor"].for_mission()
        cmd = cursor.turn_command("agent", self.root, self.root, "p", model="opus[context=1m]", effort="high")
        self.assertEqual(cmd[1:3], ["--model", "opus[context=1m,effort=high]"])
        self.assertNotIn("--force", cmd)

    def test_kimi_child_environment_and_managed_scratch_are_independent(self):
        seen = []

        class Process(FakeAgentProcess):
            def behave(self, prompt):
                seen.append((self.command, self.kwargs["env"]))
                return '{"role":"assistant","content":"ok"}', "", 0

        original = os.environ.get("KIMI_MODEL_THINKING_EFFORT")
        with patch("server.runtime.subprocess.Popen", Process), patch("server.runtime.SANDBOX_EXEC", "/bin/sh"):
            for level in ("high", "max", ""):
                result = execute(RUNTIMES["kimi"].for_mission(), "/test", "p", self.root, lambda _: None, lambda _: None,
                                 model="kimi/k3", effort=level)
                self.assertTrue(result.succeeded, result.error)
        self.assertEqual([e.get("KIMI_MODEL_THINKING_EFFORT") for _, e in seen], ["high", "max", original])
        self.assertEqual(len({e["TMPDIR"] for _, e in seen}), 3)
        self.assertTrue(all("kimi/k3" in c and "--effort" not in c for c, _ in seen))
        self.assertEqual(os.environ.get("KIMI_MODEL_THINKING_EFFORT"), original)

    def test_workbuddy_lite_only_uses_the_shipped_entry(self):
        app = self.root / "WorkBuddy.app/Contents"
        script = app / "Resources/cli/bin/codebuddy"
        electron = app / "MacOS/Electron"
        electron.parent.mkdir(parents=True)
        electron.touch(mode=0o700)
        dist = script.parent.parent / "dist"
        dist.mkdir(parents=True)
        (dist / "codebuddy-lite-wb.mjs").touch()
        self.assertIn("CODEBUDDY_FORCE_LITE_WB_BUNDLE=1", RUNTIMES["workbuddy"].launcher(str(script)))

    def test_cursor_model_authentication_error_and_conflicting_opus_receipt(self):
        cursor = RUNTIMES["cursor"].for_mission()
        with patch("server.runtime._cli_output", return_value="Error: authentication token. Run cursor-agent login") as read:
            listing = discover_models(cursor, str(self.root / "cursor"))
            self.assertEqual(listing["issue"], "login")
            self.assertEqual(listing["models"], [])
            self.assertNotIn("token", str(listing))
            read.return_value = "opus-5.6 - Claude Opus 5.6"
            self.assertEqual(discover_models(cursor, str(self.root / "cursor"))["models"][0]["id"], "opus-5.6")

        class Process(FakeAgentProcess):
            def behave(self, prompt):
                events = [{"type": "system", "subtype": "init", "model": actual},
                          {"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}]}},
                          {"type": "result", "result": "ok", "is_error": False}]
                return "\n".join(map(json.dumps, events)), "", 0

        with patch("server.runtime.subprocess.Popen", Process), patch("server.runtime.SANDBOX_EXEC", "/bin/sh"):
            for actual, valid in (("Claude Opus 5.6", True), ("opus-5-6[effort=max]", True),
                                  ("claude-sonnet", False), ("opus-5.5", False)):
                result = execute(cursor, "/test", "p", self.root, lambda _: None, lambda _: None, model="opus-5.6")
                self.assertEqual(result.succeeded, valid, actual)
                self.assertEqual(result.reported_model, actual)
                if not valid:
                    self.assertNotIn("ok", result.result)

    def test_antigravity_models_are_filtered_from_cli_text(self):
        with patch("server.runtime._cli_output", return_value="* gemini-demo (default)\n  claude-sample - Test"):
            rows = RUNTIMES["gemini"].models("agy")["models"]
        self.assertEqual([m["id"] for m in rows], ["gemini-demo", "claude-sample"])

    def test_learning_level_retained_for_retry_and_invalid_choice_never_saves_a_question(self):
        store = Store(self.root / "db.sqlite3")
        self.addCleanup(store.close)
        topic = store.action("create_learning_topic", {"title": "对话测试"})
        payload = {"id": topic["id"], "text": "怎么用？", "request_id": "local-selection", "model": "astra"}
        with self.assertRaises(ValueError):
            store.action("send_learning_message", {**payload, "effort": "bogus"})
        self.assertFalse(store.all("learning_message"))
        with patch("server.learning.CodexLearningSession") as client:
            client.return_value.run.side_effect = ValueError("synthetic failure")
            question = store.action("send_learning_message", {**payload, "effort": "ultra"})
            for attempt in range(2):
                if attempt:
                    store.action("retry_learning", {"id": question["id"]})
                for _ in range(100):
                    if not store._workers:
                        break
                    time.sleep(0.01)
                self.assertFalse(store._workers)
                self.assertEqual(client.return_value.run.call_count, attempt + 1)
                kwargs = client.return_value.run.call_args.kwargs
                self.assertEqual((kwargs["model"], kwargs["effort"]), ("astra", "ultra"))

    def test_explicit_channel_defaults_merge_and_reset_only_the_requested_channel(self):
        store = Store(self.root / "db.sqlite3")
        self.addCleanup(store.close)
        def save(channel, name, level):
            store.action("save_settings", {"model_default": {"runtime": channel, "model": name, "effort": level}})
            return store.state()["settings"]["model_defaults"]

        save("codex", "astra", "persistent")
        choices = save("kimi", "kimi/k3", "max")
        self.assertEqual(choices["codex"]["effort"], "persistent")
        with self.assertRaises(ValueError):
            save("kimi", "kimi/k3", "ultra")
        self.assertEqual(save("codex", "", ""), {"kimi": {"model": "kimi/k3", "effort": "max"}})
        self.assertEqual(save("kimi", "", ""), {})

    def test_manual_task_reset_and_resume_do_not_leak_the_previous_override(self):
        store = Store(self.root / "db.sqlite3")
        self.addCleanup(store.close)
        project = store.action("create_project", {"name": "demo", "workspace_path": str(self.root)})
        task = store.action("create_task", {"title": "first", "project_id": project["id"], "runtime": "codex",
                                            "model": "astra", "effort": "persistent"})
        runtime = RUNTIMES["codex"]
        self.assertTrue(can_resume(runtime, task, {"model": "astra", "effort": "high"}))
        self.assertFalse(can_resume(runtime, task, {"model": "astra"}))
        self.assertFalse(can_resume(runtime, task, {"model": "small", "effort": "low"}))
        with self.assertRaises(ValueError):
            store.action("update_task", {"id": task["id"], "model": "small", "effort": "persistent"})
        smaller = store.action("update_task", {"id": task["id"], "model": "small"})
        self.assertFalse(smaller.get("effort"))
        store.action("update_task", {"id": task["id"], "effort": "low"})
        other = store.action("update_task", {"id": task["id"], "runtime": "kimi"})
        self.assertFalse(other.get("effort"))
        self.assertFalse(other["model"])

    def test_refresh_bypasses_model_cache_and_clears_stale_cache_on_login_error(self):
        cursor = RUNTIMES["cursor"]
        exe = str(self.root / "cursor-refresh-test")
        with patch("server.runtime._cli_output", return_value="\x1b[32m* opus-5.6 - Claude Opus 5.6 (default)\x1b[0m\n• sonnet-5 - Claude Sonnet 5") as read:
            first = discover_models(cursor, exe)
            self.assertEqual([m["id"] for m in first["models"]], ["opus-5.6", "sonnet-5"])
            self.assertEqual(first["default"], "opus-5.6")
            read.return_value = "opus-5.7 - Claude Opus 5.7 (current)"
            self.assertEqual(discover_models(cursor, exe)["models"][0]["id"], "opus-5.6")
            refreshed = discover_models(cursor, exe, refresh=True)
            self.assertEqual(refreshed["models"][0]["id"], "opus-5.7")
            self.assertEqual(refreshed["default"], "opus-5.7")
            read.return_value = "Error: Authentication required. Run 'agent login'."
            expired = discover_models(cursor, exe, refresh=True)
            self.assertEqual(expired["issue"], "login")
            self.assertEqual(expired["models"], [])
            self.assertEqual(discover_models(cursor, exe)["issue"], "login")

    def test_antigravity_and_workbuddy_models_parse_ansi_login_and_local_metadata(self):
        with patch("server.runtime._cli_output", return_value="\x1b[31mError: Authentication required\x1b[0m"):
            self.assertEqual(RUNTIMES["gemini"].models("agy")["issue"], "login")
        with patch("server.runtime._cli_output", return_value="\x1b[1m* gemini-3.8-pro (default)\x1b[0m\n  claude-opus-5-5 - Claude Opus"):
            parsed = RUNTIMES["gemini"].models("agy")
            self.assertEqual([m["id"] for m in parsed["models"]], ["gemini-3.8-pro", "claude-opus-5-5"])
            self.assertEqual(parsed["default"], "gemini-3.8-pro")
        wb_home = self.root / "workbuddy"
        wb_home.mkdir()
        (wb_home / "models.json").write_text(json.dumps([
            {"id": "codex/gpt-6.3-astra", "name": "GPT 6.3 Astra", "apiKey": "secret-token", "url": "http://127.0.0.1:9",
             "supportsImages": True, "reasoning": {"supportedEfforts": ["low", "high", "ultra"]}},
            {"id": "extra/only-local", "name": "Only Local"},
        ]))
        with patch.dict(os.environ, {"WORKBUDDY_HOME": str(wb_home)}), \
                patch("server.runtime._cli_output", return_value="--model Currently supported: (auto, kimi-k2.5, custom-local:codex/gpt-6.3-astra)"):
            listing = RUNTIMES["workbuddy"].models("/fake/codebuddy")
        by_id = {m["id"]: m for m in listing["models"]}
        self.assertEqual(list(by_id), ["auto", "kimi-k2.5", "custom-local:codex/gpt-6.3-astra"])
        self.assertEqual(by_id["custom-local:codex/gpt-6.3-astra"]["label"], "GPT 6.3 Astra")
        self.assertEqual(by_id["custom-local:codex/gpt-6.3-astra"]["efforts"], ["low", "high"])
        self.assertTrue(by_id["custom-local:codex/gpt-6.3-astra"]["image_input"])
        self.assertNotIn("secret-token", json.dumps(listing))
        with patch.dict(os.environ, {"WORKBUDDY_HOME": str(wb_home)}), \
                patch("server.runtime._cli_output", return_value=""):
            fallback = RUNTIMES["workbuddy"].models("/fake/codebuddy")
        self.assertEqual([m["id"] for m in fallback["models"]], ["custom-local:codex/gpt-6.3-astra", "custom-local:extra/only-local"])
        self.assertIn(".workbuddy", RUNTIMES["workbuddy"].state_paths)
