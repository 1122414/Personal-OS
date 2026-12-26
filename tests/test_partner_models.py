"""Local fixtures only. No user configuration or model traffic."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from server import conductor
from server.runtime import Outcome, RUNTIMES
from server.store import Store


class PartnerModelTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(folder) / "test.db")
        self.addCleanup(self.store.close)
        self.calls = []
        self.n = 0
        self.enterContext(patch.object(Store, "codex_command", return_value=sys.executable))
        self.enterContext(patch.object(RUNTIMES["cursor"], "command_path", return_value=sys.executable))
        self.enterContext(patch("server.partners.ask_codex", side_effect=self.answer))
        self.enterContext(patch.object(RUNTIMES["cursor"], "run", side_effect=self.other))

    def answer(self, exe, cancel, rules, prompt, receive, *schema, **choice):
        self.calls.append(("codex", rules + prompt, choice))
        receive("message", {"id": "a", "text": "晴的结论"})

    def other(self, exe, prompt, workspace, on_start, on_log, settings, **options):
        self.calls.append(("cursor", prompt, options))
        self.assertFalse(list(workspace.iterdir()))
        return Outcome(True, result="砚的反例")

    def set_model(self, name="yan", **extra):
        return self.store.action("set_partner_model", {"partner": name, "runtime": "cursor",
                                 "model": "claude-opus-5.6", "effort": "high", **extra})

    def send(self, name, question, **extra):
        self.n += 1
        args = dict(partner=name, question=question, request_id="model-check-" + str(self.n), **extra)
        key = self.store.action("chat_partner", args)["id"]
        for _ in range(300):
            if not self.store.partner_view(name)["busy"]:
                break
            time.sleep(.01)
        turn = self.store.get("partner_turn", key)
        self.assertEqual(turn["status"], "Finished", turn)
        self.assertEqual(self.store.action("chat_partner", args)["id"], key)
        return turn

    def test_separate_settings_and_ephemeral_override_do_not_move_memory(self):
        self.store.action("remember_partner", {"partner": "yan", "text": "只给砚的偏好"})
        self.send("yan", "先前的私信")
        saved = self.set_model()
        with self.assertRaises(ValueError):
            self.set_model()
        self.assertEqual(self.send("yan", "新通道")["runtime"], "cursor")
        self.assertEqual(self.calls[-1][2], {"model": saved["model"], "effort": "high"})
        self.assertNotIn("先前的私信", self.calls[-1][1])
        self.assertNotIn("只给砚的偏好", self.calls[-1][1])
        self.set_model(memory=True, version=saved["version"])
        self.send("yan", "说说你的看法")
        self.assertIn("只给砚的偏好", self.calls[-1][1])
        self.assertNotIn("先前的私信", self.calls[-1][1])
        self.send("yan", "这一条", partner_runtime="codex", model="another")
        self.assertEqual(self.calls[-1][0], "codex")
        self.assertNotIn("只给砚的偏好", self.calls[-1][1])
        self.assertEqual(self.send("yan", "恢复默认")["runtime"], "cursor")
        self.assertEqual(self.send("qing", "普通聊天")["runtime"], "codex")
        for invalid in ("claude", "multica", "arbitrary", []):
            with self.assertRaises(ValueError):
                self.set_model("qing", runtime=invalid)

    def test_council_two_blind_opinions_one_synthesis_no_tools_or_private_context(self):
        self.set_model(memory=True)
        self.store.action("remember_partner", {"partner": "qing", "scope": "shared", "text": "敏感约定"})
        self.send("qing", "此前私信")
        turn = self.send("qing", "晴和砚讨论一下夜景")
        self.assertEqual([o["partner"] for o in turn["opinions"]], ["qing", "yan"])
        self.assertEqual([r[0] for r in self.calls[1:]], ["codex", "cursor", "codex"])
        for _, text, _ in self.calls[1:]:
            self.assertNotIn("此前私信", text)
            self.assertNotIn("敏感约定", text)
        self.assertNotIn("晴的结论", self.calls[2][1])
        self.assertIn("砚的反例", self.calls[3][1])
        self.assertFalse(self.store.all("mission"))

    def test_cursor_alias_requires_matching_model_and_never_uses_standalone_claude(self):
        phrase = "让 Cursor 里的 Claude Opus 5.6 改布局"
        self.assertTrue(self.send("qing", phrase)["rejected"])
        self.store.action("save_settings", {"model_default": {"runtime": "cursor", "model": "claude-opus-5.6"}})
        for question in [phrase, "让 Claude 改布局", "让 Opus 5.6 改布局"]:
            result = conductor.work_order(self.store, {"partner": "qing"}, question, "test", [])
            self.assertEqual((result["runtime"], result["model"]), ("cursor", "claude-opus-5.6"))
        self.assertTrue(self.send("qing", "请 Claude Code 写文件")["rejected"])
        self.assertTrue(self.send("qing", "让 Claude Opus 5.5 修改")["rejected"])
        self.assertFalse(self.calls)

    def test_explicit_partner_override_applies_to_one_turn_only(self):
        self.set_model()
        self.send("qing", "晴，这次你用 Cursor 里的 Claude Opus 5.6，谈谈想法")
        self.assertEqual(self.calls[-1][2]["model"], "claude-opus-5.6")
        self.send("qing", "再聊一会")
        self.assertEqual(self.calls[-1][0], "codex")
        self.assertNotIn("谈谈想法", self.calls[-1][1])

    def test_planner_and_worker_are_independent(self):
        self.set_model()
        def plan(*args, **kwargs):
            self.calls.append(("cursor", args[1], kwargs))
            return Outcome(True, result=json.dumps(dict(strategy="single", reason="足够", peer_assignment="")))
        def write(exe, prompt, workspace, start, *args, **kwargs):
            start(Mock())
            return Outcome(True, result="ok")
        with patch.object(RUNTIMES["cursor"], "run", side_effect=plan), \
                patch.object(RUNTIMES["codex"], "command_path", return_value=sys.executable), \
                patch.object(RUNTIMES["codex"], "run", side_effect=write):
            turn = self.send("yan", "帮我研究一下蓝色")
            key = turn["work_id"]
            for _ in range(150):
                if key not in self.store._workers:
                    break
                time.sleep(.02)
            mission = self.store.get("mission", key)
            self.assertEqual(mission["status"], "NeedsReview", mission["note"])
            self.assertEqual(mission["strategy"], "single")
            self.assertEqual(mission["planner_choice"]["runtime"], "cursor")
            self.assertEqual(self.calls[0][2]["model"], "claude-opus-5.6")
            self.assertEqual(mission["routes"]["writer"]["model"], "")

    def test_progress_is_not_part_of_a_decision_or_saved_chat(self):
        from server import partner_models
        import threading

        def stream(exe, cancel, rules, prompt, receive, *schema, **choice):
            receive("delta", {"id": "note", "text": "中间进度"})
            receive("message", {"id": "note", "text": "中间进度", "phase": "commentary"})
            receive("message", {"id": "final", "text": '{"final":true}', "phase": "final_answer"})
        with patch("server.partners.ask_codex", side_effect=stream):
            self.assertEqual(self.send("qing", "今天读了什么？")["answer"], '{"final":true}')
        raw = partner_models.collect(stream, {"runtime": "codex"}, "mock", threading.Event(), "", "", {"type": "object"})
        self.assertEqual(json.loads(raw), {"final": True})

    def test_kimi_storage_denial_is_visible_without_disclosing_local_files(self):
        with patch.object(RUNTIMES["kimi"], "command_path", return_value=sys.executable), patch.object(
                RUNTIMES["kimi"], "run", return_value=Outcome(False, error="workspaces.json: Permission denied (os error 13) /private/owner")):
            key = self.store.action("chat_partner", {"partner": "yan", "partner_runtime": "kimi",
                "question": "本地示例", "request_id": "kimi-storage-1"})["id"]
            for _ in range(300):
                if not self.store.partner_view("yan")["busy"]:
                    break
                time.sleep(.01)
            turn = self.store.get("partner_turn", key)
            self.assertEqual(turn["failure_reason"], "storage")
            self.assertIn("工作区登记", turn["error"])
            self.assertNotIn("/private/owner", turn["error"])
            channel = next(a for a in self.store.state()["runtime"]["agents"] if a["id"] == "kimi")
            self.assertEqual(channel["last_failure"], "storage")
            self.assertFalse(channel["login_needed"])

    def test_partner_login_failure_surfaces_specific_hint_and_updates_channel_status(self):
        with patch.object(RUNTIMES["workbuddy"], "command_path", return_value=sys.executable), \
                patch.object(RUNTIMES["workbuddy"], "run",
                             return_value=Outcome(False, error="Authentication required. Please use /login command to sign in to your account")):
            key = self.store.action("chat_partner", {
                "partner": "qing", "question": "私密问题不要泄露", "request_id": "wb-login-1",
                "partner_runtime": "workbuddy", "model": "kimi-k2.5",
            })["id"]
            for _ in range(300):
                if not self.store.partner_view("qing")["busy"]:
                    break
                time.sleep(.01)
            turn = self.store.get("partner_turn", key)
            self.assertEqual(turn["status"], "Failed")
            self.assertEqual(turn["failure_reason"], "login")
            self.assertIn("/login", turn["error"])
            state = self.store.state()
            wb = next(a for a in state["runtime"]["agents"] if a["id"] == "workbuddy")
            self.assertTrue(wb["login_needed"])
            self.assertNotIn("私密问题不要泄露", json.dumps(state, ensure_ascii=False))
        with patch.object(RUNTIMES["workbuddy"], "command_path", return_value=sys.executable), \
                patch.object(RUNTIMES["workbuddy"], "run", return_value=Outcome(True, result="恢复正常")):
            ok = self.send("qing", "再次尝试", partner_runtime="workbuddy", model="kimi-k2.5")
            self.assertEqual(ok["answer"], "恢复正常")
            wb = next(a for a in self.store.state()["runtime"]["agents"] if a["id"] == "workbuddy")
            self.assertFalse(wb["login_needed"])
