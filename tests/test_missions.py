"""Real local subprocesses, deterministic stand-ins for paid model responses."""

import json
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from server.mission_files import fingerprint, inventory
from server.runtime import RUNTIMES, Runtime
from server.store import Store

STUB = """
import json, sys, time
from pathlib import Path
prompt = sys.stdin.read()
role, scenario, session = sys.argv[1:]
if scenario == "slow":
    time.sleep(0.8)
if scenario == "retry-stall":
    time.sleep(0.05)
if scenario == "no-reply":
    sys.exit(1)
if scenario == "quota":
    print("quota exceeded", file=sys.stderr)
    sys.exit(1)
result = "声称已完成"
if role == "peer":
    if scenario == "peer-writes":
        Path("bad.txt").write_text("意外变更")
    if scenario == "peer-asks" and "沿用海松绿" not in prompt:
        result = "用哪一种绿色？\\n【需要你回复】"
    elif scenario == "review":
        result = json.dumps({"verdict":"pass","reason":"磁盘上的内容正确"})
    elif scenario == "negative":
        result = json.dumps({"verdict":"fail","reason":"缺少交付材料"})
    else:
        result = "建议保留窗外的海"
elif scenario == "question" and not session:
    result = "要哪种颜色？\\n【需要你回复】"
elif scenario not in ("never", "retry-stall") and (scenario != "repair" or "失败证据" in prompt):
    Path("page.txt").write_text("rendered")
    if scenario == "diff":
        Path("old").write_text("revised")
        Path("keep").unlink()
        Path("added").chmod(0o700)
        Path("report.md").write_text("正文" * 40000)
    if "独立建议" in prompt or "保留窗外的海" in prompt:
        Path("combined.txt").write_text("海")
print(json.dumps({"result":result, "session": session or "native-" + role}))
"""


class LocalRuntime(Runtime):
    resumable = True
    binary = sys.executable

    def __init__(self, role, scenario="normal"):
        self.id = self.label = "test-" + role
        self.role = role
        self.scenario = scenario
        self.invocations = []
        self.choices = []

    def turn_command(self, executable, workspace, output, prompt, session="", model="", keep_session=False, effort=""):
        self.invocations.append((workspace, prompt, session))
        self.choices.append((model, effort))
        return [executable, "-I", "-c", STUB, self.role, self.scenario, session]

    def progress(self, line, state):
        value = json.loads(line)
        state.update(result=value["result"], external_id=value["session"])


class MissionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.source = root / "project"
        self.source.mkdir()
        self.writer, self.peer = LocalRuntime("writer"), LocalRuntime("peer")
        registry = patch.dict(RUNTIMES, {r.id: r for r in (self.writer, self.peer)})
        registry.start()
        self.addCleanup(registry.stop)
        self.path = root / "local" / "db.sqlite3"
        self.store = Store(self.path)
        self.addCleanup(lambda: self.store.close())
        self.project = self.store.action("create_project", {"name": "测试", "workspace_path": str(self.source)})
        self.request = {"request_id": "test-case-001", "goal": "完成页面", "project_id": self.project["id"],
                        "runtime": self.writer.id, "checks": [{"op": "contains", "path": "page.txt", "value": "rendered"}]}

    def wait(self, key, predicate=None, *, store=None):
        store = store or self.store
        for _ in range(500):
            m = store.get("mission", key)
            if (predicate(m) if predicate else key not in store._workers):
                return m
            time.sleep(0.02)
        self.fail(f"mission did not progress: {m.get('status')} {m.get('note')}")

    def create(self, **kwargs):
        return self.store.action("create_mission", {**self.request, **kwargs})

    def change(self, name, m, **kw):
        return self.store.action(name + "_mission", {"id": m["id"], "version": m["version"], **kw})

    def test_named_workflow_restores_roles_without_drafts_and_rechecks_scope(self):
        for client in (self.writer, self.peer):
            client.model_flag, client.efforts = "--model", ("low", "high")
        m = self.wait(self.create(mode="pair", lead="yan", peer_runtime=self.peer.id, model="primary", effort="high",
                                  peer_model="second", peer_effort="low", constraints="一次性要求",
                                  peer_assignment="临时说明", goal="旧的任务标题")["id"])
        save = {"id": m["id"], "version": m["version"], "name": "开发与交叉审核"}
        with self.assertRaisesRegex(ValueError, "亲自验收"):
            self.store.action("save_workflow", save)
        accepted = self.change("accept", m, digest=m["evidence"]["digest"])
        save["version"] = accepted["version"]
        flow = self.store.action("save_workflow", save)["id"]
        saved = self.store._settings()["workflows"][0]
        self.assertEqual(saved["roles"]["peer"]["effort"], "low")
        for field in ("旧的任务标题", "一次性要求", "临时说明", "page.txt", str(self.source), "executable", "digest"):
            self.assertNotIn(field, json.dumps(saved, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "同名"):
            self.store.action("save_workflow", {**save, "name": "开发和交叉审核"})
        project = self.store.get("project", self.project["id"])
        params = {"workflow_id": flow, "project_id": project["id"], "lead": "yan", "goal": "看新版的展览",
                  "request_id": "test-workflow-reuse"}
        for changed in ({"lead": "qing"}, {"project_id": None, "standalone": True}, {"runtime": "codex"},
                        {"takeover": True}, {"reference_ids": ["other"]}, {"bridge_id": "fake"}):
            with self.assertRaises(ValueError):
                self.store.action("create_mission", {**params, **changed})
        with patch("server.teams.command_stamp", return_value="version-changed"):
            with self.assertRaisesRegex(ValueError, "通道"):
                self.store.action("create_mission", params)
        self.assertEqual(len(self.store.all("mission")), 1)
        fresh = self.wait(self.store.action("create_mission", params)["id"])
        self.assertEqual(fresh["goal"], params["goal"])
        self.assertEqual(fresh["workflow_name"], save["name"])
        self.assertEqual(fresh["routes"], m["routes"])
        self.assertEqual((fresh["checks"], fresh["constraints"], fresh["peer_assignment"]), ([], "", ""))
        self.assertNotIn("旧的任务标题", self.writer.invocations[-1][1])
        chat = {"partner": "yan", "project_id": project["id"], "project_version": project["updated_at"],
                "question": "砚，按照上次开发和交叉审核的方式，帮我整理新的访谈提纲。", "request_id": "workflow-in-chat"}
        reply = self.store.action("chat_partner", chat)
        self.assertTrue(reply.get("work_id"), self.store.get("partner_turn", reply["id"])["answer"])
        replay = self.wait(reply["work_id"])
        self.assertEqual(replay["goal"], "帮我整理新的访谈提纲。")
        self.assertEqual(replay["routes"], m["routes"])
        self.assertEqual(self.store.action("chat_partner", chat), reply)
        with self.assertRaises(ValueError):
            self.store.action("remove_workflow", {"id": flow})
        self.store.action("remove_workflow", {"id": flow, "project_id": project["id"]})
        self.assertEqual(self.store.action("create_mission", params)["id"], fresh["id"])
        with self.assertRaisesRegex(ValueError, "没有这条流程"):
            self.store.action("create_mission", {**params, "request_id": "run-deleted-workflow"})

    def test_workflow_names_require_a_unique_match_and_survive_backup(self):
        m = self.wait(self.create(lead="qing")["id"])
        accepted = self.change("accept", m, digest=m["evidence"]["digest"])
        project = self.store.get("project", self.project["id"])
        save = {"id": m["id"], "version": accepted["version"]}
        first, second = [self.store.action("save_workflow", {**save, "name": name})["id"]
                         for name in ("独立完成", "简报")]
        chat = {"partner": "qing", "project_id": project["id"], "project_version": project["updated_at"]}
        for index, message in enumerate(({"question": "按上次的流程，整理活动安排"},
                                         {"question": "按「独立完成」流程，整理活动安排", "workflow_id": second},
                                         {"question": "按「简报」流程，派 Kimi 整理活动安排"})):
            request = {**chat, **message, "request_id": "ambiguous-flow-" + str(index)}
            reply = self.store.action("chat_partner", request)
            self.assertTrue(reply.get("keep_draft"), reply)
            self.assertFalse(reply.get("work_id"))
            self.assertEqual(self.store.action("chat_partner", request), reply)
        self.assertEqual(len(self.store.all("mission")), 1)
        backup = self.store.action("create_backup", {})
        self.store.action("remove_workflow", {"id": first, "project_id": project["id"]})
        self.store.action("restore_backup", {"id": backup["id"]})
        entries = self.store._settings()["workflows"]
        self.assertEqual([r["id"] for r in entries], [second, first])
        restored = self.wait(self.store.action("create_mission", {
            "workflow_id": first, "lead": "qing", "project_id": project["id"], "goal": "制作简报",
            "request_id": "restore-saved-flow"})["id"])
        # The old check on page.txt must not be silently applied to this new task.
        self.assertEqual((restored["status"], restored["checks"]), ("NeedsReview", []))
        self.assertEqual(restored["routes"], m["routes"])

    def test_lie_fails_check_and_repairs_in_same_conversation_accept_once(self):
        self.writer.scenario = "repair"
        created = self.create()
        self.assertEqual(self.create()["id"], created["id"])
        m = self.wait(created["id"])
        self.assertEqual((m["status"], m["repairs"], m["calls"]), ("Ready", 1, 2), m["note"])
        self.assertFalse(m["failed_checks"][0]["checks"][0]["passed"])
        self.assertEqual(self.writer.invocations[1][2], "native-writer")
        self.assertEqual(list(self.source.iterdir()), [])
        self.assertEqual(len(self.store.all("agent_run")), 2)
        self.assertEqual(len(self.store.all("task")), 1)
        self.assertNotIn("mission_bases", self.store.state())
        with self.assertRaises(ValueError):
            self.create(goal="换一个任务")
        accepted = self.change("accept", m, digest=m["evidence"]["digest"])
        self.assertEqual(accepted["status"], "Accepted")
        self.assertEqual(self.store.all("task")[0]["status"], "Done")
        with self.assertRaises(ValueError):
            self.change("accept", m, digest=m["evidence"]["digest"])

    def test_blank_project_is_explicit_and_never_reads_cwd_or_previous_delivery(self):
        with patch("server.missions.snapshot", side_effect=AssertionError("empty start must not copy files")):
            request = {"project_id": None, "new_blank": True, "remember_routes": True}
            m = self.wait(self.create(**request)["id"])
            self.assertEqual(self.create(**request)["id"], m["id"])
            self.assertEqual((m["status"], m["base_sha"], m["source"]), ("Ready", "empty", None), m["note"])
            project = self.store.get("project", m["project_id"])
            self.assertTrue(project["empty_start"])
            self.assertEqual(project["workspace_path"], "")
            self.assertEqual(len(self.store.all("project")), 2)
            old = Path(m["work_path"])
            (old / "first-only.md").write_text("old")
            next_job = self.store.action("create_mission", {
                "project_id": project["id"], "request_id": "fresh-blank", "goal": "新的问题",
                "profile_version": project["dispatch_profile"]["version"]})
            latest = self.wait(next_job["id"])
            self.assertEqual(latest["status"], "NeedsReview")
            self.assertNotEqual(m["work_path"], latest["work_path"])
            self.assertEqual(list(inventory(Path(latest["work_path"]))), ["page.txt"])
            self.assertNotIn("first-only", self.writer.invocations[-1][1])
            edited = self.store.action("update_project", {"id": project["id"], "workspace_path": str(self.source)})
            self.assertNotIn("dispatch_profile", edited)
            self.assertNotIn("empty_start", edited)
            self.change("continue", latest, text="只看这次", request_id="moved-blank")
            self.assertEqual(self.wait(latest["id"])["status"], "Blocked")
            self.assertEqual(len(self.writer.invocations), 2)

    def test_blank_selection_and_stale_directory_fail_before_dispatch(self):
        for change in ({"new_blank": True}, {"project_id": None, "new_blank": True, "runtime": "unknown"},
                       {"project_id": None, "new_blank": True, "reference_ids": ["old"]},
                       {"expected_workspace": "/different/path"}, {"project_id": None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.create(**change)
        self.assertEqual(len(self.store.all("project")), 1)
        self.assertFalse(self.store.all("mission"))
        self.assertFalse(self.writer.invocations)

    def test_standalone_pair_has_no_project_files_or_decisions_and_can_resume(self):
        for project in (self.project["id"], None):
            self.store.action("create_decision", {"project_id": project, "title": "范围", "content": "不能带入的约定"})
        (self.source / "private.txt").write_text("不要复制")
        todo = self.store.action("create_todo", {"title": "找资料"})
        request = {"standalone": True, "project_id": None, "mode": "pair", "peer_runtime": self.peer.id,
                   "todo_id": todo["id"]}
        with patch("server.missions.snapshot", side_effect=AssertionError("must not read any project")):
            m = self.wait(self.create(**request)["id"])
            self.assertEqual(self.create(**request)["id"], m["id"])
            self.assertEqual((m["status"], m["project_id"], m["source"], m["base_sha"]),
                             ("Ready", None, None, "empty"), m["note"])
            self.assertFalse(m["decisions"] or m["references"])
            self.assertFalse((Path(m["work_path"]) / "private.txt").exists())
            self.assertEqual(len(m["sessions"]), 2)
            self.assertTrue(all(t["project_id"] is None for t in self.store.all("task")))
            self.assertTrue(all("不能带入的约定" not in prompt for _, prompt, _ in self.writer.invocations + self.peer.invocations))
            self.store.close()
            self.store = Store(self.path)
            self.change("continue", m, request_id="standalone-follow", target="writer", text="保留这次结果")
            updated = self.wait(m["id"])
            self.assertEqual((updated["status"], updated["work_path"]), ("Ready", m["work_path"]), updated["note"])
            self.assertEqual(self.writer.invocations[-1][2], "native-writer")
            self.change("accept", updated, digest=updated["evidence"]["digest"])
            (Path(m["work_path"]) / "first.txt").write_text("另一份交付")
            other = self.wait(self.create(standalone=True, project_id=None, request_id="separate-goal")["id"])
            self.assertNotEqual(other["work_path"], m["work_path"])
            self.assertEqual(list(inventory(Path(other["work_path"]))), ["page.txt"])
        self.assertEqual(len(self.store.state()["projects"]), 1)
        self.assertFalse(self.store.get("todo", todo["id"]).get("done_at"))

    def test_shelf_link_stays_local_and_rejects_ambiguous_or_missing_sources(self):
        record = self.store.action("create_record", {"title": "仅本地", "content": "隐藏的原始笔记"})
        options = {"standalone": True, "project_id": None, "record_id": record["id"]}
        with self.assertRaisesRegex(ValueError, "只能关联一个来源"):
            self.create(**options, intelligence_id="other")
        with self.assertRaisesRegex(ValueError, "对象不存在"):
            self.create(record_id="unknown")
        result = self.wait(self.create(**options)["id"])
        self.assertEqual(result["record_id"], record["id"])
        self.assertEqual(result["status"], "Ready", result["note"])
        self.assertNotIn(record["content"], str(self.writer.invocations))
        self.assertIn(result["id"], [m["id"] for m in self.store.state()["missions"] if m.get("record_id") == record["id"]])
        self.assertNotIn(record["content"], json.dumps(result, ensure_ascii=False))
        self.assertEqual(self.create(**options)["id"], result["id"])

    def test_standalone_rejects_conflicting_project_inputs(self):
        todo = self.store.action("create_todo", {"title": "原项目", "project_id": self.project["id"]})
        for extra in ({"project_id": self.project["id"]}, {"new_blank": True}, {"remember_routes": True},
                      {"profile_version": "old"}, {"expected_workspace": str(self.source)}, {"reference_ids": ["prior"]},
                      {"todo_id": todo["id"]}, {"standalone": "true"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.create(**{"standalone": True, "project_id": None, **extra})
        self.assertFalse(self.store.all("mission") or self.writer.invocations)
        self.assertEqual(len(self.store.all("project")), 1)

    def test_standalone_on_empty_install_and_optional_named_project(self):
        # Mission directories are siblings of the database, keyed by request ID.
        with closing(Store(self.path.parent / "fresh" / "db.sqlite3")) as fresh:
            created = fresh.action("create_mission", {**self.request, "project_id": None, "standalone": True})
            item = self.wait(created["id"], store=fresh)
            self.assertEqual((item["status"], item["project_id"], item["source"]), ("Ready", None, None), item["note"])
            self.assertFalse(fresh.all("project"))
        project = self.store.action("create_project", {"name": "文案", "empty_start": True})
        m = self.wait(self.create(project_id=project["id"], remember_routes=True)["id"])
        self.assertNotEqual(m["work_path"], item["work_path"])
        self.assertEqual((m["status"], m["project_id"], m["source"]), ("Ready", project["id"], None), m["note"])
        self.assertIn("dispatch_profile", self.store.get("project", project["id"]))
        with self.assertRaises(ValueError):
            self.store.action("create_project", {"name": "冲突", "empty_start": True, "workspace_path": str(self.source)})

    def test_duplicate_failure_stops_and_legacy_approval_cannot_bypass(self):
        self.writer.scenario = "never"
        m = self.wait(self.create()["id"])
        self.assertEqual((m["status"], m["calls"]), ("Blocked", 2))
        for name in ("start_agent", "review_agent", "archive_task", "update_task", "send_agent_message"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.store.action(name, {"task_id": m["sessions"]["writer"], "id": m["sessions"]["writer"],
                                         "choice": "approve", "text": "绕过"})
        self.assertEqual(len(self.store.all("agent_run")), 2)
        with self.assertRaises(ValueError):
            self.change("accept", m, digest=m["evidence"]["digest"], manual_review=True)

    def test_parallel_advice_never_sees_private_memory_and_followup_targets_one_session(self):
        self.store.action("remember_partner", {"partner": "qing", "scope": "shared", "text": "双人的私人约定"})
        self.store.action("create_decision", {"project_id": self.project["id"], "title": "项目限定", "content": "仅做预览"})
        m = self.wait(self.create(mode="pair", peer_runtime=self.peer.id)["id"])
        self.assertEqual((m["status"], m["calls"]), ("Ready", 3), m["note"])
        self.assertEqual(set(m["sessions"]), {"writer", "peer"})
        self.assertNotEqual(self.writer.invocations[0][0], self.peer.invocations[0][0])
        self.assertIn("combined.txt", m["evidence"]["changes"])
        for _, prompt, _ in self.writer.invocations + self.peer.invocations:
            self.assertNotIn("双人的私人约定", prompt)
            self.assertIn("仅做预览", prompt)
        follow = {"target": "peer", "text": "只告诉右边", "request_id": "test-case-002"}
        self.change("continue", m, **follow)
        self.change("continue", m, **follow)
        latest = self.wait(m["id"])
        self.assertEqual(latest["revision"], 2)
        self.assertEqual(len(self.writer.invocations), 2)
        self.assertEqual(len(self.peer.invocations), 2)
        self.assertIn("只告诉右边", self.peer.invocations[-1][1])
        self.assertEqual(latest["sessions"], m["sessions"])

    def test_shared_updates_reach_new_reviewers_but_private_pane_messages_do_not(self):
        self.peer.scenario = "review"
        m = self.wait(self.create(mode="review", peer_runtime=self.peer.id)["id"])
        for index, (target, text) in enumerate([("writer", "只给主会话的思路"),
                                                ("goal", "整体保持海松绿"), ("goal", "保留原来的字形")]):
            self.change("continue", m, target=target, text=text, request_id=f"new-check-{index}")
            m = self.wait(m["id"])
        self.assertEqual(m["status"], "Ready", m["note"])
        self.assertEqual(len(self.peer.invocations), 3)
        for _, prompt, _ in [self.peer.invocations[-1], self.writer.invocations[-1]]:
            self.assertIn("整体保持海松绿", prompt)
            self.assertIn("保留原来的字形", prompt)
        self.assertNotIn("只给主会话的思路", self.peer.invocations[-1][1])

    def test_private_peer_reply_keeps_the_delivery(self):
        m = self.wait(self.create(mode="pair", peer_runtime=self.peer.id)["id"])
        self.change("continue", m, target="peer", text="再解释一下", request_id="peer-only-1")
        newer = self.wait(m["id"])
        self.assertEqual(newer["result"], m["result"])
        self.assertEqual(newer["evidence"]["run_id"], m["evidence"]["run_id"])
        self.assertEqual(newer["evidence"]["digest"], m["evidence"]["digest"])
        self.assertEqual(self.store.get("task", m["sessions"]["peer"])["result"], "建议保留窗外的海")

        (Path(newer["work_path"]) / "new.txt").write_text("另一个版本")
        self.change("continue", newer, target="peer", text="再谈谈", request_id="peer-only-3")
        changed = self.wait(m["id"])
        self.assertEqual(changed["status"], "Blocked")
        self.assertIn("已变化", changed["note"])
        self.assertEqual(len(self.peer.invocations), 2)

    def test_reply_from_the_overview_reaches_a_peer_question_and_returns_to_writer(self):
        self.peer.scenario = "peer-asks"
        m = self.wait(self.create(mode="pair", peer_runtime=self.peer.id)["id"])
        self.assertEqual((m["status"], m["waiting_role"]), ("WaitingInput", "peer"))
        self.change("continue", m, target="goal", text="沿用海松绿", request_id="all-roles")
        newer = self.wait(m["id"])
        self.assertEqual(newer["status"], "Ready", newer["note"])
        self.assertIn("沿用海松绿", self.peer.invocations[-1][1])
        self.assertIn("沿用海松绿", self.writer.invocations[-1][1])
        self.assertIn("保留窗外的海", self.writer.invocations[-1][1])
        self.assertEqual(newer["result"], "声称已完成")

    def test_peer_cannot_clear_a_writer_failure(self):
        m = self.wait(self.create(mode="pair", peer_runtime=self.peer.id)["id"])
        self.writer.scenario = "no-reply"
        self.change("continue", m, target="goal", text="换个颜色", request_id="new-color-2")
        failed = self.wait(m["id"])
        self.assertEqual(failed["status"], "Blocked")
        calls = len(self.peer.invocations)
        with self.assertRaisesRegex(ValueError, "任务详情"):
            self.change("continue", failed, target="peer", text="有建议吗", request_id="peer-only-2")
        self.assertEqual(len(self.peer.invocations), calls)
        self.assertEqual(self.store.get("mission", m["id"])["status"], "Blocked")

    def test_project_references_are_explicit_frozen_bounded_and_never_include_other_sessions(self):
        known = self.store.put("task", {"title": "旧会话", "project_id": self.project["id"], "status": "Review",
                                        "result": "可用结果" + "文" * 4000 + "结尾", "description": "不分享的消息"})
        unpicked = self.store.put("task", {**known, "id": "other", "result": "没有选中的结果"})
        foreign = self.store.put("task", {**known, "id": "foreign", "project_id": "different"})
        archived = self.store.put("task", {**known, "id": "hidden", "archived_at": "2026-01-02"})
        for refs in ([foreign["id"]], [archived["id"]], [known["id"]] * 4, False, [unpicked["id"], None]):
            with self.assertRaises(ValueError):
                self.create(reference_ids=refs)
        with self.assertRaises(ValueError):
            self.create(peer_assignment="未选择并行协作")
        m = self.create(reference_ids=[known["id"], known["id"]], mode="pair", peer_runtime=self.peer.id,
                        peer_assignment="再给一句开场白")
        self.store.put("task", {**known, "result": "稍后改动的结果"})
        final = self.wait(m["id"])
        self.assertEqual(final["status"], "Ready", final["note"])
        self.assertEqual(len(final["references"]), 1)
        self.assertEqual(len(final["references"][0]["result"]), 4000)
        self.assertIn("再给一句开场白", self.peer.invocations[0][1])
        self.assertNotIn("再给一句开场白", self.writer.invocations[0][1])
        for _, prompt, _ in self.writer.invocations + self.peer.invocations:
            self.assertIn("可用结果", prompt)
            for private in ("不分享的消息", "稍后改动的结果", "没有选中的结果", "结尾"):
                self.assertNotIn(private, prompt)

    def test_direct_dispatch_reuses_only_selected_channels_no_prior_private_data_or_checks(self):
        first = self.wait(self.create(mode="pair", peer_runtime=self.peer.id, remember_routes=True,
                                      constraints="本轮限定", peer_assignment="单次协作分工")["id"])
        self.assertEqual(first["status"], "Ready")
        project = self.store.get("project", self.project["id"])
        profile = project["dispatch_profile"]
        self.assertEqual(set(profile), {"version", "source", "selection", "signature"})
        quick = {"profile_version": profile["version"], "goal": "新的目标", "project_id": project["id"],
                 "lead": "yan", "request_id": "visit-quick"}
        with self.assertRaises(ValueError):
            self.store.action("create_mission", {**quick, "model": "new"})
        with patch("server.missions.command_stamp", return_value="changed"), self.assertRaisesRegex(ValueError, "更换"):
            self.store.action("create_mission", quick)
        item = self.store.action("create_mission", quick)
        self.assertEqual(self.store.action("create_mission", quick)["id"], item["id"])
        m = self.wait(item["id"])
        self.assertEqual((m["lead"], m["mode"], m["status"]), ("yan", "pair", "NeedsReview"))
        self.assertEqual((m["constraints"], m["checks"], m["peer_assignment"], m["references"]), ("", [], "", []))
        self.assertNotIn("本轮限定", self.writer.invocations[-1][1])
        self.assertNotIn("单次协作分工", self.peer.invocations[-1][1])
        with self.assertRaises(ValueError):
            self.store.action("clear_dispatch_profile", {"id": project["id"], "version": "stale"})
        self.store.action("clear_dispatch_profile", {"id": project["id"], "version": profile["version"]})
        with self.assertRaises(ValueError):
            self.store.action("create_mission", {**quick, "request_id": "visit-again"})

    def test_new_workspace_does_not_inherit_route_preferences(self):
        self.wait(self.create(remember_routes=True)["id"])
        updated = self.store.action("update_project", {"id": self.project["id"], "workspace_path": ""})
        self.assertNotIn("dispatch_profile", updated)

    def test_handoff_during_run_retains_session_and_next_dispatch_takes_new_owner(self):
        self.writer.scenario = "slow"
        first = self.create(mode="review", peer_runtime=self.peer.id)
        running = self.wait(first["id"], lambda item: item["status"] == "Running")
        self.store.action("set_partner", {"partner": "yan"})
        self.assertEqual(self.store.get("mission", first["id"])["lead"], "qing")
        transferred = self.change("handoff", running, lead="yan")
        self.assertEqual(transferred["sessions"], running["sessions"])
        with self.assertRaises(ValueError):
            self.change("control", running, action="cancel")
        m = self.wait(first["id"])
        self.assertEqual(m["lead"], "yan")
        self.assertEqual(len(self.writer.invocations), 1)
        self.assertEqual(len(m["handoffs"]), 1)
        runs = sorted(self.store.all("agent_run"), key=lambda r: r["order"])
        self.assertEqual([r["lead"] for r in runs], ["qing", "qing"])
        self.assertEqual(m["status"], "NeedsReview")

    def test_review_independent_unknown_failed_and_positive(self):
        for index, (scenario, expected) in enumerate((("review", "Ready"), ("negative", "Blocked"),
                                                     ("normal", "NeedsReview"), ("peer-writes", "Blocked"))):
            self.peer.scenario = scenario
            m = self.wait(self.create(request_id=f"review-{index}", mode="review", peer_runtime=self.peer.id)["id"])
            self.assertEqual(m["status"], expected, (m["note"], scenario))
            self.assertNotIn("声称已完成", self.peer.invocations[-1][1])
            self.assertFalse(self.peer.invocations[-1][2])
            if scenario == "normal":
                with self.assertRaises(ValueError):
                    self.change("accept", m, digest=m["evidence"]["digest"])
            if scenario == "negative":
                self.assertEqual(m["evidence"]["review"]["verdict"], "fail")

    def test_pause_blocks_new_dispatch_cancel_archives_late_result(self):
        self.writer.scenario = "slow"
        first = self.create(mode="review", peer_runtime=self.peer.id)
        running = self.wait(first["id"], lambda item: item["status"] == "Running")
        paused = self.change("control", running, action="pause")
        time.sleep(1.1)
        self.assertFalse(self.peer.invocations)
        self.assertEqual(self.store.get("mission", first["id"])["status"], "Paused")
        self.change("control", paused, action="resume")
        self.wait(first["id"])
        self.assertEqual(len(self.peer.invocations), 1)
        second = self.create(request_id="cancel-test")
        running = self.wait(second["id"], lambda item: item["status"] == "Running")
        self.change("control", running, action="cancel")
        self.assertEqual(self.wait(second["id"])["status"], "Canceled")
        self.assertEqual(self.store.all("agent_run")[0]["status"], "Canceled")

    def test_same_length_edit_and_new_hidden_file_invalidate_evidence(self):
        for index, name in enumerate(("page.txt", ".extra")):
            m = self.wait(self.create(request_id=f"edit-case-{index}")["id"])
            path = Path(m["work_path"]) / name
            path.write_text("abcdefgh")
            with self.assertRaisesRegex(ValueError, "不一致"):
                self.change("accept", m, digest=m["evidence"]["digest"])
            self.assertEqual(self.store.get("mission", m["id"])["status"], "Blocked")

    def test_without_criteria_needs_manual_review_never_marks_todo_done(self):
        todo = self.store.action("create_todo", {"title": "检查成果", "project_id": self.project["id"]})
        m = self.wait(self.create(checks=[], todo_id=todo["id"])["id"])
        self.assertEqual((m["status"], m["evidence"]["verdict"]), ("NeedsReview", "unknown"))
        with self.assertRaises(ValueError):
            self.change("accept", m, digest=m["evidence"]["digest"])
        self.change("accept", m, digest=m["evidence"]["digest"], manual_review=True)
        self.assertFalse(self.store.get("todo", todo["id"]).get("done_at"))

    def test_preflight_rejects_bad_paths_and_unclean_repo(self):
        for name in ("../outside", "/x", ".env", ".git/config", "sub/../../x", "not\\valid", ".env.local"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.create(checks=[{"op": "exists", "path": name}])
        subprocess.run(["git", "init", "-q", str(self.source)], check=True)
        (self.source / "source.txt").write_text("dirty")
        self.assertEqual(self.wait(self.create()["id"])["status"], "Blocked")
        self.assertEqual(self.writer.invocations, [])
        subprocess.run(["git", "-C", str(self.source), "add", "source.txt"], check=True)
        subprocess.run(["git", "-C", str(self.source), "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "测试快照"], check=True)
        m = self.wait(self.create(request_id="clean-case-1")["id"])
        self.assertEqual(m["status"], "Ready", m["note"])
        self.assertTrue((Path(m["work_path"]) / "source.txt").is_file())
        self.assertFalse((Path(m["work_path"]) / ".git").exists())
        self.assertNotIn("page.txt", [f.name for f in self.source.iterdir()])

    def _edited_repo(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.source), *args], stdout=subprocess.PIPE, check=True).stdout
        git("init", "-q")
        for name in ("old", "keep", "deleted"):
            (self.source / name).write_text("base")
        (self.source / ".gitignore").write_text("ignored\n")
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-qm", "初始状态")
        (self.source / "old").write_text("staged")
        (self.source / "added").write_text("added")
        git("add", "old", "added")
        (self.source / "old").write_text("latest")
        (self.source / "deleted").unlink()
        for name in ("extra", "unrelated", "ignored", ".env.test"):
            (self.source / name).write_text("fixture")
        return git

    def test_review_diff_checks_frozen_bytes_and_preserves_private_source(self):
        git = self._edited_repo()
        before = git("status", "--porcelain=v1")
        self.writer.scenario = "diff"
        m = self.wait(self.create(takeover=True)["id"])
        self.assertEqual(m["status"], "Ready", m.get("note"))
        evidence = m["evidence"]
        kinds = dict(zip(evidence["changes"], evidence["change_kinds"]))
        self.assertEqual(kinds, {"old": "modified", "page.txt": "added", "report.md": "added",
                                "keep": "removed", "added": "modified"})

        def view(name, digest=evidence["digest"]):
            mime, payload = self.store.mission_preview(m["id"], name, review=digest)
            self.assertIn("application/json", mime)
            return json.loads(payload)

        self.assertEqual(view("page.txt"), {"kind": "added", "text": "rendered", "truncated": False})
        self.assertTrue(view("report.md")["truncated"])
        self.assertEqual(len(view("report.md")["text"]), 75000)
        self.assertEqual(view("keep"), {"kind": "removed", "text": "base", "truncated": False})
        self.assertEqual(view("added")["mode"], "增加了执行权限")
        old = view("old")
        self.assertEqual(old["kind"], "modified")
        self.assertEqual(old["text"], "revised")
        self.assertIn("-latest", "\n".join(old["diff"]))
        self.assertIn("+revised", "\n".join(old["diff"]))
        self.assertNotIn("staged", str(old))
        self.assertEqual(before, git("status", "--porcelain=v1"))
        for path in ("extra", ".env.test", "../old", ".gitignore"):
            with self.assertRaises(ValueError):
                view(path)
        with self.assertRaises(ValueError):
            view("old", "expired")
        with self.assertRaises(ValueError):
            self.store.mission_preview(m["id"], "keep")

        (self.source / "old").write_text("later-private-edit")
        self.assertNotIn("diff", view("old"))
        self.assertNotIn("later-private-edit", str(view("old")))
        self.assertEqual(view("old")["text"], "revised")
        (self.source / "keep").unlink()
        (self.source / "keep").symlink_to(self.source / "old")
        self.assertNotIn("later-private-edit", str(view("keep")))
        self.assertIn("note", view("keep"))
        (Path(m["work_path"]) / "page.txt").write_text("unverified change")
        with self.assertRaisesRegex(ValueError, "副本已变化"):
            view("old")

    def test_takeover_uses_saved_content_preserves_index_and_filters_extras(self):
        from server.conductor import work_order
        git = self._edited_repo()
        initial = git("status", "--porcelain=v1")
        order = work_order(self.store, {"partner": "yan", "project_id": self.project["id"],
                           "project_version": self.project["updated_at"]}, "砚，接管这个项目的修改", "abc", [])
        self.assertTrue(order["takeover"])
        with self.assertRaisesRegex(ValueError, "选择要接管"):
            work_order(self.store, {"partner": "yan"}, "接管当前工作", "xyz", [])
        for options in (dict(takeover="true"), dict(untracked=["extra"]), dict(takeover=True, untracked=[".env.test"]),
                        dict(takeover=True, remember_routes=True), dict(takeover=True, untracked=["../other"])):
            with self.assertRaises(ValueError):
                self.create(**options)
        m = self.wait(self.create(takeover=True, untracked=["extra"])["id"])
        self.assertEqual(m["status"], "Ready", m["note"])
        folder = Path(m["work_path"])
        self.assertEqual((folder / "old").read_text(), "latest")
        self.assertEqual((folder / "added").read_text(), "added")
        self.assertEqual((folder / "extra").read_text(), "fixture")
        for name in ("deleted", "unrelated", "ignored", ".env.test", ".git"):
            self.assertFalse((folder / name).exists())
        self.assertEqual(git("status", "--porcelain=v1"), initial)
        self.assertEqual(git("show", ":old"), b"staged")

    def test_takeover_denies_ignored_links_and_content_race_before_dispatch(self):
        from server import mission_files
        self._edited_repo()
        (self.source / "link").symlink_to("old")
        for name in ("link", "ignored", "missing"):
            m = self.wait(self.create(takeover=True, untracked=[name], request_id="extra-00-" + name)["id"])
            self.assertEqual(m["status"], "Blocked")
        original = mission_files._digest_files

        def changing(root, names, copy_to=None):
            result = original(root, names, copy_to)
            if copy_to:
                (root / "old").write_text("changed during copy")
            return result

        with patch.object(mission_files, "_digest_files", side_effect=changing):
            m = self.wait(self.create(takeover=True)["id"])
        self.assertEqual(m["status"], "Blocked")
        self.assertIn("发生变化", m["note"])
        self.assertFalse(self.writer.invocations)

    def test_symlink_source_and_candidate_refused(self):
        target = self.path.parent / "unrelated"
        target.write_text("secret")
        m = self.wait(self.create()["id"])
        root = Path(m["work_path"])
        (root / "path.txt").symlink_to(target)
        with self.assertRaises(ValueError):
            inventory(root)
        with self.assertRaises(ValueError):
            self.change("accept", m, digest=m["evidence"]["digest"])

    def test_explicit_models_survive_quick_dispatch_and_per_session_changes_do_not_edit_the_profile(self):
        for runtime in (self.writer, self.peer):
            runtime.model_flag, runtime.efforts = "--model", ("low", "high")
        with patch.object(Store, "codex_command", return_value="/test"), patch("server.missions.ask_codex") as ask:
            def choose(exe, cancel, rules, prompt, receive, schema, **settings):
                self.assertEqual(settings, {"model": "planner"})
                receive("message", {"id": "1", "text": json.dumps(
                    {"strategy": "pair", "reason": "test", "peer_assignment": "test"})})
            ask.side_effect = choose
            first = self.wait(self.create(mode="auto", peer_runtime=self.peer.id, remember_routes=True,
                                          planner_model="planner", model="primary", effort="high",
                                          peer_model="secondary", peer_effort="low")["id"])
            self.assertEqual(first["status"], "Ready", first["note"])
            profile = self.store.get("project", self.project["id"])["dispatch_profile"]
            quick = {"project_id": self.project["id"], "goal": "again", "request_id": "quick-options",
                     "profile_version": profile["version"]}
            with self.assertRaises(ValueError):
                self.store.action("create_mission", {**quick, "effort": "low"})
            again = self.wait(self.store.action("create_mission", quick)["id"])
            self.assertEqual(again["routes"], first["routes"])
            self.assertEqual(self.writer.choices, [("primary", "high")] * 4)
            self.assertEqual(self.peer.choices, [("secondary", "low")] * 2)
            self.assertEqual(ask.call_count, 2)
        with self.assertRaises(ValueError):
            self.change("continue", first, target="writer", text="more", request_id="wrong-1", effort="max")
        self.change("continue", first, target="writer", text="more", request_id="switch-1", effort="low")
        changed = self.wait(first["id"])
        self.assertEqual(changed["routes"]["writer"]["effort"], "low")
        self.assertEqual(self.writer.choices[-1], ("primary", "low"))
        self.assertEqual(self.writer.invocations[-1][2], "native-writer")
        self.assertEqual(self.store.get("project", self.project["id"])["dispatch_profile"], profile)
        self.change("continue", changed, target="writer", text="more", request_id="switch-2", model="new")
        self.wait(first["id"])
        self.assertEqual(self.writer.choices[-1], ("new", ""))
        self.assertEqual(self.writer.invocations[-1][2], "")

    def test_auto_planner_cannot_change_contract_or_credentials(self):
        with patch.object(Store, "codex_command", return_value="/test"), patch("server.missions.ask_codex") as ask:
            def respond(exe, cancel, rules, prompt, receive, schema):
                receive("message", {"id": "1", "text": json.dumps(
                    {"strategy": "single", "reason": "单人足够", "peer_assignment": "", "checks": []})})
            ask.side_effect = respond
            m = self.wait(self.create(mode="auto", peer_runtime=self.peer.id)["id"])
            self.assertEqual(m["status"], "Blocked")
            self.assertEqual(len(m["checks"]), 1)
            self.assertFalse(self.writer.invocations)
            ask.side_effect = lambda a, b, c, d, notify, f: notify("message", {"id": "1", "text": json.dumps(
                {"strategy": "single", "reason": "无需复核", "peer_assignment": ""})})
            m = self.wait(self.create(mode="auto", peer_runtime=self.peer.id, request_id="auto-case-2")["id"])
            self.assertEqual((m["status"], m["strategy"], m["calls"]), ("Ready", "single", 2))
            self.assertFalse(self.peer.invocations)

    def test_question_quota_and_stale_control_do_not_start_another_account(self):
        self.writer.scenario = "question"
        m = self.wait(self.create()["id"])
        self.assertEqual(m["status"], "WaitingInput")
        self.assertIn("颜色", m["result"])
        self.change("continue", m, text="蓝色", request_id="new-blue-color")
        newer = self.wait(m["id"])
        self.assertEqual(newer["status"], "Ready")
        with self.assertRaises(ValueError):
            self.change("control", m, action="cancel")
        self.writer.scenario = "quota"
        limited = self.wait(self.create(request_id="quota-test", mode="review", peer_runtime=self.peer.id)["id"])
        self.assertEqual(limited["status"], "WaitingQuota")
        self.assertFalse(self.peer.invocations)
        self.assertEqual(limited["calls"], 1)
        self.assertFalse(self.store.tool_list_tasks({})["tasks"])

    def test_project_move_invalidates_later_dispatch(self):
        first = self.wait(self.create()["id"])
        other = self.source.parent / "new"
        other.mkdir()
        self.store.action("update_project", {"id": self.project["id"], "workspace_path": str(other)})
        self.change("continue", first, text="再看一下", request_id="move-project")
        newer = self.wait(first["id"])
        self.assertEqual(newer["status"], "Blocked")
        self.assertEqual(len(self.writer.invocations), 1)

    def test_restart_and_duplicate_delivery_never_replay_write(self):
        m = self.wait(self.create()["id"])
        self.store.put("mission", {**m, "status": "Running"})
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.create()["status"], "Blocked")
        self.assertEqual(len(self.writer.invocations), 1)
        self.assertEqual(len(self.store.all("agent_run")), 1)
        self.assertEqual(fingerprint(inventory(Path(m["work_path"]))), m["evidence"]["digest"])
