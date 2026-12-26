"""Conversation actions exercise the actual Store and scheduler with synthetic clients only."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from server.conductor import assignees, classify
from server.runtime import RUNTIMES
from server.store import Store
from test_attachments import IMAGE, upload
from test_missions import LocalRuntime


ACP = """
import json, sys
from pathlib import Path
assert sys.argv[1:] == ["acp"]
for raw in sys.stdin:
    req = json.loads(raw)
    method = req["method"]
    if method == "initialize":
        response = {"agentCapabilities": {"promptCapabilities": {"image": True}}}
    elif method == "session/new":
        response = {"sessionId": "test-kimi"}
    elif method == "session/prompt":
        blocks = req["params"]["prompt"]
        assert [b["type"] for b in blocks] == ["text", "image"]
        Path("public.txt").write_text(blocks[0]["text"])
        reply = {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "已处理"}}
        print(json.dumps({"method": "session/update", "params": {"sessionId": "test-kimi", "update": reply}}))
        response = {"stopReason": "end_turn"}
    else:
        raise ValueError()
    print(json.dumps({"id": req["id"], "result": response}), flush=True)
"""


class Intents(unittest.TestCase):
    def test_requests_and_controls(self):
        for action, samples in {
            "capabilities": ["晴，你能调动 Kimi 干活吗？", "请检查Kimi是否可用", "你有没有权限派任务给 Kimi？"],
            "dispatch": ["晴，帮我研究一下最近热门的独立游戏。", "我希望你让 Kimi 做一份报告", "派 Kimi 查资料",
                         "请让 Kimi 和 Codex 一起处理", "Kimi 帮我整理清单", "请 Kimi 修复“页面切换后空白”的问题", "ask kimi for an outline"],
            "status": ["进展怎么样了？", "Kimi 在干什么", "有什么结果呢？", "汇报一下进度"],
            "pause": ["先暂停一下", "让 Kimi 暂停", "停一下"],
            "resume": ["请继续", "恢复执行", "继续 Kimi 的任务"],
            "cancel": ["晴，叫停 Kimi", "先把 Kimi 叫停", "取消这个任务", "停止", "让 Kimi 停下吧"],
            "handoff": ["转交给砚", "把这项任务交给晴"],
            "remember": ["记住，我喜欢先看结论", "晴，请帮我记住以后不要用过多的形容词。", "晴和砚都记住：图在前，说明在后"],
            "todo": ["添加到今天的待办：整理海报", "记个待办，给老朋友写信", "待办：看海", "帮我记条待办：让 Kimi 写总结"],
            "list_todos": ["今天的待办有哪些？", "我的待办", "查看今天的待办"],
            "propose": ["写个待办程序", "请 Kimi 设计一份海报，不要外发", "写一份报告"],
            "clarify": ["让 Kimi 干活", "派 Kimi"],
        }.items():
            for text in samples:
                with self.subTest(text=text):
                    self.assertEqual(classify(text), action)

    def test_private_discussion_is_not_a_command(self):
        self.assertEqual(classify("帮我写标题，你来统筹"), "dispatch")
        for query in ("帮我写标题，你来统筹吗？", "如果帮我写标题，你来统筹", "帮我写标题，先别执行，你来统筹"):
            self.assertNotEqual(classify(query), "dispatch")
        for text in ["如果让 Kimi 来做，效果怎样", "请问 Kimi 怎么用", "能不能派 Kimi 研究最近的独立游戏",
                     "先别派 Kimi", "只是讨论，叫停 Kimi", "我没让你叫停", "帮我做一份方案，先不要执行",
                     "“让 Kimi 写个程序”这句话怎么翻译", "帮我研究 ‘让 kimi 修 bug’", "比如让 Kimi 做",
                     "帮我分析一下我为什么不用 Kimi", "让 Kimi 部署到生产", "不要取消任务", "能暂停吗？",
                     "你去" * 3000 + "做", "请查看附件，简要说明其中的内容。", "翻译一下：派 Kimi 写总结",
                     "不要记住我的话", "我说的你们记住了吗？", "如果我说记个待办呢？", "别帮我记待办：订票",
                     "Can you ask Kimi to help?", "帮我研究一下前面的方案"]:
            with self.subTest(text=text[:60]):
                self.assertIn(classify(text), ("chat", "propose", "capabilities"))

    def test_recipient_and_research_subject_differ(self):
        self.assertEqual(assignees("让 Kimi 对比 Gemini 和 Cursor"), ["kimi"])
        self.assertEqual(assignees("帮我研究一下 Kimi 和 Gemini"), [])
        self.assertEqual(assignees("请 Kimi 研究，Codex 汇总"), ["kimi", "codex"])
        self.assertEqual(assignees("晴，安排 Kimi 和 GLM 做调研，由 Codex 复核"), ["kimi", "glm", "codex"])


class ConductorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.clients = {}
        for rid in ("kimi", "codex", "gemini", "cursor", "glm"):
            client = self.clients[rid] = LocalRuntime("writer")
            client.id = client.label = rid
        self.enterContext(patch.dict(RUNTIMES, self.clients))
        self.store = Store(self.root / "desk.sqlite3")
        self.addCleanup(self.store.close)
        self.enterContext(patch.object(Store, "codex_command", return_value=self.clients["codex"].binary))
        self.chat_prompts = []

        def reply(executable, cancel, instructions, prompt, receive, **options):
            self.chat_prompts.append(prompt)
            receive("message", {"id": "x", "text": "让 Kimi 去派发任务"})

        self.enterContext(patch("server.partners.ask_codex", side_effect=reply))
        self.plan = self.enterContext(patch("server.missions.plan_mission", return_value={
            "strategy": "single", "reason": "一次就够", "peer_assignment": ""}))
        self.n = 0

    def wait(self, key, predicate=None, kind="mission"):
        for _ in range(600):
            item = self.store.get(kind, key)
            if (predicate(item) if predicate else key not in self.store._workers):
                return item
            time.sleep(.015)
        self.fail("未收到预期状态，当前 " + str(item.get("note") or item.get("status")))

    def send(self, text, who="qing", request=None, **kw):
        self.n += 1
        result = self.store.action("chat_partner", {"partner": who, "question": text, **kw,
                                    "request_id": request or "dialog-id-" + str(self.n)})
        return self.wait(result["id"], kind="partner_turn")

    def test_named_workflows_only_match_deliberate_orders_in_scope(self):
        for command in ("晴，按「视觉复核」流程，优化标题", "按上次的流程，优化标题"):
            self.assertEqual(classify(command), "dispatch")
        for text in ("按「视觉复核」流程，是否合适？", "按「视觉复核」流程，", "按「严审」流程，删除原项目",
                     "按「视觉复核」流程，先别做", "比如按「复核」流程，优化标题", "请解释按「复核」流程，优化标题"):
            self.assertNotEqual(classify(text), "dispatch", text)
        missing = self.send("按「未知名称」流程，整理一份小结")
        self.assertTrue(missing.get("rejected"))
        self.assertEqual(self.store.all("mission"), [])
        self.assertFalse(self.chat_prompts)

    def test_missing_goal_prefills_explicit_recipient_without_invoking_or_sharing_history(self):
        first = self.send("派 Kimi 干活")
        self.assertEqual(first["action"], "clarify")
        self.assertIn("kimi", first["starter"].lower())
        self.assertFalse(self.store.all("agent_run"))
        self.assertFalse(self.chat_prompts)
        self.assertEqual(self.send(first["starter"])["action"], "clarify")
        self.assertEqual(self.send("派 Kimi", dialog_mode="delegate")["action"], "clarify")
        self.assertEqual(self.store.all("mission"), [])
        turn = self.send(first["starter"] + "整理一下这三份素材")
        mission = self.wait(turn["work_id"])
        self.assertEqual(mission["routes"]["writer"]["runtime"], "kimi")
        self.assertEqual(mission["goal"], turn["question"])
        self.assertEqual(len(self.clients["kimi"].invocations), 1)
        self.assertEqual(len(self.clients["codex"].invocations), 0)

    def test_owner_todos_are_explicit_private_commands_with_no_inference(self):
        first = self.send("记个待办：让 Kimi 复查明信片", request="todo-only")
        self.assertEqual(first["action"], "todo")
        self.assertEqual(first, self.send(first["question"], request="todo-only"))
        self.assertEqual(len(self.store.all("todo")), 1)
        self.assertEqual(self.store.all("todo")[0]["title"], "让 Kimi 复查明信片")
        self.assertFalse(self.store.all("todo")[0]["planned_date"])
        second = self.send("晴，添加到今天的待办：看画展")
        self.assertEqual(self.send("查看今天的待办")["todo_ids"], second["todo_ids"])
        self.assertEqual(self.send("我的待办", who="yan")["todo_ids"], first["todo_ids"] + second["todo_ids"])
        self.store.action("toggle_todo", {"id": second["todo_ids"][0]})
        self.assertFalse(self.send("今天的待办有哪些？")["todo_ids"])
        for bad in ("待办：" + "多"*201, "帮我记个待办："):
            self.assertTrue(self.send(bad)["rejected"])
        self.assertEqual(len(self.store.all("todo")), 2)
        self.assertFalse(self.store.all("mission"))
        self.assertFalse(self.chat_prompts)
        self.send("记个待办：这是聊天", dialog_mode="talk")
        self.assertEqual(len(self.store.all("todo")), 2)

    def test_shared_memory_requires_explicit_audience_in_current_turn(self):
        self.send("晴，请记住以后不要替我发布")
        self.assertEqual(len(self.store.partner_view("qing")["memories"]), 1)
        self.assertFalse(self.store.partner_view("yan")["memories"])
        self.send("你们都记住：结论放在最前面")
        shared = self.store.partner_view("yan")["memories"]
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]["text"], "结论放在最前面")
        self.assertFalse(self.store.all("mission"))
        self.assertFalse(self.chat_prompts)
        self.send("不要记住这句话")
        self.assertEqual(len(self.store.partner_view("qing")["memories"]), 2)

    def test_capability_receipts_and_real_dispatch_without_chat_model(self):
        client = self.clients["kimi"]
        with patch.object(Store, "codex_command", return_value=None):
            before = self.send("你能派 Kimi 干活吗")
            self.assertTrue(before["channels"][0]["found"])
            self.assertIsNone(before["channels"][0]["last"])
            self.assertEqual(self.store.all("mission"), [])
            turn = self.send("让 Kimi 对比 Gemini 和 Cursor", request="request-2")
            self.assertEqual(turn, self.send(turn["question"], request="request-2"))
            with self.assertRaisesRegex(ValueError, "同一请求"):
                self.send(turn["question"], request="request-2", dialog_mode="talk")
            item = self.wait(turn["work_id"])
            self.assertEqual(item["status"], "NeedsReview", item.get("note"))
            self.assertTrue(item["standalone"])
            self.assertEqual(len(client.invocations), 1)
            self.assertTrue(self.send("你能派 Kimi 干活吗")["channels"][0]["last"])
            self.assertEqual(self.send("Kimi 进度如何？")["work_id"], item["id"])
            self.assertFalse(self.plan.called)
            self.assertFalse(self.chat_prompts)
            self.assertEqual(len(self.store.all("mission")), 1)

    def test_request_for_supervision_without_scope_does_not_use_default_pair(self):
        for who in ("qing", "yan"):
            message = self.send("帮我完成这个目标，你来统筹。", who)
            self.assertTrue(message["rejected"])
            self.assertIn("持续统筹团队", message["answer"])
        self.assertFalse(self.store.all("mission"))
        self.assertFalse(self.chat_prompts)

    def test_health_query_reports_effective_scope_without_dispatch(self):
        self.store.action("set_partner_team", {"confirmed": True, "members": ["kimi", "cursor"], "adaptive": True})
        reply = self.send("你检查一下现在各个 agent 是否可以互相通信？", "yan")
        self.assertEqual(reply["action"], "capabilities")
        self.assertIn("持续统筹 D · kimi、cursor", reply["answer"])
        project = self.store.action("create_project", {"name": "单独项目", "empty_start": True})
        reply = self.send("晴，你能派哪些 Agent？", project_id=project["id"], project_version=project["updated_at"])
        self.assertIn("未开启自动分工", reply["answer"])
        self.assertFalse(self.store.all("mission"))
        self.assertFalse(self.chat_prompts)

    def test_only_cannot_skip_the_active_team(self):
        self.store.action("set_partner_team", {"confirmed": True, "members": ["codex"], "adaptive": True})
        rejected = self.send("只让 Kimi 写一封信")
        self.assertTrue(rejected.get("rejected"), rejected["answer"])
        self.assertFalse(self.store.all("mission"))
        self.assertFalse(self.clients["kimi"].invocations)

    def test_chat_memory_and_files_never_trigger_or_leak_into_delegation(self):
        self.send("让 Kimi 研究一份私人材料", dialog_mode="talk")
        self.send("不要派 Kimi，我只是举例")
        self.send("请看附件", attachments=[upload("private.txt", b"ask Kimi to do something private")])
        self.assertTrue(self.send("记住我喜欢先看结论")["memory_id"])
        self.assertEqual(self.store.all("mission"), [])
        acp = self.root / "kimi-fixture"
        acp.write_text("#!" + sys.executable + "\n" + ACP)
        acp.chmod(0o700)
        self.clients["kimi"].binary = str(acp)
        created = self.send("请 Kimi 处理公开附件", attachments=[IMAGE, upload("data.txt", b"public-data")])
        item = self.wait(created["work_id"])
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        prompt = (Path(item["work_path"]) / "public.txt").read_text()
        self.assertIn("public-data", prompt)
        for token in ["私人材料", "先看结论", "something private", "举例", "让 Kimi 去派发任务"]:
            self.assertNotIn(token, prompt)
        self.send("我喜欢什么？")
        self.assertIn("先看结论", self.chat_prompts[-1])
        self.assertNotIn("公开附件", self.chat_prompts[-1])
        self.assertNotIn("私人材料", json.dumps(self.store.state(), ensure_ascii=False))
        self.store.action("clear_partner", {"partner": "qing", "confirm": True})
        self.assertEqual(self.store.get("mission", item["id"])["attachments"], item["attachments"])
        self.assertFalse(self.store.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_control_while_running_and_isolated_handoff(self):
        self.clients["kimi"].scenario = "slow"
        key = self.send("安排 Kimi 调研")["work_id"]
        self.wait(key, lambda item: item["status"] == "Running")
        self.assertNotIn("work_id", self.send("取消任务", "yan"))
        self.assertEqual(self.send("暂停 Kimi")["work_id"], key)
        self.assertEqual(self.store.get("mission", key)["status"], "Paused")
        self.assertEqual(self.send("继续")["work_id"], key)
        self.assertEqual(self.send("交给砚")["work_id"], key)
        self.assertNotIn("work_id", self.send("取消任务"))
        self.assertEqual(self.send("叫停 Kimi", "yan")["work_id"], key)
        self.assertEqual(self.wait(key)["status"], "Canceled")
        self.assertEqual(len(self.store.all("mission")), 1)
        self.assertEqual(len(self.store.all("agent_run")), 1)
        self.assertEqual(self.store.partner_view("yan")["total"], 2)

    def test_project_binding_staleness_and_followup(self):
        source = self.root / "source"
        source.mkdir()
        p = self.store.action("create_project", {"name": "测试", "workspace_path": str(source)})
        question = "帮我研究一下组合问题"
        rejected = self.send(question, project_id=p["id"], project_version="old")
        self.assertTrue(rejected["rejected"])
        self.assertEqual(self.store.all("mission"), [])
        key = self.send(question, project_id=p["id"], project_version=p["updated_at"])["work_id"]
        item = self.wait(key)
        self.assertEqual(item["project_id"], p["id"])
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertTrue(self.plan.called)
        self.assertFalse((source / "page.txt").exists())
        opts = {"dialog_mode": "delegate", "work_id": key, "work_version": item["version"]}
        self.assertEqual(self.send("请多加一行摘要", **opts)["work_id"], key)
        self.assertEqual(self.wait(key)["revision"], 2)
        self.assertTrue(self.send("多加一行摘要", **opts)["rejected"])
        self.assertEqual(len(self.store.all("mission")), 1)

    def test_no_silent_fallback_and_no_guessing(self):
        self.assertTrue(self.send("让 Multica 处理调研")["rejected"])
        with patch.object(self.clients["kimi"], "command_path", return_value=None):
            self.assertTrue(self.send("让 Kimi 处理调研")["rejected"])
        self.assertEqual(self.store.all("agent_run"), [])
        ids = [self.send("让 Kimi 做" + arg)["work_id"] for arg in ("方案一", "方案二")]
        for key in ids:
            self.wait(key)
        self.assertSetEqual(set(self.send("取消任务")["candidates"]), set(ids))
        self.assertEqual(self.send("晴，进展怎么样了")["action"], "status")
        self.assertTrue(all(self.store.get("mission", k)["status"] == "NeedsReview" for k in ids))

    def test_active_amendments_wait_for_writer_coalesce_and_keep_budget(self):
        client = self.clients["kimi"]
        client.scenario = "slow"
        key = self.send("请 Kimi 研究颜色")["work_id"]
        self.wait(key, lambda x: x["status"] == "Running")
        first = self.send("补充：使用蓝色", request="amendment-1")
        self.assertEqual(self.send("补充：使用蓝色", request="amendment-1"), first)
        self.assertEqual(self.send("补充：最后加一行总结")["work_id"], key)
        item = self.wait(key)
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual((item["revision"], item["calls"]), (2, 2))
        self.assertEqual(item["evidence"]["revision"], 2)
        self.assertEqual(len(item["messages"]), 1)
        self.assertEqual(item["messages"][0]["text"].count("使用蓝色"), 1)
        self.assertIn("最后加一行总结", client.invocations[-1][1])
        self.assertIn("使用蓝色", client.invocations[-1][1])
        self.assertEqual(client.invocations[-1][2], "native-writer")
        self.assertIsNone(item["pending_update"])

    def test_pause_and_cancel_discard_queued_work(self):
        self.clients["kimi"].scenario = "slow"
        key = self.send("请 Kimi 研究颜色")["work_id"]
        self.wait(key, lambda x: x["status"] == "Running")
        self.send("暂停")
        self.send("补充：用粉色")
        self.assertTrue(self.store.get("mission", key)["pending_update"])
        self.send("叫停")
        item = self.wait(key)
        self.assertIsNone(item["pending_update"])
        self.assertEqual(len(self.store.all("agent_run")), 1)
        self.assertEqual(item["status"], "Canceled")

    def test_named_team_fan_in_and_independent_reviewer(self):
        for rid in ("kimi", "gemini", "glm"):
            self.clients[rid].role = "peer"
        self.clients["glm"].scenario = "review"
        ask = "晴，让 Kimi 搜集材料，Gemini 查找反例，Codex 汇总，GLM 独立复核"
        item = self.wait(self.send(ask)["work_id"])
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(item["strategy"], "team")
        self.assertEqual(len(item["sessions"]), 4)
        self.assertEqual(item["calls"], 4)
        self.assertEqual(item["routes"]["writer"]["runtime"], "codex")
        self.assertEqual(item["routes"][item["review_role"]]["runtime"], "glm")
        self.assertEqual(item["evidence"]["review"]["verdict"], "pass")
        self.assertFalse(self.plan.called)
        prompt = self.clients["codex"].invocations[0][1]
        self.assertEqual(prompt.count("建议保留窗外的海"), 2)
        self.assertNotIn("建议保留窗外的海", self.clients["glm"].invocations[0][1])
        self.assertEqual(len({c.invocations[0][0] for c in self.clients.values() if c.invocations}), 4)
        self.assertTrue((Path(item["work_path"]) / "combined.txt").exists())
        follow = self.store.action("continue_mission", {"id": item["id"], "version": item["version"], "target": "member2",
                                    "text": "只发给第二位协作者", "request_id": "member-2-only"})
        updated = self.wait(follow["id"])
        self.assertEqual(updated["evidence"]["digest"], item["evidence"]["digest"])
        self.assertEqual(len(self.clients["gemini"].invocations), 2)
        self.assertEqual(len(self.clients["codex"].invocations), 1)

    def test_advisor_write_never_enters_candidate(self):
        for rid in ("kimi", "gemini"):
            self.clients[rid].role = "peer"
        self.clients["gemini"].scenario = "peer-writes"
        item = self.wait(self.send("让 Kimi 搜集材料，Gemini 查找反例，Codex 汇总")["work_id"])
        self.assertEqual(item["status"], "Blocked")
        self.assertFalse(self.clients["codex"].invocations)
        self.assertFalse((Path(item["work_path"]) / "bad.txt").exists())

    def test_explicit_text_review_has_content_not_an_empty_copy(self):
        self.clients["kimi"].role = "peer"
        self.clients["kimi"].scenario = "review"
        self.clients["codex"].scenario = "never"
        item = self.wait(self.send("请 Kimi 复核，Codex 写一篇短文")["work_id"])
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(item["evidence"]["review"]["verdict"], "pass")
        self.assertIn("声称已完成", self.clients["kimi"].invocations[0][1])
        self.store.put("mission", {**item, "result": "验收前被替换"})
        with self.assertRaisesRegex(ValueError, "验收结果已变更"):
            self.store.action("accept_mission", {"id": item["id"], "version": item["version"], "manual_review": True,
                                                "digest": item["evidence"]["digest"]})

    def test_approved_pool_is_scoped_and_dispatches_only_selected_channels(self):
        opts = {"confirmed": True, "members": ["codex", "kimi", "glm", "cursor"]}
        saved = self.store.action("set_partner_team", opts)["team"]
        self.clients["glm"].role, self.clients["glm"].scenario = "peer", "review"
        self.clients["kimi"].role = "peer"
        def plan(executable, cancel, instructions, prompt, receive, schema):
            self.assertNotIn("gemini", prompt)
            self.assertIn("kimi", schema["properties"]["writer"]["enum"])
            receive("message", {"id": "plan", "text": json.dumps({
                "writer": "codex", "reason": "交叉核对", "advisors": [{"channel": "kimi", "assignment": "核对日期"}],
                "reviewer": "glm"})})
        with patch("server.teams.ask_codex", side_effect=plan):
            item = self.wait(self.send("帮我研究一下最近的展览")["work_id"])
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual((item["mode"], item["calls"]), ("smart", 4))
        self.assertEqual({r["runtime"] for r in item["routes"].values()}, {"codex", "kimi", "glm"})
        self.assertFalse(self.clients["cursor"].invocations)
        self.assertIn("核对日期", self.clients["kimi"].invocations[0][1])
        project = self.store.action("create_project", {"name": "其他项目", "empty_start": True})
        other = self.send("帮我研究一下同样的话题", project_id=project["id"], project_version=project["updated_at"])
        self.assertEqual(self.wait(other["work_id"])["mode"], "auto")
        self.store.action("set_partner_team", {"confirmed": True, "members": [], "version": saved["version"]})
        after = self.send("补充：多写一段", work_id=item["id"], work_version=item["version"])
        self.assertEqual(self.wait(after["work_id"])["status"], "Blocked")
        self.assertEqual(len(self.clients["kimi"].invocations), 1)

    def test_planner_cannot_authorize_a_channel_or_weaken_checks(self):
        for fields in [{"members": ["codex", "multica"]}, {"members": ["codex", "kimi"], "confirmed": False},
                       {"members": ["codex", "codex"]}, {"members": ["kimi"]}]:
            with self.assertRaises(ValueError):
                self.store.action("set_partner_team", {"confirmed": True, **fields})
        self.store.action("set_partner_team", {"confirmed": True, "members": ["codex", "kimi"]})
        for change in [{"writer": "cursor"}, {"reviewer": "codex"}, {"checks": []},
                       {"advisors": [{"channel": "kimi", "assignment": "读取", "access": "write"}]}]:
            def invalid(executable, cancel, instructions, prompt, receive, schema):
                body = {"writer": "codex", "advisors": [], "reason": "顺序", "reviewer": "", **change}
                receive("message", {"id": "x", "text": json.dumps(body)})
            with self.subTest(change=change), patch("server.teams.ask_codex", side_effect=invalid):
                item = self.wait(self.send("帮我整理一份研究提纲")["work_id"])
                self.assertEqual(item["status"], "Blocked")
                self.assertFalse(self.store.all("agent_run"))
        with patch.object(self.clients["kimi"], "command_path", return_value="/bin/echo"):
            self.assertTrue(self.send("帮我调研新项目")["rejected"])

    def test_expired_grant_is_localized_and_no_other_subscription_is_used(self):
        from server.runtime import Outcome
        message = "The provided authorization grant is invalid\nSee local logs"
        with patch.object(self.clients["kimi"], "run", return_value=Outcome(False, error=message)):
            item = self.wait(self.send("请 Kimi 写一篇短文，由 Codex 复核")["work_id"])
        self.assertEqual(item["status"], "Blocked")
        self.assertIn("登录失效", item["note"])
        self.assertFalse(self.clients["codex"].invocations)
        self.assertIn("登录失效", self.send("你能派 Kimi 干活吗？")["answer"])
        self.assertNotIn(message, self.store.all("agent_run")[0]["error"])
        self.assertTrue(next(a for a in self.store.state()["runtime"]["agents"] if a["id"] == "kimi")["login_needed"])

    def test_model_names_keep_the_team_scope_for_writing_and_review(self):
        self.clients["codex"].model_flag = self.clients["cursor"].model_flag = "-m"
        login = self.enterContext(patch.object(self.clients["codex"], "chatgpt_environment", create=True, return_value={}))
        team = self.store.action("set_partner_team", {"confirmed": True, "members": ["codex"],
                                                      "adaptive": True, "codex_chatgpt": True})["team"]
        rejected = self.send("让 Cursor(writer-1) 写一段介绍")
        self.assertTrue(rejected.get("rejected"), rejected["answer"])
        self.assertFalse(self.store.all("mission"))
        self.assertFalse(self.clients["cursor"].invocations)
        for text, count in [("只让 Codex(writer-1) 写一段介绍", 1),
                            ("请 Codex（writer-1）写三行内容，由 Codex（review-2）独立复核。", 2)]:
            item = self.wait(self.send(text)["work_id"])
            self.assertEqual(item["status"], "NeedsReview", item["note"])
            self.assertEqual(item["team_version"], team["version"])
            self.assertEqual(len(item["routes"]), count)
            self.assertTrue(all(r.get("chatgpt") for r in item["routes"].values()))
        self.assertEqual(self.clients["codex"].choices, [("writer-1", ""), ("writer-1", ""), ("review-2", "")])
        self.assertEqual(login.call_count, 3)
        self.store.action("set_partner_team", {"confirmed": True, "members": [], "version": team["version"]})
        with self.assertRaisesRegex(ValueError, "范围已变更"):
            self.store._check_team(item)

    def test_two_explicit_models_one_channel(self):
        agent = self.clients["codex"]
        agent.model_flag = "-m"
        agent.efforts = ("low", "high")
        key = self.send("请 Codex（writer-1，low）写三行内容，由 Codex（review-2，high）独立复核。")["work_id"]
        item = self.wait(key)
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(agent.choices, [("writer-1", "low"), ("review-2", "high")])
        self.assertNotEqual(item["sessions"]["peer"], item["sessions"]["writer"])
        self.assertTrue(self.send("请 Codex（writer-1，invalid）写一行内容")["rejected"])

    def test_literal_checks_and_local_review(self):
        turn = self.send("请 Kimi 生成一份内容，保存为 page.txt，必须包含「rendered」。")
        item = self.wait(turn["work_id"])
        self.assertEqual(item["status"], "Ready", item["note"])
        self.assertEqual(item["checks"], [{"op": "contains", "path": "page.txt", "value": "rendered"}])
        self.assertEqual(self.send("为什么这样分工？")["work_id"], item["id"])
        self.assertTrue(self.send("最近有什么可以精简？")["audit"])
        self.assertEqual(len(self.store.all("agent_run")), 1)
        self.assertFalse(self.chat_prompts)
