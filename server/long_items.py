"""Long-running items (e.g. 秋招准备): progress, next step and status, kept in Personal OS.

A next step can become a to-do for today. The to-do remembers the item and the next-step text
at that moment, so writing a new next step offers a fresh "→ 今天做".
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .common import required_text

LONG_ITEM_KINDS = ("long_item",)
LONG_ITEM_ACTIONS = ("create_long_item", "update_long_item", "delete_long_item")
LONG_ITEM_STATUSES = ("active", "paused", "done")
MAX_TEXT = 500
LEGACY_CONFIG = Path("首页数据") / "工作台.json"
LEGACY_FIELDS = ("home_progress", "home_next", "home_status")


def _text(value: Any, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise ValueError(f"{field}格式无效或过长")
    return " ".join(value.split())


def _legacy_fields(text: str) -> dict[str, str]:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 3)
    values = {}
    for line in text[4:end].split("\n") if end != -1 else []:
        key, sep, raw = line.partition(":")
        if not sep or key not in LEGACY_FIELDS:
            continue
        raw = raw.strip()
        try:
            value = json.loads(raw) if raw.startswith('"') else raw.strip("'")
        except json.JSONDecodeError:
            value = raw.strip('"')
        values[key] = " ".join(str(value).split())
    return values


def legacy_items(vault: Path) -> list[dict[str, Any]]:
    """Items from the old Obsidian homepage config and its notes' ``home_*`` properties; read only."""
    try:
        tasks = json.loads((vault / LEGACY_CONFIG).read_text(encoding="utf-8")).get("tasks", [])
    except (OSError, ValueError, AttributeError):
        return []
    items = []
    for task in tasks if isinstance(tasks, list) else []:
        if not isinstance(task, dict) or not str(task.get("title") or "").strip():
            continue
        fields = {}
        note = task.get("note")
        if isinstance(note, str) and note.endswith(".md"):
            path = (vault / note).resolve()
            try:
                if path.is_relative_to(vault.resolve()) and path.is_file() and path.stat().st_size <= 1_000_000:
                    fields = _legacy_fields(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError):
                pass
        status = fields.get("home_status")
        items.append({"title": str(task["title"]).strip()[:120], "progress": fields.get("home_progress", "")[:MAX_TEXT],
                      "next": fields.get("home_next", "")[:MAX_TEXT], "status": status if status in LONG_ITEM_STATUSES else "active"})
    return items


class LongItemMixin:
    def long_items(self) -> list[dict[str, Any]]:
        items = sorted(self.all("long_item"), key=lambda item: item["created_at"])
        return [{**item, "next_todo": self.long_next_todo(item["id"], item["next"])} for item in items]

    def create_long_item(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self.put("long_item", {"title": required_text(p.get("title"), "事项名称", 120),
                                      "progress": _text(p.get("progress"), "当前进度"),
                                      "next": _text(p.get("next"), "下一步"), "status": "active"})
        self.event("LongItemCreated", "long_item", item["id"], details={"title": item["title"]})
        return item

    def update_long_item(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("long_item", p)
        if "title" in p:
            item["title"] = required_text(p["title"], "事项名称", 120)
        for field, label in (("progress", "当前进度"), ("next", "下一步")):
            if field in p:
                item[field] = _text(p[field], label)
        if "status" in p:
            if p["status"] not in LONG_ITEM_STATUSES:
                raise ValueError("状态无效")
            item["status"] = p["status"]
        item = self.put("long_item", item)
        fields = [field for field in ("title", "progress", "next", "status") if field in p]
        self.event("LongItemUpdated", "long_item", item["id"], details={"title": item["title"], "fields": fields})
        return item

    def delete_long_item(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("long_item", p)
        self.delete("long_item", item["id"])
        self.event("LongItemDeleted", "long_item", item["id"], details={"title": item["title"]})
        return {"deleted": item["id"], "message": "事项已删除"}

    def migrate_obsidian(self) -> None:
        """Once: the vault path becomes the report root and its homepage items move here."""
        settings = self.get("settings", "settings")
        if not settings or "obsidian_vault" not in settings:
            return
        vault = settings.pop("obsidian_vault") or ""
        if vault and not settings.get("reports_root"):
            settings["reports_root"] = vault
        if vault and Path(vault).is_dir() and not self.all("long_item"):
            for item in legacy_items(Path(vault)):
                self.put("long_item", item)
        self.put("settings", settings)
