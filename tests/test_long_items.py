from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from server.store import Store


class LongItemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "test.sqlite3")

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def items(self):
        return {item["title"]: item for item in self.store.state()["long_items"]}

    def test_create_update_delete_and_validation(self):
        item = self.store.action("create_long_item", {"title": "秋招准备", "next": "改  简历"})
        self.assertEqual((item["status"], item["next"], item["progress"]), ("active", "改 简历", ""))
        self.store.action("update_long_item", {"id": item["id"], "progress": "投了 3 家", "status": "paused"})
        self.assertEqual((self.items()["秋招准备"]["progress"], self.items()["秋招准备"]["status"]), ("投了 3 家", "paused"))
        with self.assertRaisesRegex(ValueError, "状态无效"):
            self.store.action("update_long_item", {"id": item["id"], "status": "later"})
        with self.assertRaisesRegex(ValueError, "过长"):
            self.store.action("update_long_item", {"id": item["id"], "next": "x" * 501})
        with self.assertRaises(ValueError):
            self.store.action("create_long_item", {"title": "  "})
        self.assertEqual([e["type"] for e in self.store.events()][:2], ["LongItemUpdated", "LongItemCreated"])
        self.store.action("delete_long_item", {"id": item["id"]})
        self.assertEqual(self.store.state()["long_items"], [])

    def test_next_step_becomes_todo_once_and_prompts_for_a_new_one(self):
        item = self.store.action("create_long_item", {"title": "秋招学习进度", "next": "过一遍项目难点"})
        self.assertIsNone(self.items()["秋招学习进度"]["next_todo"])
        payload = {"title": item["next"], "today": True, "long_item_id": item["id"], "next_snapshot": item["next"]}
        todo = self.store.action("create_todo", payload)
        self.assertEqual(self.store.action("create_todo", payload)["id"], todo["id"])
        self.assertEqual(self.items()["秋招学习进度"]["next_todo"], {"id": todo["id"], "done": False, "planned_date": todo["planned_date"]})
        self.store.action("toggle_todo", {"id": todo["id"]})
        self.assertTrue(self.items()["秋招学习进度"]["next_todo"]["done"])
        self.store.action("update_long_item", {"id": item["id"], "next": "模拟面试一次"})
        self.assertIsNone(self.items()["秋招学习进度"]["next_todo"])
        self.assertEqual(len(self.store.all("todo")), 1)
        with self.assertRaisesRegex(ValueError, "不存在"):
            self.store.action("create_todo", {"title": "x", "long_item_id": "missing", "next_snapshot": "x"})

    def test_old_obsidian_items_and_vault_path_migrate_once_without_touching_notes(self):
        vault = self.root / "vault"
        (vault / "首页数据").mkdir(parents=True)
        (vault / "工作").mkdir()
        note = vault / "工作" / "秋招学习进度.md"
        note.write_text('---\ntags:\n  - 求职\nhome_progress: "准备字节10.8面试"\nhome_next: 复盘\nhome_status: paused\n---\n# 正文\n')
        tasks = [{"id": "study", "title": "秋招学习进度", "note": "工作/秋招学习进度.md"},
                 {"id": "missing", "title": "缺失笔记", "note": "工作/不存在.md"},
                 {"id": "escape", "title": "越界", "note": "../outside.md"}]
        (vault / "首页数据" / "工作台.json").write_text(json.dumps({"tasks": tasks}, ensure_ascii=False))
        before = note.read_text()
        self.store.put("settings", {**self.store.get("settings", "settings"), "obsidian_vault": str(vault)})
        self.store.close()
        self.store = Store(self.root / "test.sqlite3")
        items = self.items()
        self.assertEqual((items["秋招学习进度"]["progress"], items["秋招学习进度"]["next"], items["秋招学习进度"]["status"]),
                         ("准备字节10.8面试", "复盘", "paused"))
        self.assertEqual((items["缺失笔记"]["status"], items["越界"]["progress"]), ("active", ""))
        settings = self.store.get("settings", "settings")
        self.assertEqual(settings["reports_root"], str(vault))
        self.assertNotIn("obsidian_vault", settings)
        self.assertEqual(note.read_text(), before)
        self.store.close()
        self.store = Store(self.root / "test.sqlite3")
        self.assertEqual(len(self.store.state()["long_items"]), 3)


if __name__ == "__main__":
    unittest.main()
