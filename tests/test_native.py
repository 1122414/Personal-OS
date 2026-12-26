"""Real stdio and Unix socket. Model decisions, worker outcomes and the client side are isolated fixtures."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from server import native_work, partner_mcp as mcp
from server.mission_files import fingerprint, inventory
from server.native_work import apply_texts
from server.partner_bridge import PartnerBridge
from server.runtime import Outcome, RUNTIMES
from server.store import Store


class NativeHandoffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/private/tmp" if Path("/private/tmp").exists() else None)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.data = self.root / "state"
        self.store = Store(self.data / "desk.db")
        self.addCleanup(self.store.close)
        self.bridge = self.store.partner_bridge = PartnerBridge(self.store)
        for rid in ("cursor", "codex"):
            self.enterContext(patch.object(RUNTIMES[rid], "command_path", return_value=sys.executable))
        self.orders = []
        self.events = []
        self.enterContext(patch("server.supervision.ask_codex", side_effect=self.plan))
        self.author = self.enterContext(patch.object(RUNTIMES["cursor"], "run", side_effect=self.worker))
        self.request = dict(goal="修复虚构的海风菜单", first="cursor", reviewer="gemini", request_id="from-ide-01")

    def enable(self, **extra):
        return self.store.action("configure_native", {"enabled": True, "confirmed": True, "clients": ["codex", "antigravity"],
                                 "native": ["antigravity"], "members": ["cursor"], **extra})

    def plan(self, exe, cancel, rules, prompt, receive, *args, **kwargs):
        self.events.append((rules, prompt))
        raw = self.orders.pop(0)
        receive("message", {"id": "lead", "text": raw if isinstance(raw, str) else json.dumps(raw)})

    def worker(self, exe, prompt, workspace, start, *args, **kw):
        start(Mock())
        count = self.author.call_count
        (workspace / "menu.txt").write_text("cover" if count == 1 else "open")
        return Outcome(True, result="done " + str(count), external_id="writer-1")

    def send(self, name, args=None, client="codex"):
        return mcp.call(self.data, client, name, args or {})

    def rpc(self, name, args=None, client="codex"):
        messages = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                    {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
                    {"id": 3, "method": "tools/call", "params": {"name": name, "arguments": args or {}}}]
        data = "".join(json.dumps({"jsonrpc": "2.0", **row}) + "\n" for row in messages)
        output = subprocess.run([sys.executable, "-I", "-B", mcp.__file__, "--client", client, "--data-dir", str(self.data)],
                                text=True, input=data, capture_output=True, timeout=15, check=True)
        self.assertFalse(output.stderr)
        hello, tools, response = [json.loads(line)["result"] for line in output.stdout.splitlines()]
        self.assertEqual(hello["protocolVersion"], "2025-06-18")
        self.assertEqual(len(tools["tools"]), 9)
        self.assertFalse(response["isError"], response)
        return json.loads(response["content"][0]["text"])

    def claim(self, suffix="a", client="antigravity"):
        job = self.rpc("claim_work", {"claim_id": "claim-test-" + suffix, "wait_seconds": 4}, client)
        self.assertIn("instructions", job, job)
        return job, {k: job[k] for k in ("claim_id", "run_id", "revision")}

    def wait(self, key):
        for _ in range(240):
            if key not in self.store._workers:
                return self.store.get("mission", key)
            time.sleep(.02)
        self.fail(self.store.get("mission", key)["note"])

    def test_disabled_and_scoped_request_authentication(self):
        self.assertFalse(self.rpc("partner_status")["enabled"])
        self.assertFalse(self.data.joinpath(".control").exists())
        with self.assertRaises(ValueError):
            self.enable(confirmed=False)
        with self.assertRaises(ValueError):
            self.enable(members=["claude"])
        with self.assertRaises(ValueError):
            self.enable(takeover=True)
        grant = self.enable()
        self.assertTrue(self.rpc("partner_status")["enabled"])
        self.assertNotIn("keys", grant)
        for name, args in (("ask_yan", {**self.request, "project_id": "elsewhere"}),
                           ("ask_yan", {**self.request, "first": "claude"}), ("claim_work", {"claim_id": "abc12345"}),
                           ("accept_mission", {}), ("ask_qing", {**self.request, "goal": []})):
            with self.assertRaises(ValueError):
                self.send(name, args)
        for change in ({"key": "forged"}, {"expires": 0}, {"client": "cursor"}, {"extra": 1}):
            with self.assertRaises(ValueError):
                self.bridge.handle({"op": "partner_status", "args": {}, "client": "codex", "key": self.bridge.keys["codex"],
                                    "expires": int(time.time()) + 50, **change})
        with patch.dict(os.environ, PERSONAL_OS_CHILD="1"), self.assertRaises(ValueError):
            self.send("partner_status")
        self.assertFalse(self.store.all("mission"))
        self.bridge.grant["expires"] = 0
        self.assertFalse(self.bridge.view()["enabled"])
        self.assertFalse(self.send("partner_status")["enabled"])

    def test_stdio_full_loop_cross_client_repair_and_redelivery(self):
        self.enable()
        self.orders = [{"action": "write", "channel": "cursor", "reason": "修复遮挡", "job": "移开浮层"}]
        result = self.rpc("ask_qing", self.request)
        key = result["id"]
        self.assertEqual(self.rpc("ask_qing", self.request)["id"], key)
        with self.assertRaises(ValueError):
            self.send("ask_yan", self.request)
        job, claim = self.claim()
        self.assertIn("独立复核", job["instructions"])
        self.assertNotIn(str(self.root), str(job))
        self.assertEqual(self.send("read_work", claim, "antigravity")["files"], ["menu.txt"])
        self.assertEqual(self.send("read_work", {**claim, "path": "menu.txt"}, "antigravity")["text"], "cover")
        with self.assertRaises(ValueError):
            self.send("mission_status", {"id": key}, "antigravity")
        with self.assertRaises(ValueError):
            self.send("read_work", {**claim, "path": "../other"}, "antigravity")
        with self.assertRaises(ValueError):
            self.send("claim_work", {"claim_id": "another-tab"}, "antigravity")
        body = {**claim, "digest": job["digest"], "result": '{"verdict":"fail","reason":"按钮被遮挡"}'}
        for patch_body in ({"revision": 2}, {"digest": "stale"}, {"files": [{"path": "x", "text": "change"}]}):
            with self.assertRaises(ValueError):
                self.send("return_work", {**body, **patch_body}, "antigravity")
        self.assertTrue(self.rpc("return_work", body, "antigravity")["received"])
        self.assertTrue(self.send("return_work", body, "antigravity")["repeated"])
        again, proof = self.claim("b")
        self.assertNotEqual(job["digest"], again["digest"])
        self.assertEqual(self.send("read_work", {**proof, "path": "menu.txt"}, "antigravity")["text"], "open")
        self.rpc("return_work", {**proof, "digest": again["digest"], "result": '{"verdict":"pass","reason":"按钮可见"}'}, "antigravity")
        result = self.rpc("mission_status", {"id": key, "wait_seconds": 4})
        self.assertEqual(result["status"], "NeedsReview", self.store.get("mission", key)["note"])
        self.assertEqual(result["review"]["verdict"], "pass")
        self.assertEqual(result["changes"], ["menu.txt"])
        self.assertEqual(self.rpc("read_delivery", {"id": key, "path": "menu.txt"})["text"], "open")
        self.assertEqual(self.author.call_count, 2)
        self.assertEqual(self.author.call_args.kwargs["session"], "writer-1")
        self.assertIn("按钮被遮挡", self.author.call_args.args[1])
        self.assertEqual(len(self.store.all("mission")), 1)
        self.assertNotIn("私聊", self.events[0][1])
        self.store.action("configure_native", {"enabled": False})
        self.assertFalse((self.data / ".control" / mcp.SOCKET).exists())
        with self.assertRaises(ValueError):
            self.send("mission_status", {"id": key})

    def test_consult_is_text_only_and_uses_yan(self):
        source = self.root / "example"
        source.mkdir()
        (source / "secret").write_text("private")
        project = self.store.action("create_project", {"name": "example", "workspace_path": str(source)})
        self.enable(project_id=project["id"], project_version=project["updated_at"])
        self.orders = ["建议留一处空白"]
        key = self.send("ask_yan", {"intent": "consult", "goal": "标题排版建议", "request_id": "consult-001"})["id"]
        self.assertEqual(self.wait(key)["status"], "NeedsReview")
        self.assertIn("你是砚", self.events[0][0])
        self.assertEqual(self.events[0][1], "标题排版建议")
        self.assertFalse(self.author.called)
        self.assertEqual(self.rpc("mission_status", {"id": key})["result"], "建议留一处空白")
        self.assertEqual(self.send("read_delivery", {"id": key})["files"], [])

    def test_native_writes_restricted_to_copy_and_receipt_digest(self):
        self.enable()
        payload = dict(first="gemini", goal="撰写文案", request_id="native-write-1", authority="A")
        key = self.send("ask_yan", payload)["id"]
        job, claim = self.claim()
        body = {**claim, "result": "已撰写", "digest": job["digest"]}
        data = [{"path": "title.txt", "text": "Breeze"}]
        for bad in ("../file", ".ssh/config", ".env", "/tmp/not-allowed", "title.txt"):
            with self.assertRaises(ValueError):
                self.send("return_work", {**body, "files": [*data, {"path": bad, "text": "no"}]}, "antigravity")
            self.assertEqual(self.send("read_work", claim, "antigravity")["files"], [])
        self.send("return_work", {**body, "files": data}, "antigravity")
        mission = self.wait(key)
        self.assertEqual(mission["status"], "NeedsReview")
        self.assertEqual(list(self.store._candidate(mission).parent.glob("previous-*")), [])
        self.assertEqual(self.send("read_delivery", {"id": key, "path": "title.txt"})["text"], "Breeze")
        self.assertEqual([a["name"] for a in self.store.all("artifact")], ["title.txt"])
        self.assertFalse(self.author.called)

    def test_failed_candidate_switch_restores_original_and_preserves_other_copies(self):
        root = self.root / "candidate"
        root.mkdir()
        (root / "title.txt").write_text("original")
        other = self.root / "previous-unrelated"
        other.mkdir()
        (other / "keep").write_text("untouched")
        digest = fingerprint(inventory(root))
        changes = [{"path": "title.txt", "text": "edited"}]
        rename = Path.rename

        def fail_second_rename(path, target):
            if path.name == "new" and target == root:
                raise OSError("failed to publish staged copy")
            return rename(path, target)

        with patch.object(Path, "rename", fail_second_rename):
            with self.assertRaisesRegex(OSError, "failed to publish"):
                apply_texts(root, digest, changes)
        self.assertEqual((root / "title.txt").read_text(), "original")
        self.assertEqual(list(self.root.glob("previous-*")), [other])
        apply_texts(root, digest, changes)
        self.assertEqual((root / "title.txt").read_text(), "edited")
        self.assertEqual(list(self.root.glob("previous-*")), [other])
        self.assertEqual((other / "keep").read_text(), "untouched")

    def test_revoked_or_canceled_claim_never_authorizes_a_late_answer(self):
        self.enable()
        key = self.send("ask_qing", self.request)["id"]
        job, claim = self.claim()
        live = self.store.get("mission", key)
        self.store.action("control_mission", {"id": key, "version": live["version"], "action": "cancel"})
        with self.assertRaises(ValueError):
            self.send("return_work", {**claim, "digest": job["digest"], "result": "late"}, "antigravity")
        self.assertEqual(self.wait(key)["status"], "Canceled")
        self.assertFalse(self.bridge.keys["codex"] in json.dumps(self.store.state(include_reports=False)))

    def test_partner_chat_routes_to_authorized_desktop_without_executable(self):
        self.enable()
        with patch.object(RUNTIMES["gemini"], "command_path", return_value=None):
            result = self.store.action("chat_partner", dict(partner="qing", question="让 Antigravity 审核这份标题",
                                       partner_runtime="codex", model="", effort="", request_id="native-chat-01"))
            turn = self.store.get("partner_turn", result["id"])
            self.assertFalse(turn.get("rejected"), turn["answer"])
            self.assertIn("work_id", result, turn)
            job, claim = self.claim()
            self.assertEqual(job["role"], "review_gemini")
            self.assertEqual(self.bridge.view()["connected"], ["antigravity"])
            with self.assertRaises(ValueError):
                self.send("mission_status", {"id": result["work_id"]})
            self.send("return_work", {**claim, "digest": job["digest"], "result": '{"verdict":"pass","reason":"清晰"}'}, "antigravity")
            self.assertEqual(self.wait(result["work_id"])["status"], "NeedsReview")

    def test_saved_desktop_workflow_requires_fresh_identical_grant_and_never_reuses_credentials(self):
        original = self.enable()
        result = self.store.action("chat_partner", dict(partner="qing", question="让 Antigravity 审核这份标题",
                                   partner_runtime="codex", model="", effort="", request_id="old-chat-flow"))
        job, claim = self.claim("previous")
        self.send("return_work", {**claim, "digest": job["digest"], "result": '{"verdict":"pass","reason":"清晰"}'}, "antigravity")
        item = self.wait(result["work_id"])
        accepted = self.store.action("accept_mission", {"id": item["id"], "version": item["version"],
                                     "digest": item["evidence"]["digest"], "manual_review": True})
        flow = self.store.action("save_workflow", {"id": item["id"], "version": accepted["version"], "name": "独立核对"})
        recipe = self.store._settings()["workflows"][0]
        self.assertEqual(recipe["access"], "desktop")
        self.assertNotIn(original["id"], json.dumps(recipe))
        payload = {"workflow_id": flow["id"], "standalone": True, "request_id": "new-flow-case",
                   "goal": "核对新的封面", "lead": "qing"}
        with self.assertRaisesRegex(ValueError, "重新授权"):
            self.store.action("create_mission", payload)
        self.store.action("configure_native", {"enabled": False})
        self.enable(clients=["cursor"], native=["cursor"], members=[])
        with self.assertRaises(ValueError):
            self.store.action("create_mission", payload)
        self.assertFalse(self.bridge.view()["mission_id"])
        self.store.action("configure_native", {"enabled": False})
        current = self.enable()
        self.assertNotEqual(current["id"], original["id"])
        ret = self.store.action("chat_partner", dict(partner="qing", question="按「独立核对」流程，核对新的封面",
                                workflow_id=flow["id"], request_id="flow-restore-qa"))
        self.assertTrue(ret.get("work_id"), self.store.get("partner_turn", ret["id"])["answer"])
        updated, pickup = self.claim("renewed")
        self.assertEqual(updated["role"], job["role"])
        self.assertNotIn("这份标题", str(updated))
        self.send("return_work", {**pickup, "digest": updated["digest"], "result": '{"verdict":"pass","reason":"正确"}'}, "antigravity")
        finish = self.wait(ret["work_id"])
        self.assertEqual(finish["bridge_id"], current["id"])
        self.assertEqual(finish["status"], "NeedsReview")
        self.author.assert_not_called()

    def test_yan_uses_authorized_cursor_desktop_without_clearing_cli_refusal(self):
        from server.runtime import command_stamp
        self.store.channel_checks["cursor", command_stamp(sys.executable), "catalog"] = {
            "issue": "login", "count": 0, "at": "2026-01-01"}
        self.enable(clients=["cursor"], native=["cursor"], members=[])
        result = self.store.action("chat_partner", dict(partner="yan", question="只让 Cursor 写一句雨后问候",
                                   partner_runtime="codex", model="", effort="", request_id="native-chat-cursor"))
        job, claim = self.claim("editor", "cursor")
        self.rpc("read_work", {**claim, "progress": "checking"}, "cursor")
        self.rpc("return_work", {**claim, "digest": job["digest"], "result": "海风"}, "cursor")
        self.assertEqual(self.wait(result["work_id"])["status"], "NeedsReview")
        channel = next(a for a in self.store.state()["runtime"]["agents"] if a["id"] == "cursor")
        self.assertTrue(channel["catalog_denied"])
        self.assertTrue(channel["native_status"]["last_return_at"])
        self.assertFalse(channel["last_response_at"])
        self.author.assert_not_called()

    def test_revoke_outstanding_work_blocks_further_dispatch(self):
        self.enable()
        key = self.send("ask_qing", self.request)["id"]
        job, claim = self.claim()
        self.store.action("configure_native", {"enabled": False})
        m = self.wait(key)
        self.assertEqual(m["status"], "Blocked")
        self.assertFalse(self.bridge.pending)
        self.assertEqual(self.store.get("agent_run", claim["run_id"])["status"], "Canceled")
        self.enable()
        with self.assertRaises(ValueError):
            self.send("return_work", {**claim, "digest": job["digest"], "result": "late"}, "antigravity")
        with self.assertRaises(ValueError):
            self.send("ask_qing", self.request)

    def test_addendum_retires_an_unanswered_claim(self):
        self.enable()
        key = self.send("ask_qing", self.request)["id"]
        job, claim = self.claim()
        self.orders = [{"action": "ask", "channel": "", "reason": "需要判断", "job": "是否保留旧版？"}]
        body = dict(id=key, version=self.store.get("mission", key)["version"], request_id="steer-once", text="改用深色")
        self.send("follow_up", body)
        m = self.wait(key)
        self.assertEqual(m["revision"], 2, m["note"])
        self.assertEqual(m["status"], "WaitingInput", m["note"])
        self.assertIn("改用深色", self.events[-1][1])
        self.assertEqual(self.send("follow_up", body)["revision"], 2)
        self.assertEqual(self.bridge.view()["remaining"], 1)
        with self.assertRaises(ValueError):
            self.send("return_work", {**claim, "digest": job["digest"], "result": "late"}, "antigravity")

    def test_origin_sees_safe_block_reason_after_failure(self):
        self.enable()
        self.author.side_effect = lambda exe, prompt, root, start, *args, **kw: (
            start(Mock()) or Outcome(False, error="client not logged in /private/user-credential"))
        key = self.send("ask_qing", self.request)["id"]
        self.assertEqual(self.wait(key)["status"], "Blocked")
        result = self.send("mission_status", {"id": key})
        self.assertIn("登录", result["note"])
        self.assertNotIn("private", str(result))
        self.assertEqual(result["history"][-1]["verdict"], "failed")

    def test_native_review_first_assigns_only_a_confirmed_defect(self):
        self.enable()
        start = dict(goal="核对菜单", intent="review", first="gemini", reviewer="gemini",
                     fix_by="cursor", request_id="mcp-review-fix")
        with self.assertRaises(ValueError):
            self.send("ask_yan", dict(start, fix_by="codex"))
        key = self.rpc("ask_yan", start)["id"]
        job, claim = self.claim("initial")
        self.assertFalse(self.author.called)
        self.rpc("return_work", {**claim, "digest": job["digest"],
                                 "result": '{"verdict":"fail","reason":"找不到菜单"}'}, "antigravity")
        job, claim = self.claim("after")
        self.assertEqual(self.author.call_count, 1)
        self.assertIn("找不到菜单", self.author.call_args.args[1])
        self.rpc("return_work", {**claim, "digest": job["digest"],
                                 "result": '{"verdict":"pass","reason":"已显示菜单"}'}, "antigravity")
        self.assertEqual(self.wait(key)["status"], "NeedsReview")
        result = self.rpc("mission_status", {"id": key})
        self.assertEqual((result["lead"], result["repairs"], result["review"]["verdict"]), ("yan", 1, "pass"))
        self.assertEqual([r["lead"] for r in self.store.all("agent_run")], ["yan"] * 3)
        self.assertFalse(self.events)

    def test_native_owner_question_and_same_lead_return(self):
        self.enable()
        key = self.send("ask_yan", dict(goal="撰写标题", first="gemini", authority="A",
                                        request_id="ask-user-native"))["id"]
        job, claim = self.claim("question")
        request = {**claim, "digest": job["digest"], "result": "标题用哪一个？\n【需要你回复】"}
        with self.assertRaises(ValueError):
            self.send("return_work", {**request, "files": [{"path": "title", "text": "不能先写"}]}, "antigravity")
        self.send("return_work", request, "antigravity")
        item = self.wait(key)
        self.assertEqual(item["status"], "WaitingInput")
        status = self.send("mission_status", {"id": key})
        self.assertEqual(status["result"], "标题用哪一个？")
        self.send("follow_up", {"id": key, "version": status["version"], "request_id": "reply-user-native",
                                "text": "采用海风"})
        job, claim = self.claim("answer")
        self.assertIn("采用海风", job["instructions"])
        self.assertEqual(job["revision"], 2)
        self.send("return_work", {**claim, "digest": job["digest"], "result": "海风"}, "antigravity")
        self.assertEqual(self.wait(key)["status"], "NeedsReview")
        self.assertFalse(self.events)
        self.assertTrue(all(run["lead"] == "yan" for run in self.store.all("agent_run")))

    def test_activity_changes_only_on_new_client_or_work_and_expires(self):
        grant = self.enable()
        initial = self.bridge.view()["activity"]
        self.send("partner_status")
        connected = self.bridge.view()["activity"]
        self.assertNotEqual(connected, initial)
        self.send("partner_status")
        self.assertEqual(connected, self.bridge.view()["activity"])
        self.send("ask_qing", self.request)
        active = self.bridge.view()["activity"]
        self.assertNotEqual(active, connected)
        self.send("ask_qing", self.request)
        self.assertEqual(active, self.bridge.view()["activity"])
        self.assertNotIn(grant["id"], active)
        self.assertNotIn("activity", self.bridge.configure({"enabled": False}))

    def test_status_is_not_polling_and_idle_clients_expire(self):
        self.enable()
        client = "antigravity"
        presence = lambda: self.bridge.view()["presence"][client]
        self.assertEqual(presence()["state"], "unseen")
        self.send("partner_status", client=client)
        self.assertEqual(presence()["state"], "seen")
        self.send("claim_work", {"claim_id": "idle-client"}, client)
        self.assertEqual(presence()["state"], "polling")
        self.bridge.contacts[client]["poll"] -= 60
        self.assertEqual(presence()["state"], "seen")
        self.bridge.contacts[client]["seen"] -= 60
        self.assertNotIn(client, self.bridge.view()["connected"])
        self.assertEqual(presence()["state"], "stale")
        self.assertFalse(self.store.all("agent_run"))

    def test_reminder_and_owner_visible_progress_need_the_actual_claim_and_revision(self):
        self.enable()
        clock = self.enterContext(patch.object(self.store, "mission_elapsed", return_value=0))
        key = self.send("ask_yan", self.request)["id"]
        job, claim = self.claim()
        clock.return_value = native_work.REMINDER_SECONDS + 10
        for _ in range(120):
            if self.bridge.view()["presence"]["antigravity"]["state"] == "reminded":
                break
            time.sleep(.02)
        self.assertTrue(self.send("mission_status", {"id": key})["current"]["reminded"])
        for invalid in ({"progress": "done"}, {"progress": "checking", "revision": 2},
                        {"progress": "checking", "claim_id": "wrong-worker"}):
            with self.assertRaises(ValueError):
                self.send("read_work", {**claim, **invalid}, "antigravity")
        self.assertEqual(self.store.get("agent_run", claim["run_id"])["active_at"], 0)
        response = self.rpc("read_work", dict(claim, progress="checking"), "antigravity")
        self.assertIn("reminder", response)
        self.assertTrue(response["progress_received"])
        self.assertEqual(self.send("mission_status", {"id": key})["current"],
                         {"channel": "gemini", "claimed": True, "reminded": False, "progress": "checking"})
        clock.return_value = native_work.IDLE_SECONDS + 5
        self.send("return_work", {**claim, "digest": job["digest"], "result": '{"verdict":"pass","reason":"ok"}'}, "antigravity")
        self.assertEqual(self.wait(key)["status"], "NeedsReview")
        self.assertTrue(self.bridge.view()["presence"]["antigravity"]["last_return_at"])

    def test_d_unclaimed_step_replans_exactly_once_inside_the_pool(self):
        self.enable()
        self.orders = [{"action": action, "channel": name, "job": "撰写标题", "reason": "按当前回执选择"}
                       for action, name in (("write", "gemini"), ("write", "cursor"), ("deliver", ""))]
        with patch.object(native_work, "CLAIM_SECONDS", 0):
            key = self.send("ask_qing", {"goal": "撰写标题", "request_id": "waiting-replan"})["id"]
            item = self.wait(key)
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        self.assertEqual(self.author.call_count, 1)
        self.assertEqual(item["journal"][0]["verdict"], "failed")
        self.assertIn("未领取", item["journal"][0]["summary"])
        self.assertNotIn("gemini", [r["channel"] for r in json.loads(self.events[1][1])["channels"]])
        self.assertFalse(self.bridge.pending)
        self.assertEqual(item["calls"], 5)

    def test_idle_receipt_cannot_overwrite_reassignment(self):
        self.enable()
        clock = self.enterContext(patch.object(self.store, "mission_elapsed", return_value=0))
        self.orders = [{"action": action, "channel": name, "job": "编写菜单", "reason": "依据回执"}
                       for action, name in (("write", "gemini"), ("write", "cursor"), ("deliver", ""))]
        key = self.send("ask_yan", {"goal": "编写菜单", "request_id": "revoke-claimed"})["id"]
        job, claim = self.claim()
        clock.return_value = native_work.IDLE_SECONDS
        late = {**claim, "digest": job["digest"], "result": "late", "files": [{"path": "menu.txt", "text": "late"}]}
        with self.assertRaises(ValueError):
            self.send("return_work", late, "antigravity")
        item = self.wait(key)
        self.assertEqual(item["status"], "NeedsReview", item["note"])
        with self.assertRaises(ValueError):
            self.send("return_work", late, "antigravity")
        self.assertEqual((self.store._candidate(item) / "menu.txt").read_text(), "cover")
        self.assertEqual(self.store.get("agent_run", claim["run_id"])["failure_reason"], "idle")

    def test_pinned_unclaimed_role_blocks_without_spending_on_a_substitute(self):
        self.enable()
        with patch.object(native_work, "CLAIM_SECONDS", 0):
            key = self.send("ask_qing", self.request)["id"]
            item = self.wait(key)
        self.assertEqual(item["status"], "Blocked")
        self.assertIn("未领取", self.send("mission_status", {"id": key})["note"])
        self.assertFalse(self.events)
        self.assertEqual(self.author.call_count, 1)
        self.assertFalse(self.bridge.pending)

    def test_nudge_is_scoped_deduplicated_and_does_not_extend_a_lease(self):
        self.enable()
        key = self.send("ask_yan", self.request)["id"]
        job, claim = self.claim()
        current = self.store.get("mission", key)
        action = {"id": key, "version": current["version"], "action": "nudge", "run_id": job["run_id"]}
        before = self.store.get("agent_run", job["run_id"])["active_at"]
        with self.assertRaises(ValueError):
            self.store.action("control_mission", {**action, "run_id": "stale"})
        with self.assertRaises(ValueError):
            self.store.action("control_mission", {**action, "version": 0})
        question = {"partner": "yan", "question": "砚，催一下 Antigravity", "request_id": "nudge-00001"}
        turn = self.store.action("chat_partner", question)
        self.assertEqual(self.store.get("partner_turn", turn["id"])["action"], "nudge")
        self.assertEqual(self.send("partner_status", {}, "antigravity")["work_state"], "reminded")
        now = self.store.get("agent_run", job["run_id"])
        self.store.action("control_mission", action)
        again = self.store.get("agent_run", job["run_id"])
        self.assertEqual(now["reminder_at"], again["reminder_at"])
        self.assertEqual(again["active_at"], before)
        self.assertEqual(self.store.get("mission", key)["calls"], current["calls"])
        self.assertIn("reminder", self.send("read_work", claim, "antigravity"))
        self.send("read_work", dict(claim, progress="checking"), "antigravity")
        self.assertNotIn("reminder", self.send("read_work", claim, "antigravity"))
        paused = self.store.action("control_mission", {**action, "action": "pause"})
        with self.assertRaises(ValueError):
            self.store.action("control_mission", {**action, "version": paused["version"]})
        resumed = self.store.action("control_mission", {**action, "action": "resume", "version": paused["version"]})
        self.send("return_work", {**claim, "digest": job["digest"], "result": '{"verdict":"pass","reason":"ok"}'}, "antigravity")
        self.assertEqual(self.wait(key)["status"], "NeedsReview")
        with self.assertRaises(ValueError):
            self.store.action("control_mission", {**action, "version": resumed["version"]})
