import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from server.command_bridge import CommandBridge, private_folder, SOCKET_NAME
from server.mission_cli import main, send
from server.runtime import RUNTIMES
from server.store import Store
from test_missions import LocalRuntime


class CommandTargetTests(unittest.TestCase):
    def test_doctor_uses_the_desktop_store_or_the_selected_test_directory(self):
        with patch.dict(os.environ, {}, clear=True), patch("server.mission_cli.send", return_value={}) as send_to, \
             patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(main(["doctor"]), 0)
            send_to.assert_called_once_with("~/Library/Application Support/Personal OS", {"op": "doctor"})
            os.environ["PERSONAL_OS_DATA_DIR"] = "/tmp/isolated"
            self.assertEqual(main(["doctor"]), 0)
            send_to.assert_called_with("/tmp/isolated", {"op": "doctor"})
            self.assertEqual(main(["--data-dir", "/tmp/other", "doctor"]), 0)
            send_to.assert_called_with("/tmp/other", {"op": "doctor"})

    def test_isolated_or_empty_target_never_falls_back_to_daily_data(self):
        cases = ({"PERSONAL_OS_ISOLATED": "1"}, {"PERSONAL_OS_PREVIEW": "1"}, {"PERSONAL_OS_DATA_DIR": ""},
                 {"PERSONAL_OS_ISOLATED": "1", "PERSONAL_OS_DATA_DIR": "~/Library/Application Support/Personal OS"})
        for env in cases:
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True), \
                 patch("server.mission_cli.send") as send_to, patch("sys.stderr", new_callable=io.StringIO):
                with self.assertRaises(SystemExit) as error:
                    main(["doctor"])
                self.assertEqual(error.exception.code, 2)
                send_to.assert_not_called()


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/private/tmp" if Path("/private/tmp").exists() else None)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        self.data = self.root / "data"
        self.writer = LocalRuntime("writer")
        self.peer = LocalRuntime("peer")
        registry = patch.dict(RUNTIMES, {r.id: r for r in (self.writer, self.peer)})
        registry.start()
        self.addCleanup(registry.stop)
        self.store = Store(self.data / "db.sqlite3")
        self.addCleanup(self.store.close)
        self.store.command_bridge = CommandBridge(self.store)
        self.project = self.store.action("create_project", {"name": "演示", "workspace_path": str(self.source)})["id"]
        self.create = {"op": "create", "project_id": self.project, "goal": "为访客写一句问候",
                       "request_id": "first-request", "checks": [{"op": "exists", "path": "page.txt"}]}

    def enable(self, **kwargs):
        return self.store.action("configure_commands",
                                 {"enabled": True, "project_id": self.project, "runtime": self.writer.id, **kwargs})

    def wait(self, key):
        for _ in range(100):
            if key not in self.store._workers:
                return send(self.data, {"op": "status", "id": key})
            time.sleep(0.05)
        self.fail("本地目标没有返回")

    def cli(self, *args):
        result = subprocess.run([sys.executable, "-m", "server.mission_cli", "--data-dir", str(self.data), *args],
                                capture_output=True, timeout=10, check=True)
        return json.loads(result.stdout)

    def test_only_owner_can_preset_model_and_effort(self):
        self.writer.model_flag, self.writer.efforts = "--model", ("low", "high")
        self.enable(model="approved", effort="high")
        with self.assertRaises(ValueError):
            send(self.data, {**self.create, "model": "other", "effort": "low"})
        created = send(self.data, self.create)
        state = self.wait(created["id"])
        self.assertEqual(self.writer.choices, [("approved", "high")])
        self.store.action("continue_mission", {"id": created["id"], "version": state["version"], "target": "writer",
                                               "request_id": "change-level", "text": "再确认", "effort": "low"})
        state = self.wait(created["id"])
        with self.assertRaisesRegex(ValueError, "模型已变化"):
            send(self.data, {"id": created["id"], "version": state["version"], "op": "steer",
                             "request_id": "old-grant", "text": "再确认"})

    def test_client_in_separate_process_calls_same_store_once_and_only_reports_receipts(self):
        with self.assertRaises(ValueError):
            send(self.data, self.create)
        self.assertFalse((self.data / ".control").exists())
        self.enable(peer_runtime=self.peer.id)
        info = self.cli("doctor")
        self.assertEqual(info["phone"], "unverified")
        self.assertEqual(info["project_id"], self.project)
        cmd = ("create", "--mode", "pair", "--request-id", "desk-test", "--project", self.project, "--goal",
               self.create["goal"], "--checks", json.dumps(self.create["checks"]))
        created = self.cli(*cmd)
        key = created["id"]
        self.assertEqual(self.cli(*cmd)["id"], key)
        self.assertEqual(len(self.store.all("mission")), 1)
        self.assertEqual(self.wait(key)["status"], "Ready")
        evidence = self.cli("evidence", key)
        self.assertEqual(len(evidence["started_runs"]), 3)
        self.assertEqual(evidence["verdict"], "pass")
        for internal in ("result", "work_path", "executable", "goal", "source", "references"):
            self.assertNotIn(internal, evidence)
        with self.assertRaises(ValueError):
            send(self.data, {**self.create, "request_id": "other-request"})
        path = private_folder(self.data) / SOCKET_NAME
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.store.action("configure_commands", {"enabled": False})
        self.assertFalse(path.exists())
        with self.assertRaises(ValueError):
            send(self.data, {"op": "status", "id": key})
        self.enable()
        with self.assertRaises(ValueError):
            send(self.data, {"op": "status", "id": key})

    def test_expired_unknown_cross_project_and_scope_expanding_requests_are_rejected(self):
        self.enable()
        for change in ({"project_id": "other"}, {"mode": "pair"}, {"runtime": "codex"}, {"op": "accept"},
                       {"op": "chat_partner"}, {"workspace_path": "/tmp"}, {"op": "status", "id": "other"},
                       {"checks": [{"op": "exists", "path": "../file"}]}):
            with self.assertRaises(ValueError):
                send(self.data, {**self.create, **change})
        for expires in (0, int(time.time()) + 5000):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(3)
                conn.connect(str(private_folder(self.data) / SOCKET_NAME))
                conn.sendall(json.dumps({**self.create, "expires": expires}).encode() + b"\n")
                self.assertIn("有效期", json.loads(conn.recv(1024))["error"])
        self.assertFalse(self.store.all("mission"))
        self.store.action("update_project", {"id": self.project, "workspace_path": str(self.root / "other")})
        with self.assertRaisesRegex(ValueError, "路径"):
            send(self.data, self.create)

    def test_pause_resume_cancel_and_stale_version(self):
        self.writer.scenario = "slow"
        self.enable()
        created = send(self.data, self.create)
        key = created["id"]
        pause = {"op": "pause", "id": key, "version": created["version"]}
        paused = send(self.data, pause)
        self.assertEqual(paused["status"], "Paused")
        with self.assertRaises(ValueError):
            send(self.data, pause)
        resumed = send(self.data, {**pause, "op": "resume", "version": paused["version"]})
        self.assertNotEqual(resumed["status"], "Paused")
        canceled = send(self.data, {**pause, "op": "cancel", "version": resumed["version"]})
        self.assertEqual(canceled["status"], "Canceled")
        self.assertEqual(self.wait(key)["status"], "Canceled")

    def test_steering_budget_deduplicates_and_folder_links_are_rejected(self):
        link = self.data / ".control"
        link.symlink_to(self.source, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.enable()
        link.unlink()
        self.enable()
        key = send(self.data, self.create)["id"]
        for i in (1, 2):
            item = self.wait(key)
            msg = {"op": "steer", "id": key, "text": "只用短句", "version": item["version"],
                   "request_id": f"steer-{i:03}"}
            self.assertEqual(send(self.data, msg)["revision"], i + 1)
            self.assertEqual(send(self.data, msg)["revision"], i + 1)
        item = self.wait(key)
        with self.assertRaisesRegex(ValueError, "次数"):
            send(self.data, {**msg, "version": item["version"], "request_id": "steer-003"})
        self.assertEqual(len(self.writer.invocations), 3)
