import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from server.app import make_handler
from server.partners import ask_codex
from server.store import Store


class PartnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "db.sqlite3"
        self.store = Store(self.path)
        self.addCleanup(lambda: self.store.close())
        self.prompts = []

        def reply(executable, cancel, instructions, prompt, receive):
            self.prompts.append((instructions, prompt))
            receive("session", {"model": "local-test"})
            receive("delta", {"id": "x", "text": "回答"})
            receive("message", {"id": "x", "text": "回答完成"})

        for mock in [patch.object(Store, "codex_command", return_value="local-test"),
                     patch("server.partners.ask_codex", side_effect=reply)]:
            mock.start()
            self.addCleanup(mock.stop)

    def send(self, who, question, key="request-1", **extra):
        result = self.store.action("chat_partner", {"partner": who, "question": question, "request_id": key, **extra})
        for _ in range(200):
            if not self.store.partner_view(who)["busy"]:
                break
            time.sleep(0.01)
        self.assertFalse(self.store.partner_view(who)["busy"])
        return self.store.get("partner_turn", result["id"])

    def test_private_is_local_shared_is_explicit_and_forgetting_invalidates_context(self):
        private = self.store.action("remember_partner", {"partner": "qing", "text": "只告诉晴"})
        common = self.store.action("remember_partner", {"partner": "qing", "scope": "shared", "text": "一起记得"})
        sent = self.send("qing", "晴的私信")
        self.assertEqual(sent["answer"], "回答完成")
        self.assertIn("只告诉晴", self.prompts[-1][1])
        self.store.action("set_partner", {"partner": "yan"})
        self.send("yan", "换个话题", "request-2")
        rules, prompt = self.prompts[-1]
        self.assertIn("砚", rules)
        self.assertIn("一起记得", prompt)
        self.assertNotIn("只告诉晴", prompt)
        self.assertNotIn("晴的私信", prompt)
        with self.assertRaises(ValueError):
            self.store.action("forget_partner", {"partner": "yan", "id": private["id"], "version": private["updated_at"]})
        self.store.action("forget_partner", {"partner": "yan", "id": common["id"], "version": common["updated_at"]})
        self.send("qing", "下一轮", "request-3")
        self.assertIn("只告诉晴", self.prompts[-1][1])
        self.assertNotIn("一起记得", self.prompts[-1][1])
        self.assertNotIn("晴的私信", self.prompts[-1][1])
        self.assertEqual(len(self.store.partner_view("qing")["turns"]), 2)
        self.assertEqual(len(self.store.partner_view("yan")["turns"]), 1)
        self.assertEqual(self.store.all("task"), [])
        self.assertEqual(self.store.all("agent_run"), [])

    def test_no_private_text_in_state_ordinary_export_or_events_backup_restores(self):
        self.send("qing", "仅供本人阅读")
        self.store.action("remember_partner", {"partner": "qing", "text": "自用约定"})
        snapshot = self.store.action("create_backup", {})
        ordinary = Path(self.store.action("export_data", {})["path"]).read_text()
        material = ordinary + json.dumps(self.store.state(), ensure_ascii=False)
        for word in ("仅供本人阅读", "自用约定"):
            self.assertNotIn(word, material)
        self.store.action("clear_partner", {"confirm": True, "partner": "qing"})
        self.assertFalse(self.store.partner_view("qing")["turns"])
        self.store.action("restore_backup", snapshot)
        self.assertEqual(self.store.partner_view("qing")["turns"][0]["question"], "仅供本人阅读")

    def test_retries_restart_and_invalid_payloads(self):
        one = self.send("qing", "第一轮")
        two = self.send("qing", "第一轮")
        self.assertEqual(one["id"], two["id"])
        self.assertEqual(len(self.prompts), 1)
        self.send("qing", "第二轮", "request-2")
        self.assertIn("第一轮", self.prompts[-1][1])
        for sample in ({"partner": "yan", "request_id": "request-1", "question": "第一轮"},
                       {"partner": [], "request_id": "request-4", "question": "问题"},
                       {"partner": "qing", "request_id": 2, "question": "问题"}):
            with self.assertRaises(ValueError):
                self.store.action("chat_partner", sample)
        self.store.put("partner_turn", {**one, "status": "Running"})
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.get("partner_turn", one["id"])["status"], "Interrupted")
        self.assertEqual(len(self.prompts), 2)

    def test_cancel_rejects_late_reply_and_other_partner(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def wait(executable, cancel, instructions, prompt, receive):
            gate.wait(2)
            receive("message", {"id": "x", "text": "迟到"})

        with patch("server.partners.ask_codex", side_effect=wait):
            item = self.store.action("chat_partner", {"partner": "yan", "request_id": "request-a", "question": "试试"})
            with self.assertRaises(ValueError):
                self.store.action("stop_partner", {"partner": "qing", "id": item["id"]})
            worker = self.store._workers[item["id"]]
            self.store.action("stop_partner", {"partner": "yan", "id": item["id"]})
            gate.set()
            worker.join(2)
        turn = self.store.get("partner_turn", item["id"])
        self.assertEqual((turn["status"], turn["answer"]), ("Canceled", ""))

    def test_stale_edits_and_failed_transactions(self):
        item = self.store.action("remember_partner", {"partner": "yan", "text": "星期一"})
        update = {"partner": "yan", "id": item["id"], "version": item["updated_at"], "text": "星期三"}
        self.store.action("remember_partner", update)
        with self.assertRaises(ValueError):
            self.store.action("remember_partner", update)
        with self.assertRaises(RuntimeError):
            with self.store.atomic():
                self.store.put("partner_memory", {"scope": "shared", "text": "回滚"})
                with self.store.atomic():
                    self.store.event("ShouldRollback")
                self.store.delete("partner_memory", item["id"])
                raise RuntimeError()
        self.assertEqual([i["text"] for i in self.store.all("partner_memory")], ["星期三"])
        self.assertFalse(any(e["type"] == "ShouldRollback" for e in self.store.events()))

    def test_work_discussions_only_use_selected_summary_and_current_owner(self):
        item = self.store.put("mission", {"goal": "只讨论访客区", "lead": "qing", "status": "Accepted",
                                          "messages": [{"target": "goal", "text": "这次改用蓝色"},
                                                       {"target": "peer", "text": "只发给协作者"}],
                                          "revision": 4, "result": "我的结论" + "文" * 1600 + "结尾",
                                          "work_path": "私密路径", "references": ["旧的会话"], "decisions": ["隐藏约定"]})
        ref = {"mission_id": item["id"], "observed_at": item["updated_at"]}
        self.send("qing", "私人的话", "private-a")
        self.send("qing", "刚才的结论合理吗", "with-goal", **ref)
        context = self.prompts[-1][1]
        for value in ("只讨论访客区", "我的结论", "这次改用蓝色"):
            self.assertIn(value, context)
        for value in ("私人的话", "私密路径", "旧的会话", "隐藏约定", "结尾", "只发给协作者"):
            self.assertNotIn(value, context)
        self.send("qing", "聊点别的", "private-b")
        self.assertNotIn("刚才的结论合理吗", self.prompts[-1][1])
        self.assertIn("私人的话", self.prompts[-1][1])
        with self.assertRaises(ValueError):
            self.send("yan", "越界", "bad-owner", **ref)
        changed = self.store.put("mission", {**item, "lead": "yan"})
        with self.assertRaises(ValueError):
            self.send("qing", "过期", "bad-stamp", **ref)
        with self.assertRaises(ValueError):
            self.send("yan", "过期", "bad-stamp", **ref)
        self.send("yan", "重新核对", "new-owner", mission_id=item["id"], observed_at=changed["updated_at"])
        self.assertNotIn("刚才的结论合理吗", self.prompts[-1][1])
        self.assertEqual(self.store.get("mission", item["id"]), changed)
        self.assertFalse(self.store.all("agent_run"))

    def test_codex_discussion_is_ephemeral_and_read_only(self):
        with patch("server.partners.CodexLearningSession") as session:
            ask_codex("/test", threading.Event(), "dialog", "text", Mock())
            session.return_value.run.assert_called_once_with("text", output_schema=None, ephemeral=True,
                                                            instructions="dialog", model="", effort="")

    def test_disallow_other_web_origins_including_another_local_port(self):
        handler = object.__new__(make_handler(self.store, Path(".")))
        handler.headers = {"Host": "127.0.0.1:1234", "Origin": "http://127.0.0.1:3333", "Content-Type": "application/json"}
        handler._json = Mock()
        handler.path = "/api/partners/qing"
        handler.do_GET()
        self.assertEqual(handler._json.call_args.args[0], 403)
        handler.path = "/api/action/set_partner"
        handler.do_POST()
        self.assertEqual(handler._json.call_args.args[0], 403)
        handler.headers["Origin"] = "http://127.0.0.1:1234"
        handler.path = "/api/partners/yan"
        handler.do_GET()
        self.assertEqual(handler._json.call_args.args[0], 200)
