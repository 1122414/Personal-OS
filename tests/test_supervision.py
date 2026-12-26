"""Exercise real mission threads, copies and receipts with deterministic model boundaries."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from server import conductor, supervision
from server.runtime import Outcome, RUNTIMES
from server.store import Store


def move(action, channel="", reason="收到真实回执"):
    return supervision.decision(action, channel, "执行下一项", reason)


class SupervisionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.store = Store(self.root / "desk.db")
        self.addCleanup(self.store.close)
        self.actions = []
        self.steps = []
        self.outputs = []
        self.events = []
        for rid in ("codex", "cursor", "gemini", "kimi"):
            self.enterContext(patch.object(RUNTIMES[rid], "command_path", return_value=sys.executable))
            self.enterContext(patch.object(RUNTIMES[rid], "run", side_effect=self.worker(rid)))
        self.enterContext(patch("server.supervision.ask_codex", side_effect=self.plan))
        self.store.action("save_settings", {"model_default": {"runtime": "cursor", "model": "claude-opus-5.6"}})
        self.team = self.store.action("set_partner_team", {"confirmed": True, "adaptive": True,
                                  "members": ["codex", "cursor", "gemini"]})["team"]

    def worker(self, rid):
        def run(exe, prompt, workspace, start, log, settings, *external, **kw):
            start(Mock())
            self.actions.append((rid, prompt, kw["session"], workspace))
            event = self.outputs.pop(0)
            if callable(event):
                return event(workspace)
            if isinstance(event, tuple):
                text, content = event
                (workspace / "page.txt").write_text(content)
            else:
                text = event
            return Outcome(True, result=text, external_id="native-" + rid)
        return run

    def plan(self, exe, cancel, rules, prompt, receive, schema, **kwargs):
        self.events.append(json.loads(prompt))
        step = self.steps.pop(0)
        if callable(step):
            step = step()
        receive("message", {"id": "step", "text": json.dumps(step)})

    def wait(self, key, cond=None):
        for _ in range(400):
            item = self.store.get("mission", key)
            if cond(item) if cond else key not in self.store._workers:
                return item
            time.sleep(.02)
        self.fail(item["note"])

    def send(self, text):
        result = self.store.action("chat_partner", dict(partner="qing", question=text, request_id="task-0001"))
        self.assertTrue(result.get("work_id"), self.store.get("partner_turn", result["id"]))
        return self.wait(result["work_id"])

    def create(self, **kwargs):
        options = dict(mode="supervised", team_version=self.team["version"], goal="写一份小结",
                       request_id="goal-0001", standalone=True)
        return self.store.action("create_mission", {**options, **kwargs})["id"]

    def test_named_review_loop_validates_team_and_keeps_fixed_repairer(self):
        self.outputs = ['{"verdict":"fail","reason":"缺少日期"}', ("补上日期", "OK"),
                        '{"verdict":"pass","reason":"已修复"}'] * 2
        m = self.wait(self.create(authority="C", first="gemini", initial="review", fix_by="cursor",
                                  checks=[{"op": "exists", "path": "page.txt"}]))
        self.assertEqual(m["status"], "Ready", m["note"])
        m = self.store.action("accept_mission", {"id": m["id"], "version": m["version"], "digest": m["evidence"]["digest"]})
        flow = self.store.action("save_workflow", {"id": m["id"], "version": m["version"], "name": "开发复核"})
        params = {"workflow_id": flow["id"], "standalone": True, "goal": "改善活动文案", "lead": "qing",
                  "request_id": "workflow-review-chain"}
        again = self.wait(self.store.action("create_mission", params)["id"])
        self.assertEqual([r[0] for r in self.actions], ["gemini", "cursor", "gemini"] * 2)
        self.assertEqual(again["pool"]["cursor"]["model"], "claude-opus-5.6")
        self.assertEqual(again["status"], "NeedsReview", again["note"])
        self.assertEqual(again["repairs"], 1)
        self.assertEqual(again["checks"], [])
        self.assertEqual(self.events, [])
        team = self.store.action("set_partner_team", {"members": ["cursor", "gemini"], "confirmed": True,
                                 "adaptive": True, "version": self.team["version"]})["team"]
        with self.assertRaisesRegex(ValueError, "流程"):
            self.store.action("create_mission", {**params, "request_id": "workflow-changed-team"})
        self.store.action("set_partner_team", {"members": [], "confirmed": True, "version": team["version"]})
        with self.assertRaisesRegex(ValueError, "已关闭"):
            self.store.action("create_mission", {**params, "request_id": "workflow-missing-team"})
        self.assertEqual(len(self.store.all("mission")), 2)

    def test_reactive_chain_reviews_repairs_and_resumes_actual_author(self):
        self.outputs = ["复现：窗框偏移", ("第一版", "offset"), '{"verdict":"fail","reason":"窗框仍偏移"}',
                        ("已调整", "center"), '{"verdict":"pass","reason":"与基线一致"}']
        self.steps = [move("write", "cursor"), move("review", "gemini"), move("write", "cursor")]
        item = self.wait(self.create(authority="C", first="codex", initial="inspect",
                                     checks=[{"op": "exists", "path": "page.txt"}]))
        self.assertEqual(item["status"], "Ready", item["note"])
        self.assertEqual([r[0] for r in self.actions], ["codex", "cursor", "gemini", "cursor", "gemini"])
        self.assertEqual(self.actions[3][2], "native-cursor")
        self.assertIn("窗框仍偏移", self.actions[3][1])
        self.assertEqual(self.events[0]["receipt"], "复现：窗框偏移")
        self.assertEqual(item["calls"], 8)
        self.assertEqual(item["repairs"], 1)
        self.assertEqual(item["evidence"]["review"]["verdict"], "pass")
        self.assertNotEqual(self.actions[2][3], self.actions[4][3])
        self.assertEqual(len([j for j in item["journal"] if j.get("run_id")]), 5)
        self.assertNotIn("第一版", self.actions[2][1])
        (self.actions[3][3] / "page.txt").write_text("new")
        with self.assertRaises(ValueError):
            self.store.action("accept_mission", {"id": item["id"], "version": item["version"],
                                                 "digest": item["evidence"]["digest"]})

    def test_condition_is_not_a_prearranged_review(self):
        self.outputs = ["没有问题，可以交付"]
        self.steps = [move("deliver")]
        item = self.send("晴，让 Antigravity 先检查工作台，收到结果后你再判断是否需要让 Claude 复核。")
        self.assertEqual([r[0] for r in self.actions], ["gemini"])
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(len(self.events), 1)
        self.assertEqual(conductor.classify("晴，让 Antigravity 做夜景，如果改动了窗框，再让 Claude 修复。"), "dispatch")
        self.assertNotEqual(conductor.classify("如果让 Claude 修改，再让 Kimi 复核呢？"), "dispatch")

    def test_sequence_not_parallel_second_is_writer(self):
        self.outputs = ["发现蓝色缺失", ("改好了", "blue")]
        self.steps = [move("deliver")]
        item = self.send("砚，让 Antigravity 先排查，等它返回后再让 Claude 修复。")
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(item["routes"]["writer"]["runtime"], "cursor")
        self.assertIn("发现蓝色缺失", self.actions[1][1])
        self.assertEqual(item["evidence"]["changes"], ["page.txt"])

    def test_change_authority_mid_mission_restricts_next_writer(self):
        self.steps = [move("ask")]
        key = self.create()
        first = self.wait(key)
        self.outputs = ["修好了"]
        self.store.action("continue_mission", {"id": key, "version": first["version"], "text": "后续只能让 Codex 处理",
                                                "request_id": "steer-rule"})
        item = self.wait(key)
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(item["authority"], "A")
        self.assertEqual([w[0] for w in self.actions], ["codex"])
        with self.assertRaises(ValueError):
            conductor.steer_authority(item, "改为只让 Kimi 做")

    def test_author_can_change_and_return_but_cannot_review(self):
        self.outputs = [("一", "1"), ("二", "2"), ("三", "3")]
        self.steps = [move("write", "codex"), move("write", "cursor"), move("write", "codex"), move("review", "cursor")]
        item = self.wait(self.create())
        self.assertEqual(item["status"], "Blocked")
        self.assertIn("越界", item["note"])
        self.assertEqual(self.actions[-1][2], "native-codex")
        self.assertEqual(len(set(item["sessions"].values())), 2)
        for role, task in item["sessions"].items():
            self.assertEqual(self.store.get("task", task)["role"], role)

    def test_b_allows_advice_but_never_another_writer(self):
        self.outputs = ["初稿", "意见"]
        self.steps = [move("inspect", "gemini"), move("write", "cursor")]
        item = self.wait(self.create(authority="B", first="codex"))
        self.assertEqual(item["status"], "Blocked")
        self.assertEqual(len(self.actions), 2)

    def test_stop_invalid_plan_and_failed_check_cannot_deliver(self):
        self.steps = [move("write", "codex"), move("deliver")]
        self.outputs = ["我已经修复"]
        item = self.wait(self.create(checks=[{"op": "exists", "path": "page.txt"}]))
        self.assertEqual(item["status"], "Blocked")
        self.assertIn("反例", item["note"])
        for n, bad in enumerate([move("write", "kimi"), dict(move("ask"), permission=True), move("accept")]):
            self.steps = [bad]
            self.assertEqual(self.wait(self.create(request_id=f"unsafe-seq-{n}"))["status"], "Blocked")
        self.assertEqual(len(self.actions), 1)

    def test_ask_and_handoff_during_planning_do_not_send_after_revocation(self):
        self.steps = [move("ask")]
        item = self.wait(self.create())
        self.assertEqual(item["status"], "WaitingInput")
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.steps = [lambda: gate.wait(3) and move("write", "cursor")]
        key = self.create(request_id="handoff-test")
        item = self.wait(key, lambda m: m["status"] == "Planning" and len(self.events) > 1)
        self.store.action("handoff_mission", {"id": key, "version": item["version"], "lead": "yan"})
        gate.set()
        self.assertEqual(self.wait(key)["status"], "Blocked")
        self.assertFalse(self.actions)

    def test_reassignment_only_on_known_failure_with_intact_copy(self):
        self.outputs = [lambda path: Outcome(False, error="not logged in"), "正常交付"]
        self.steps = [move("write", "cursor"), move("write", "codex"), move("deliver")]
        item = self.wait(self.create())
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(self.events[1]["event"], "failed")
        self.assertNotIn("cursor", [c["channel"] for c in self.events[1]["channels"]])
        def failed(path):
            (path / "partial.txt").write_text("changed")
            return Outcome(False, error="unexpected failure")
        self.outputs = [failed]
        self.steps = [move("write", "cursor")]
        item = self.wait(self.create(request_id="partial-change"))
        self.assertEqual(item["status"], "Blocked")
        self.assertEqual(len(self.actions), 3)

    def test_simplification_requires_one_verified_author_and_rechecks_grant(self):
        from server.work_review import trial_reason
        self.outputs = [("第一版", "clear"), ("对照版", "clear")]
        self.steps = [move("write", "cursor"), move("deliver")]
        m = self.wait(self.create(checks=[{"op": "contains", "path": "page.txt", "value": "clear"}]))
        self.assertEqual(m["status"], "Ready", m["note"])
        accepted = self.store.action("accept_mission", dict(id=m["id"], version=m["version"], digest=m["evidence"]["digest"]))
        self.assertTrue(trial_reason(accepted))
        self.assertEqual(self.store.current_work_review()["suggestions"][0]["id"], accepted["id"])
        for patch_fields in ({"authority": "A"}, {"require_review": "codex"}, {"first": "cursor"}, {"takeover": True},
                             {"bridge_id": "bound"}, {"failed_checks": [1]}, {"journal": accepted["journal"][:1]}):
            self.assertFalse(trial_reason({**accepted, **patch_fields}))
        trial = self.store.action("try_simple_route", dict(id=accepted["id"], version=accepted["version"], confirmed=True))
        checked = self.wait(trial["id"])
        self.assertEqual(checked["status"], "Ready", checked["note"])
        self.assertEqual(checked["calls"], 1)
        self.assertEqual(checked["checks"], accepted["checks"])
        self.assertEqual([a[0] for a in self.actions], ["cursor", "cursor"])
        self.store.action("accept_mission", dict(id=checked["id"], version=checked["version"], digest=checked["evidence"]["digest"]))
        report = self.store.current_work_review()
        self.assertEqual(report["metrics"]["trials"]["accepted"], 1)
        self.assertEqual(report["metrics"]["supervision"]["completed_steps"], 1)
        self.assertEqual(report["metrics"]["trials"]["calls_before"], 3)
        self.store.action("set_partner_team", {"members": [], "confirmed": True, "version": self.team["version"]})
        with self.assertRaisesRegex(ValueError, "范围已变更"):
            self.store._check_team(accepted)

    def test_audit_counts_a_returned_fix_only_once_with_nonidentical_versions(self):
        from server.workflow_audit import supervision_outcomes
        self.outputs = [("第一版", "off"), '{"verdict":"fail","reason":"遮挡"}', ("已调整", "on"),
                        '{"verdict":"pass","reason":"已移开"}']
        self.steps = [move("write", "cursor")]
        m = self.wait(self.create(first="cursor", authority="C", require_review="gemini"))
        runs = self.store.all("agent_run")
        metrics = supervision_outcomes([m], runs)
        self.assertEqual((metrics["reviews"], metrics["findings"], metrics["corrected"]), (2, 1, 1))
        self.assertEqual(metrics["review_cases"], [m["id"]])
        m["journal"][3]["digest"] = m["journal"][1]["digest"]
        m["journal"].append(m["journal"][1])
        metrics = supervision_outcomes([m], runs)
        self.assertEqual((metrics["reviews"], metrics["corrected"]), (2, 0))
        self.assertEqual(supervision_outcomes([m], [])["reviews"], 0)

    def test_own_choice_of_opus_is_the_first_writer_and_no_silent_login_reroute(self):
        self.steps = [move("write", "codex"), move("deliver")]
        self.outputs = [lambda path: Outcome(False, error="not logged in"), "不应改派"]
        item = self.send("请用 Cursor 里的 Claude Opus 5.6 修复按钮")
        self.assertEqual([a[0] for a in self.actions], ["cursor"])
        self.assertEqual(item["status"], "Blocked")
        self.assertIn("登录失效", item["note"])
        self.assertFalse(self.events)
        self.assertEqual(item["journal"][-1]["verdict"], "failed")
        self.assertTrue(item["journal"][-1]["run_id"])

    def test_quota_or_wrong_model_or_lost_receipt_requires_reconciliation(self):
        failures = [(Outcome(False, error="quota exceeded"), "WaitingQuota"),
                    (Outcome(False, error="wrong", reported_model="Claude Sonnet"), "Blocked"),
                    (Outcome(False, error="empty turn", incomplete=True), "Blocked")]
        for n, (outcome, status) in enumerate(failures):
            self.steps = [move("write", "cursor"), move("write", "codex"), move("deliver")]
            self.outputs = [lambda path: outcome, "材料不应转给下一位"]
            item = self.wait(self.create(request_id=f"bad-receipt-{n}"))
            self.assertEqual(item["status"], status, item["note"])
            self.assertEqual([a[0] for a in self.actions], ["cursor"] * (n + 1))

    def test_review_then_specific_author_only_on_failure(self):
        self.outputs = ['{"verdict":"fail","reason":"标题断行"}', ("已修正", "one line"),
                        '{"verdict":"pass","reason":"已在窄屏复测"}']
        item = self.send("先让 Antigravity 审核当前修改，有问题交给 Claude 修复，再交回原审核方")
        self.assertEqual([a[0] for a in self.actions], ["gemini", "cursor", "gemini"])
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertIn("标题断行", self.actions[1][1])
        self.assertEqual(item["repairs"], 1)
        self.assertFalse(self.events)

    def test_review_pass_never_runs_a_conditional_writer(self):
        self.outputs = ['{"verdict":"pass","reason":"原版标题正确"}']
        item = self.send("先让 Antigravity 审核当前修改，有问题交给 Cursor 修复")
        self.assertEqual([a[0] for a in self.actions], ["gemini"])
        self.assertEqual(item["result"], "原版标题正确")
        self.assertEqual(item["status"], "NeedsReview")
        self.assertEqual(item["calls"], 1)

    def test_explicit_review_only_cannot_become_a_write_on_failure(self):
        self.outputs = ['{"verdict":"fail","reason":"标题断行"}']
        item = self.send("只让 Antigravity 审核这份报告")
        self.assertEqual([a[0] for a in self.actions], ["gemini"])
        self.assertEqual(item["journal"][-1]["action"], "review")
        self.assertIn("标题断行", item["result"])
        self.assertEqual(item["status"], "WaitingInput")
        self.assertFalse(self.events)

    def test_real_owner_question_goes_back_to_asking_session(self):
        self.outputs = ["要保留哪个标题？\n【需要你回复】", ("已修改", "海风")]
        self.steps = [move("deliver")]
        item = self.wait(self.create(first="cursor", authority="C"))
        self.assertEqual(item["status"], "WaitingInput")
        self.assertEqual(item["journal"][-1]["verdict"], "question")
        self.assertEqual(item["journal"][-1]["summary"], "要保留哪个标题？")
        self.store.action("continue_mission", {"id": item["id"], "version": item["version"],
                          "request_id": "answer-2026", "text": "用海风。"})
        delivered = self.wait(item["id"])
        self.assertEqual(delivered["status"], "NeedsReview", delivered["note"])
        self.assertEqual(self.actions[-1][2], "native-cursor")
        self.assertIn("用海风", self.actions[1][1])
        self.assertEqual(len(self.events), 1)

    def test_staged_writers_are_reviewed_against_the_latest_copy(self):
        self.outputs = ['{"verdict":"fail","reason":"导航和页尾均缺失"}',
                        ("补上导航", "nav"), '{"verdict":"fail","reason":"页尾仍缺失"}',
                        ("补上页尾", "nav + footer"), '{"verdict":"pass","reason":"均已显示"}']
        self.steps = [move("write", "codex"), move("write", "cursor")]
        item = self.send("让 Antigravity 审核 Codex 和 Claude 做的东西，有问题交给他俩修正")
        self.assertEqual([a[0] for a in self.actions], ["gemini", "codex", "gemini", "cursor", "gemini"])
        self.assertEqual(item["repairs"], 2)
        self.assertIn("页尾仍缺失", self.actions[3][1])
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(item["evidence"]["review"]["verdict"], "pass")

    def test_natural_mode_prefix_and_sequenced_review(self):
        for text, policy in (("B，先让 Codex 做按钮", "B"), ("C 模式，让 Cursor 检查样式", "C"),
                             ("D，帮我把标题改成海风，你来统筹", "D"), ("让 Codex 先修改再让 Antigravity 审核", "C")):
            self.assertEqual(conductor.classify(text), "dispatch", text)
            opts = conductor.supervision_order(text, conductor.assignees(text), self.team, {})
            self.assertEqual(opts["authority"], policy, text)
        self.assertEqual(opts["initial"], "write")
        self.assertEqual(opts["require_review"], "gemini")
        self.assertNotEqual(conductor.classify("C 模式，如果让 Cursor 审核呢？"), "dispatch")
        self.assertNotEqual(conductor.classify("A，先别让 Codex 做了"), "dispatch")

    def test_form_respects_written_owner_limits_and_refuses_conflicts(self):
        self.outputs = ["简短说明"]
        item = self.wait(self.create(goal="只让 Codex 做这件事", authority="D"))
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(item["authority"], "A")
        self.assertEqual([a[0] for a in self.actions], ["codex"])
        for n, goal in enumerate(["只让 Kimi 写一份说明", "只让 Cursor 写一份说明", "先让 Claude 审核", "让 Claude Opus 5.4 写代码"]):
            with self.assertRaises(ValueError):
                self.create(goal=goal, first="codex", authority="C", request_id="mismatch-" + str(n))
        with self.assertRaisesRegex(ValueError, "Claude"):
            self.create(goal="让 Claude Opus 5.5 写代码", request_id="other-version")
        self.assertEqual(len(self.actions), 1)

    def test_form_repair_is_explicit_and_cannot_call_the_reviewer_as_writer(self):
        for n, fields in enumerate([dict(fix_by="gemini"), dict(fix_by="kimi"),
                dict(initial="write", fix_by="cursor"), dict(authority="A", fix_by="cursor")]):
            p = dict(first="gemini", authority="C", initial="review", request_id=f"fail-route-{n}")
            with self.assertRaises(ValueError):
                self.create(**{**p, **fields})
        self.outputs = ['{"verdict":"unknown","reason":"缺少基准图"}']
        item = self.wait(self.create(first="gemini", authority="C", initial="review", fix_by="cursor"))
        self.assertEqual(item["status"], "NeedsReview")
        self.assertEqual([a[0] for a in self.actions], ["gemini"])
        self.assertFalse(self.events)
