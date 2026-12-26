"""Desktop boundary tests, always against temporary data and loopback transport."""

import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from server import attachments
from server.app import database_owner, make_handler
from server.store import Store


class DesktopTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.database = self.root / "workspace.sqlite3"
        isolation = patch.dict(os.environ, {"PERSONAL_OS_ISOLATED": "1"})
        isolation.start()
        self.addCleanup(isolation.stop)

    def test_database_has_one_owner_until_shutdown(self):
        with database_owner(self.database):
            with self.assertRaisesRegex(RuntimeError, "已在运行"):
                with database_owner(self.database):
                    self.fail("duplicate recovery would interrupt live work")
        with database_owner(self.database) as path:
            self.assertEqual(path, self.database)
        self.assertFalse(self.database.exists())
        self.database.symlink_to(self.root / "different.sqlite3")
        with self.assertRaisesRegex(RuntimeError, "符号链接"):
            with database_owner(self.database):
                self.fail("symlink must not redirect a database")

    def test_restore_selected_sessions_after_restart_only_accepts_known_ids(self):
        store = Store(self.database)
        try:
            for key in ["left", "right", "old"]:
                store.put("task", {"id": key, "title": key, "status": "Review",
                                   "archived_at": "2026" if key == "old" else None})
            view = {"ids": ["right", "left"], "active": "left", "ratio": 47, "themed": False,
                    "side_width": 356, "side_fold": False}
            for change in [{"ids": ["left", "left"]}, {"ids": ["left", "missing"]}, {"ids": ["left", "old"]},
                           {"active": "other"}, {"ratio": 80}, {"themed": 1}, {"ids": [{"text": "x"}]},
                           {"side_width": 100}, {"side_fold": 1}]:
                with self.assertRaises(ValueError):
                    store.action("save_desk_view", {**view, **change})
            store.action("save_desk_view", {**view, "private_draft": "never persist"})
        finally:
            store.close()
        restored = Store(self.database)
        try:
            self.assertEqual(restored.get("settings", "settings")["desk_view"], view)
        finally:
            restored.close()

    def test_bootstrap_requires_desktop_session_then_http_only_cookie(self):
        (self.root / "index.html").write_text("<p>workspace</p>")
        store = Store(self.database)
        self.addCleanup(store.close)
        token = "a" * 72
        handler = make_handler(store, self.root, desktop_session=token)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def request(route, data=None, **headers):
            conn = HTTPConnection(*server.server_address, timeout=4)
            try:
                conn.request("GET" if data is None else "POST", route,
                             None if data is None else json.dumps(data),
                             {"Content-Type": "application/json", **headers})
                response = conn.getresponse()
                return response.status, response.read(), response.getheader("Set-Cookie")
            finally:
                conn.close()

        for path in ("/", "/api/state", "/api/partners/qing", "/api/report_index", "/api/sources"):
            self.assertEqual(request(path)[0], 403)
        self.assertEqual(request("/api/action/set_partner", {"partner": "yan"})[0], 403)
        self.assertEqual(request("/api/action/login_cursor", {})[0], 403)
        self.assertEqual(request("/", **{"X-Personal-OS-Session": "wrong"})[0], 403)
        status, body, value = request("/", **{"X-Personal-OS-Session": token})
        self.assertEqual(status, 200)
        self.assertNotIn(token.encode(), body)
        self.assertIn("HttpOnly", value)
        self.assertIn("SameSite=Strict", value)
        auth = {"Cookie": value.split(";")[0]}
        with store.atomic():
            owner = store.put("partner_turn", {"partner": "qing", "status": "Finished"})
            files = attachments.decode_files([{"name": "note.md", "base64": "YWJj"}])
            entry = attachments.save_files(store, owner["id"], files)[0]
        path = "/api/input_file/" + entry["id"]
        self.assertEqual(request(path)[0], 403)
        self.assertEqual(request(path, **auth, Origin="http://127.0.0.1:4444")[0], 403)
        self.assertEqual(request(path, **auth)[:2], (200, b"abc"))
        self.assertEqual(request("/api/input_file/../../note.md", **auth)[0], 404)
        self.assertEqual(request("/api/state", **auth)[0], 200)
        desk = {**auth, "X-Personal-OS-Reports": "defer"}
        with patch("server.store.report_index", side_effect=AssertionError("unexpected directory scan")):
            self.assertEqual(request("/api/state", **desk)[0], 200)
            self.assertEqual(request("/api/action/set_partner", {"partner": "qing"}, **desk)[0], 200)
        with patch("server.app.report_index", return_value={"reports": ["sample"]}) as scan:
            status, response, _ = request("/api/report_index", **auth)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(response)["reports"], ["sample"])
            scan.assert_called_once()
        self.assertEqual(request("/api/partners/qing", **auth, Origin="http://127.0.0.1:4444")[0], 403)
        self.assertEqual(request("/api/sources", **auth, Origin="http://127.0.0.1:4444")[0], 403)
        for query in ("page=-1", "page=oops", "scope=unknown"):
            self.assertEqual(request("/api/sources?" + query, **auth)[0], 400)
        with store.atomic():
            for i in range(26):
                store.put("intelligence_item", {"channel_id": "books", "title": str(i)})
            store.put("intelligence_item", {"channel_id": "books", "feedback": "ignore"})
            store.put("intelligence_item", {"source_kind": "workbuddy", "content": "private-session-body"})
        self.assertNotIn(b"private-session-body", request("/api/state", **desk)[1])
        first, last = [json.loads(request(f"/api/sources?channel=books&page={i}", **auth)[1]) for i in (0, 1)]
        self.assertTrue(first["more"])
        self.assertFalse(last["more"])
        self.assertEqual((len(first["items"]), len(last["items"])), (25, 1))
        self.assertEqual(len({i["id"] for i in first["items"] + last["items"]}), 26)
        self.assertNotIn(b"private-session-body", request("/api/sources", **auth)[1])
        self.assertIn(b"private-session-body", request("/api/sources?scope=workbuddy", **auth)[1])
        self.assertEqual(request("/api/action/set_partner", {"partner": "yan"}, **auth)[0], 200)
        self.assertEqual(request("/api/action/login_cursor", {}, **{**auth, "Origin": "http://127.0.0.1:1"})[0], 403)
        self.assertEqual(request("/mcp", {}, **auth)[0], 403)
        with patch.dict(os.environ, {"PERSONAL_OS_ISOLATED": "", "PERSONAL_OS_PREVIEW": "1"}):
            self.assertEqual(request("/mcp", {}, **auth)[0], 403)
        self.assertEqual(request("/api/action/save_assistant_settings", {"api_key": ""}, **auth)[0], 400)
