import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from server.mission_files import criteria, inspect_switch, web_helper
from server.runtime import RUNTIMES, Runtime
from server.store import Store

STEPS = [{"click": "#agenda", "target": "main", "text": "日程"},
         {"click": "#note", "target": "main", "text": "文稿"}]
SWITCH = {"op": "switch", "path": "index.html", "steps": STEPS}
BROKEN = """<html><body style="font:24px system-ui;background:#f3f7f7;padding:42px;color:#193840">
<h2>本地测试页</h2><button id="note" onclick="document.querySelector('main').innerText='文稿'">文稿</button>
<button id="agenda" onclick="document.querySelector('main').innerText=''">日程</button>
<main style="padding:18px">文稿</main></body></html>"""


class PageRuntime(Runtime):
    id, label, binary = "webkit-demo", "WebKit 测试替身", sys.executable

    def command(self, executable, workspace, output, prompt):
        patch_page = """from pathlib import Path
import sys
prompt = sys.stdin.read()
page = Path('index.html')
if '失败证据' in prompt:
    page.write_text(page.read_text().replace("innerText=''", "innerText='日程'"))
else:
    page.write_text(page.read_text().replace("测试页", "测试页面"))
print("宣称切页问题已解决")
"""
        return [executable, "-I", "-c", patch_page]


class WebCheckTests(unittest.TestCase):
    def test_switch_contract_is_bounded(self):
        for bad in ([], STEPS[:1], STEPS * 4, [STEPS[0], STEPS[0]], [None, None]):
            with self.assertRaises(ValueError):
                criteria([{**SWITCH, "steps": bad}])
        with self.assertRaises(ValueError):
            criteria([SWITCH, SWITCH])
        self.assertEqual(criteria([SWITCH]), [SWITCH])

    @unittest.skipUnless(web_helper(), "Build the macOS WebKit helper first")
    def test_visibility_and_transition_are_required_even_if_both_labels_exist_in_html(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "site"
            root.mkdir()
            page = root / "index.html"
            fixed = BROKEN.replace("innerText=''", "innerText='日程'").replace("#193840", "black")
            samples = (
                ('<button id="agenda">一</button><button id="note">二</button><main>日程 文稿</main>', 1, "切换前"),
                (fixed.replace('padding:18px', 'padding:18px;color:transparent'), 0, "未显示"),
                (fixed + '<div style="position:fixed;inset:0;background:white"></div>', 0, "遮挡")
            )
            for source, count, reason in samples:
                with self.subTest(reason=reason):
                    page.write_text(source)
                    result = inspect_switch(root, SWITCH)
                    self.assertFalse(result["passed"])
                    self.assertEqual((result["count"], result["sample_at"]), (count, count + 1))
                    self.assertIn(reason, result["reason"])
            page.write_text(fixed)
            result = inspect_switch(root, SWITCH, 2)
            self.assertEqual((result["passed"], result["count"], result["sample_at"]), (True, 20, 2))

    @unittest.skipUnless(web_helper(), "Build the macOS WebKit helper first")
    def test_real_webkit_rejects_cosmetic_patch_before_twenty_switches(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        project = base / "source"
        project.mkdir()
        (project / "index.html").write_text(BROKEN)
        for args in (["init", "-q"], ["add", "index.html"],
                     ["-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-qm", "切页测试基线"]):
            subprocess.run(["git", "-C", str(project), *args], check=True)
        store = Store(base / "local" / "test.sqlite3")
        self.addCleanup(store.close)
        record = store.action("create_project", {"name": "本地验证", "workspace_path": str(project)})
        with patch.dict(RUNTIMES, {PageRuntime.id: PageRuntime()}):
            mission = store.action("create_mission", {"project_id": record["id"], "goal": "修复空白",
                                   "request_id": "web-test-001", "runtime": PageRuntime.id, "checks": [SWITCH]})
            until = time.monotonic() + 140
            while mission["id"] in store._workers and time.monotonic() < until:
                time.sleep(0.1)
            m = store.get("mission", mission["id"])
        self.assertEqual(m["status"], "Ready", m["note"])
        self.assertFalse(m["before"][0]["passed"])
        self.assertFalse(m["failed_checks"][0]["checks"][0]["passed"])
        self.assertEqual((m["evidence"]["checks"][0]["count"], m["repairs"]), (20, 1))
        for check in (m["before"][0], m["evidence"]["checks"][0]):
            mime, png = store.mission_preview(m["id"], check["screenshot"], proof=True)
            self.assertEqual(mime, "image/png")
            self.assertTrue(png.startswith(b"\x89PNG"))
        with self.assertRaises(ValueError):
            store.mission_preview(m["id"], "0" * 64, proof=True)
        with self.assertRaises(ValueError):
            store.mission_preview(m["id"], "../source/index.html")
        mime, data = store.mission_preview(m["id"], "index.html")
        self.assertTrue(mime.startswith("text/plain"))
        self.assertIn("innerText='日程'", data.decode())
        self.assertEqual((project / "index.html").read_text(), BROKEN)
        self.assertNotIn("png\":", json.dumps(store.state()))
        after = m["evidence"]["checks"][0]
        self.assertEqual(after["sample_at"], m["before"][0]["sample_at"])
        self.assertEqual(after["sample_at"], 1)
        screenshot = Path(m["work_path"]).parent / "evidence" / (after["screenshot"] + ".png")
        screenshot.write_bytes(b"unrelated image")
        with self.assertRaisesRegex(ValueError, "截图"):
            store.action("accept_mission", {"id": m["id"], "version": m["version"], "digest": m["evidence"]["digest"]})
        self.assertEqual(store.get("mission", m["id"])["status"], "Blocked")
