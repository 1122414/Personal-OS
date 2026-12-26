"""Shared validation and timestamps for persisted workspace objects."""

import os
import uuid
from datetime import date, datetime
from functools import wraps
from typing import Any


ASK_MARKER = "【需要你回复】"


def strip_ask_marker(text: str) -> tuple[str, bool]:
    """Drop a last line that is only the ask marker; agents may wrap it in Markdown."""
    lines = (text or "").rstrip().splitlines()
    if not lines or lines[-1].strip(" *_`>#-") != ASK_MARKER:
        return text or "", False
    return "\n".join(lines[:-1]).rstrip(), True


def isolated_workspace() -> bool:
    # Keep older test launchers restricted after the desktop products were combined.
    return any(os.environ.get(key) == "1" for key in ("PERSONAL_OS_ISOLATED", "PERSONAL_OS_PREVIEW"))


def stamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def local_day() -> str:
    return date.today().isoformat()


def past_or_today(value: Any) -> str:
    try:
        day = date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError("日期格式必须为 YYYY-MM-DD") from None
    if day > date.today():
        raise ValueError("不能选择未来日期")
    return day.isoformat()


def identifier() -> str:
    return uuid.uuid4().hex


def required_text(value: Any, field: str, limit: int = 500) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} 不能为空")
    text = value.strip()
    if len(text) > limit:
        raise ValueError(f"{field} 过长")
    return text


def synchronized(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return guarded
