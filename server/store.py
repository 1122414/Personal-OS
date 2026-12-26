"""SQLite-backed Personal Work Graph and explicit user actions."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import attachments, channel_health, teams
from .common import ASK_MARKER, strip_ask_marker, stamp, local_day, past_or_today, identifier, required_text, synchronized
from .workspace import WorkspaceMixin, WORKSPACE_KINDS, WORKSPACE_ACTIONS
from .learning import LearningMixin, LEARNING_KINDS, LEARNING_ACTIONS, PRIVATE_KINDS
from .learning_summary import LearningSummaryMixin, SUMMARY_KINDS, SUMMARY_ACTIONS, SUMMARY_PRIVATE
from .recall import RecallMixin, RECALL_KINDS, RECALL_ACTIONS
from .traces import TracesMixin, TRACE_KINDS, TRACE_ACTIONS
from .long_items import LongItemMixin, LONG_ITEM_KINDS, LONG_ITEM_ACTIONS
from .missions import MissionMixin, MISSION_KINDS, MISSION_ACTIONS
from .work_review import ReviewMixin, REVIEW_ACTIONS, review_report
from .partners import PartnerMixin, PARTNER_KINDS, PARTNER_ACTIONS
from .assistant import AssistantMixin, ASSISTANT_KINDS, ASSISTANT_ACTIONS
from .todos import TodoMixin, TODO_KINDS, TODO_ACTIONS, todo_order
from .daily_report import clean_report, draft_text, report_prompt
from .cards import CardsMixin, CARD_KINDS, CARD_ACTIONS
from .feeds import fetch_feed, published_time
from .workbuddy import read_updates, source_root
from .reports import folder_name, module_list, report_index, report_overview
from .runtime import RUNTIMES, can_resume, command_stamp, discover_models, kimi_storage_error, login_failure, model_choice, opus_mismatch, resolve_command, stop_process


KINDS = (
    "project", "task", "daily_plan", "daily_log", "decision", "agent_run",
    "artifact", "intelligence_channel", "intelligence_item", "personal_rule",
    "knowledge_proposal", "daily_brief", "settings",
) + MISSION_KINDS + PARTNER_KINDS + TODO_KINDS + LONG_ITEM_KINDS + ASSISTANT_KINDS + CARD_KINDS + WORKSPACE_KINDS + LEARNING_KINDS + SUMMARY_KINDS + RECALL_KINDS + TRACE_KINDS
TASK_STATES = {"Inbox", "Planned", "Running", "Review", "Done", "Blocked"}
TASK_SOURCES = {"Manual", "Morning Brief", "Intelligence", "Project", "Agent Suggestion", "Yesterday Carryover"}
DEFAULT_SETTINGS = {
    "theme_mode": "auto", "manual_theme": "cove", "nickname": "博士",
    "reports_root": "", "motion": "low",
    "workbuddy_root": "", "workbuddy_enabled": False, "workbuddy_since": "",
    "theme_transparency": 8, "daily_reports_folder": "每日AI",
    "repo_scan_root": "~/My-Item",
    **{runtime.setting: "" for runtime in RUNTIMES.values()},
    "multica_profile": "", "multica_agent": "",
    "assistant_model": "", "assistant_session": "", "partner_lead": "qing",
}
THEME_IDS = ("cove", "amber", "lantern")
THEME_LEGACY = {"morning": "cove", "afternoon": "amber", "night": "lantern"}


def migrate_manual_theme(value: Any) -> str:
    mapped = THEME_LEGACY.get(str(value or ""), str(value or "cove"))
    return mapped if mapped in THEME_IDS else "cove"


RUN_LOG_LINES = 40
RUN_LOG_LINE_LIMIT = 300
STATE_EVENTS = 200
AUTO_BACKUPS = 7
AGENT_RULE = f"完成后简要说明改了什么、怎么验证的。需要用户决定才能继续时直接提问，不要猜，并在回复最后单独一行写{ASK_MARKER}。"
FOLLOW_UP_TAIL = "继续在同一工作目录内完成。" + AGENT_RULE


class Store(MissionMixin, ReviewMixin, PartnerMixin, TodoMixin, CardsMixin, WorkspaceMixin, LearningMixin, LearningSummaryMixin, RecallMixin, TracesMixin, LongItemMixin, AssistantMixin):
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._atomic_depth = 0
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS objects (
              kind TEXT NOT NULL, id TEXT NOT NULL PRIMARY KEY,
              data TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS objects_kind ON objects(kind);
            CREATE TABLE IF NOT EXISTS activity (
              id TEXT PRIMARY KEY, type TEXT NOT NULL, subject_kind TEXT,
              subject_id TEXT, project_id TEXT, details TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS activity_time ON activity(created_at);
        """)
        self.init_workspace()
        if not self.get("settings", "settings"):
            self.put("settings", {"id": "settings", **DEFAULT_SETTINGS})
        self._processes: dict[str, subprocess.Popen] = {}
        self._cursor_login = None
        self._run_logs: dict[str, list[str]] = {}
        self.channel_checks = {}
        self._log_flushed: dict[str, float] = {}
        self._run_transcripts: dict[str, list[dict[str, str]]] = {}
        self._flush_timers: dict[str, threading.Timer] = {}
        self._workers: dict[str, threading.Thread] = {}
        self._card_jobs: set[str] = set()
        self._stopping = False
        self.command_bridge = None
        self.partner_bridge = None
        self._active_jobs = 0
        self._sync_lock = threading.Lock()
        self._trace_lock = threading.Lock()
        self.init_assistant()
        self.init_partners()
        self._recover_interrupted_runs()
        self.init_missions()
        self.migrate_obsidian()
        self.split_todos()
        self.mark_topic_uploads()
        self.init_learning()
        self.init_summaries()

    def close(self) -> None:
        with self.lock:
            self._stopping = True
            if self._cursor_login and self._cursor_login.poll() is None:
                stop_process(self._cursor_login, signal.SIGKILL)
            if self.command_bridge:
                self.command_bridge.close()
            if self.partner_bridge:
                self.partner_bridge.close()
            for timer in self._flush_timers.values():
                timer.cancel()
            self._flush_timers.clear()
            self.stop_missions()
            self.stop_partners()
            self.stop_assistant()
            self.stop_learning()
            self.stop_summaries()
            for run in self.all("agent_run"):
                if run.get("status") != "Running":
                    continue
                process = self._processes.get(run["id"])
                if self._resumable(run):
                    if process:
                        process.detach()
                    continue
                if process and process.poll() is None:
                    stop_process(process)
                run["status"] = "Interrupted"
                run["error"] = "客户端已关闭，执行中断。请检查工作目录后重试。"
                run["finished_at"] = stamp()
                self.put("agent_run", run)
                task = self.get("task", run["task_id"])
                if task and task["status"] == "Running":
                    task["status"] = "Blocked"
                    self.put("task", task)
                self.event("AgentRunInterrupted", "agent_run", run["id"], task.get("project_id") if task else None)
            workers = list(self._workers.values())
        for worker in workers:
            worker.join(timeout=5)
        with self.lock:
            processes = list(self._processes.values())
        for process in processes:
            if process.poll() is None:
                stop_process(process, signal.SIGKILL)
        for worker in workers:
            if worker.is_alive():
                worker.join(timeout=5)
        with self.lock:
            self.db.close()

    @contextmanager
    def atomic(self):
        """Group local object and activity writes. Never wait on a model inside."""
        with self.lock:
            name = f"pos_{self._atomic_depth}"
            self.db.execute(f"SAVEPOINT {name}")
            self._atomic_depth += 1
            try:
                yield
            except BaseException:
                self.db.execute(f"ROLLBACK TO {name}")
                raise
            finally:
                self._atomic_depth -= 1
                self.db.execute(f"RELEASE {name}")

    @synchronized
    def get(self, kind: str, object_id: str) -> dict[str, Any] | None:
        if kind not in KINDS:
            raise ValueError("未知对象类型")
        row = self.db.execute(
            "SELECT data FROM objects WHERE kind=? AND id=?", (kind, object_id)
        ).fetchone()
        return json.loads(row["data"]) if row else None

    @synchronized
    def all(self, kind: str) -> list[dict[str, Any]]:
        if kind not in KINDS:
            raise ValueError("未知对象类型")
        rows = self.db.execute(
            "SELECT data FROM objects WHERE kind=? ORDER BY created_at DESC", (kind,)
        ).fetchall()
        return [json.loads(row["data"]) for row in rows]

    @synchronized
    def put(self, kind: str, value: dict[str, Any]) -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError("未知对象类型")
        object_id = value.get("id") or identifier()
        now = stamp()
        previous = self.get(kind, object_id)
        item = {**value, "id": object_id, "created_at": previous.get("created_at", now) if previous else now, "updated_at": now}
        self.db.execute(
            "INSERT INTO objects(kind,id,data,created_at,updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
            (kind, object_id, json.dumps(item, ensure_ascii=False), item["created_at"], now),
        )
        if not self._atomic_depth:
            self.db.commit()
        return item

    @synchronized
    def delete(self, kind: str, object_id: str) -> None:
        self.db.execute("DELETE FROM objects WHERE kind=? AND id=?", (kind, object_id))
        if not self._atomic_depth:
            self.db.commit()

    @synchronized
    def event(self, event_type: str, subject_kind: str | None = None,
              subject_id: str | None = None, project_id: str | None = None,
              details: dict[str, Any] | None = None) -> None:
        self.db.execute(
            "INSERT INTO activity VALUES(?,?,?,?,?,?,?)",
            (identifier(), event_type, subject_kind, subject_id, project_id,
             json.dumps(details or {}, ensure_ascii=False), stamp()),
        )
        if not self._atomic_depth:
            self.db.commit()

    @synchronized
    def events(self, day: str | None = None, limit: int = 1000) -> list[dict[str, Any]]:
        if day:
            rows = self.db.execute(
                "SELECT * FROM activity WHERE substr(created_at,1,10)=? ORDER BY created_at DESC", (day,)
            ).fetchall()
        else:
            rows = self.db.execute("SELECT * FROM activity ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [{**dict(row), "details": json.loads(row["details"])} for row in rows]

    def state(self, *, include_reports: bool = True) -> dict[str, Any]:
        with self.lock:
            result = {
                **{kind + "s": self.all(kind) for kind in KINDS if kind not in {"settings", "idea_review", "trace_sync", "intelligence_item", "mission_base", "mission_receipt", *PARTNER_KINDS, *ASSISTANT_KINDS} | PRIVATE_KINDS | SUMMARY_PRIVATE},
                "settings": self._public_settings(),
                "events": self.events(limit=STATE_EVENTS),
                "today": local_day(),
                "brief": self.brief(),
                "today_todos": self.today_todos(),
            }
            result["runtime"] = self.runtime_status(result["settings"])
            if self.command_bridge:
                result["command_bridge"] = self.command_bridge.view()
            if self.partner_bridge:
                result["partner_bridge"] = self.partner_bridge.view()
            partner_turns = self.all("partner_turn")
            for agent in result["runtime"]["agents"]:
                agent.update(channel_health.snapshot(agent["id"], agent["stamp"], result["agent_runs"],
                             partner_turns, self.channel_checks, result.get("partner_bridge", {})))
                if self.partner_bridge and agent["id"] == "cursor":
                    agent["can_login"] = bool(channel_health.cursor_login_path(agent["stamp"]))
            result["runtime"]["teams"] = teams.scope_status(result["settings"], result["projects"])
            result["work_review"] = review_report(result["missions"], result["runtime"]["agents"],
                                                  result["settings"], result["today"], result["agent_runs"])
            result["history_dates"] = self.history_dates()
            result["daily_logs"] = [self.log_view(log) for log in result["daily_logs"]]
            result["projects"] = [{**project, "pulse_stale": self.pulse_stale(project)} for project in result["projects"]]
            result["agent_runs"] = [{k: v for k, v in run.items() if k != "before_snapshot"} for run in result["agent_runs"]]
            result["backups"] = self.backups()
            result["personal_states"] = [self.personal_state_view(item) for item in result["personal_states"]]
            result["weekly_review"] = self.weekly_review_view()
            result["long_items"] = self.long_items()
            result["assistant"] = self.assistant_view()
            result["trace_sync"] = {k: v for k, v in self._trace_state().items() if k != "files"}
            summaries = {item["topic_id"]: item for item in self.all("learning_summary")}
            result["learning_topics"] = [{**topic, "brief": summaries.get(topic["id"], {}).get("sections", {}).get("brief", {}).get("body", ""),
                                          "summary_at": summaries.get(topic["id"], {}).get("generated_at")}
                                         for topic in result["learning_topics"]]
        # A directory can wait indefinitely for macOS consent. It must not hold the database lock.
        result["daily_reports"] = (report_index if include_reports else report_overview)(result["settings"])
        return result

    def source_page(self, scope: str, channel: str, page: int) -> dict[str, Any]:
        """Read one local collection only on demand. Keep imported transcripts out of state()."""
        if scope not in ("notes", "workbuddy") or len(channel) > 200 or not 0 <= page <= 100000:
            raise ValueError("资料范围无效")
        size = 25
        with self.lock:
            rows = self.db.execute("""
                SELECT data FROM objects
                WHERE kind = 'intelligence_item'
                  AND COALESCE(json_extract(data, '$.feedback'), '') != 'ignore'
                  AND (COALESCE(json_extract(data, '$.source_kind'), '') = 'workbuddy') = ?
                  AND (? = '' OR json_extract(data, '$.channel_id') = ?)
                ORDER BY julianday(COALESCE(NULLIF(json_extract(data, '$.source_updated_at'), ''),
                                            NULLIF(json_extract(data, '$.published_at'), ''), created_at)) DESC, id
                LIMIT ? OFFSET ?
            """, (scope == "workbuddy", channel, channel, size + 1, page * size)).fetchall()
        return {"items": [json.loads(row["data"]) for row in rows[:size]], "more": len(rows) > size}

    def intelligence_items(self) -> list[dict[str, Any]]:
        def source_time(item):
            value = item.get("source_updated_at") or item.get("published_at") or item["created_at"]
            try:
                return datetime.fromisoformat(value).timestamp()
            except (ValueError, TypeError, OverflowError):
                return 0
        return sorted(self.all("intelligence_item"), key=source_time, reverse=True)

    @synchronized
    def history_dates(self) -> list[str]:
        days = {row[0] for row in self.db.execute("SELECT DISTINCT substr(created_at,1,10) FROM activity")}
        days.update(log["date"] for log in self.all("daily_log"))
        return sorted(days | {local_day()}, reverse=True)

    @synchronized
    def history(self, day: str) -> dict[str, Any]:
        day = past_or_today(day)
        log = next((x for x in self.all("daily_log") if x["date"] == day), None)
        return {"date": day, "events": self.events(day), "log": self.log_view(log) if log else None}

    def log_events(self, day: str) -> list[dict[str, Any]]:
        return [event for event in self.events(day) if event["type"].startswith(
            ("Task", "Todo", "Agent", "Artifact", "Decision", "DailyPlan", "ExternalRecord", "Trace"))]

    def log_view(self, log: dict[str, Any]) -> dict[str, Any]:
        known = set(log.get("source_event_ids", []))
        stale = any(event["id"] not in known for event in self.log_events(log["date"]))
        return {**log, "stale": stale, "latest_source_event_ids": [e["id"] for e in self.log_events(log["date"])]}

    @synchronized
    def pulse_stale(self, project: dict[str, Any]) -> bool:
        generated = project.get("pulse_generated_at")
        if not generated:
            return True
        latest = self.db.execute(
            "SELECT max(created_at) FROM activity WHERE project_id=? AND type NOT IN ('ProjectPulseGenerated','ProjectPulseFailed')",
            (project["id"],),
        ).fetchone()[0]
        return bool(latest and latest > generated)

    def _open_todos(self) -> list[dict[str, Any]]:
        return [t for t in self.all("todo") if not t.get("done_at") and not t.get("archived_at")]

    def brief(self) -> list[dict[str, Any]]:
        generated = next((x for x in self.all("daily_brief") if x["date"] == local_day()), None)
        if not generated:
            return []
        valid = {t["id"]: t for t in self._open_todos()}
        return [{**item, "title": valid[item["todo_id"]]["title"]} for item in generated["priorities"] if item.get("todo_id") in valid]

    def action(self, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("请求内容必须是对象")
        dispatch = {
                "create_project": self.create_project,
                "update_project": self.update_project,
                "create_task": self.create_task,
                "update_task": self.update_task,
                "archive_task": self.archive_task,
                "reopen_task": self.reopen_task,
                "create_backup": self.create_backup,
                "restore_backup": self.restore_backup,
                "export_data": self.export_data,
                "sync_workbuddy": self.sync_workbuddy,
                "propose_intelligence_knowledge": self.propose_intelligence_knowledge,
                "create_decision": self.create_decision,
                "update_decision": self.update_decision,
                "draft_log": self.draft_log,
                "update_log": self.update_log,
                "confirm_log": self.confirm_log,
                "create_channel": self.create_channel,
                "update_channel": self.update_channel,
                "create_intelligence": self.create_intelligence,
                "feedback_intelligence": self.feedback_intelligence,
                "create_rule": self.create_rule,
                "update_rule": self.update_rule,
                "delete_rule": self.delete_rule,
                "save_settings": self.save_settings,
                "save_desk_view": self.save_desk_view,
                "configure_commands": self.configure_commands,
                "configure_native": self.configure_native,
                "check_agent_login": self.check_agent_login,
                "login_cursor": self.login_cursor,
                "propose_knowledge": self.propose_knowledge,
                "approve_knowledge": self.approve_knowledge,
                "start_agent": self.start_agent,
                "cancel_agent": self.cancel_agent,
                "review_agent": self.review_agent,
                "send_agent_message": self.send_agent_message,
                "generate_brief": self.generate_brief,
                "refresh_channel": self.refresh_channel,
                "research_intelligence": self.research_intelligence,
                "generate_project_pulse": self.generate_project_pulse,
                "summarize_log": self.summarize_log,
        }
        dispatch.update({operation: getattr(self, operation) for operation in (*MISSION_ACTIONS, *PARTNER_ACTIONS, *REVIEW_ACTIONS, *WORKSPACE_ACTIONS, *LEARNING_ACTIONS, *SUMMARY_ACTIONS, *RECALL_ACTIONS, *TRACE_ACTIONS, *LONG_ITEM_ACTIONS, *ASSISTANT_ACTIONS, *TODO_ACTIONS, *CARD_ACTIONS)})
        if name not in dispatch:
            raise ValueError("未知操作")
        if "attachments" in payload:
            if name not in attachments.FILE_ACTIONS:
                raise ValueError("当前操作不接收附件")
            # Decode documents before acquiring the store lock. Workers only see committed inputs.
            payload = {**payload, "attachments": attachments.decode_files(payload["attachments"])}
        if name in ("check_agent_login", "login_cursor", "inspect_model_list", "refresh_channel", "generate_brief", "generate_project_pulse", "summarize_log", "sync_workbuddy", "generate_cards", *TRACE_ACTIONS):
            with self.lock:
                self._active_jobs += 1
            try:
                return dispatch[name](payload)
            finally:
                with self.lock:
                    self._active_jobs -= 1
        with self.atomic() if payload.get("attachments") or name == "chat_partner" else self.lock:
            if name in ("update_task", "archive_task", "reopen_task", "review_agent", "cancel_agent"):
                kind = "agent_run" if name == "cancel_agent" else "task"
                key = payload.get("task_id" if name == "review_agent" else "id")
                if isinstance(key, str) and (self.get(kind, key) or {}).get("mission_id"):
                    raise ValueError("请在工作台的目标中操作这个会话")
            return dispatch[name](payload)

    def create_project(self, p: dict[str, Any]) -> dict[str, Any]:
        workspace = (p.get("workspace_path") or "").strip()
        if p.get("empty_start") is True and workspace:
            raise ValueError("空白项目不能同时指定工作目录")
        item = self.put("project", {
            "name": required_text(p.get("name"), "项目名称", 120),
            "description": (p.get("description") or "").strip()[:2000],
            "status": "Active", "stage": (p.get("stage") or "规划中").strip()[:120],
            "pulse": "", "workspace_path": workspace,
            **({"empty_start": True} if p.get("empty_start") is True else {}),
        })
        self.event("ProjectCreated", "project", item["id"], item["id"], {"name": item["name"]})
        return item

    def update_project(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("project", p)
        previous_path = item.get("workspace_path")
        for field in ("name", "description", "status", "stage", "pulse", "workspace_path"):
            if field in p:
                item[field] = str(p[field]).strip()
        if previous_path != item.get("workspace_path"):
            item.pop("dispatch_profile", None)
            item.pop("empty_start", None)
        if item["status"] not in ("Active", "Paused", "Completed"):
            raise ValueError("项目状态无效")
        item["name"] = required_text(item["name"], "项目名称", 120)
        if "pulse" in p:
            item["pulse_manual"] = True
            item["pulse_generated_at"] = stamp()
        item = self.put("project", item)
        self.event("ProjectUpdated", "project", item["id"], item["id"], {"name": item["name"]})
        return item

    def _agent_project(self, project_id: Any) -> str:
        project = self.get("project", project_id or "")
        if not project:
            raise ValueError("请选择 Agent 工作的项目")
        workspace = project.get("workspace_path") or ""
        if not workspace or not Path(workspace).is_dir():
            raise ValueError(f"项目「{project['name']}」没有有效的本地工作目录，请先在项目中填写")
        return project["id"]

    def create_task(self, p: dict[str, Any]) -> dict[str, Any]:
        project_id = self._agent_project(p.get("project_id"))
        if not p.get("runtime"):
            raise ValueError("请选择执行通道")
        source = p.get("source") or "Manual"
        if source not in TASK_SOURCES:
            raise ValueError("任务来源无效")
        intelligence_id = p.get("intelligence_id") or None
        if intelligence_id and not self.get("intelligence_item", intelligence_id):
            raise ValueError("来源资料不存在")
        record = self.get("record", p.get("record_id") or "") if p.get("record_id") else None
        if p.get("record_id") and not record:
            raise ValueError("来源记录不存在")
        runtime = self._task_runtime(p["runtime"])
        item = self.put("task", {
            "title": required_text(p.get("title"), "任务标题", 200),
            "description": (p.get("description") or "").strip()[:10000],
            "status": "Inbox", "project_id": project_id, "source": source,
            "executor_type": "agent", "runtime": runtime, "agent_id": RUNTIMES[runtime].label,
            **model_choice(RUNTIMES[runtime], p.get("model"), p.get("effort")),
            "result": "", "review_status": None, "created_by": "user",
            "intelligence_id": intelligence_id, "record_id": record["id"] if record else None,
        })
        if record:
            record["task_id"] = item["id"]
            self.put("record", record)
        self.event("TaskCreated", "task", item["id"], project_id, {"title": item["title"], "source": source})
        if intelligence_id:
            intel = self.get("intelligence_item", intelligence_id)
            self.put("intelligence_item", {**intel, "feedback": "deep_research"})
            self.event("IntelligenceResearchRequested", "intelligence_item", intelligence_id, intel.get("project_id"), {"task_id": item["id"]})
        return item

    def update_task(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("task", p)
        running = item["status"] in ("Running", "Review")
        if running and any(field in p and p[field] != item.get(field) for field in ("project_id", "runtime")):
            raise ValueError("执行中或待审核的任务不能更换项目或通道")
        if "title" in p:
            item["title"] = required_text(p["title"], "任务标题", 200)
        if "description" in p:
            item["description"] = (p["description"] or "").strip()[:10000]
        if "project_id" in p:
            item["project_id"] = self._agent_project(p["project_id"])
        if any(k in p for k in ("runtime", "model", "effort")):
            runtime = RUNTIMES[self._task_runtime(p.get("runtime", item.get("runtime")))]
            choice = self._task_choice(runtime, item, p)
            item.pop("effort", None)
            item.update(runtime=runtime.id, agent_id=runtime.label, **choice)
        item = self.put("task", item)
        self.event("TaskUpdated", "task", item["id"], item.get("project_id"), {"title": item["title"]})
        return item

    def archive_task(self, p: dict[str, Any]) -> dict[str, Any]:
        task = self._existing("task", p)
        if task["status"] in ("Running", "Review"):
            raise ValueError("请先停止执行或处理审核")
        task["archived_at"] = None if p.get("restore") else stamp()
        task = self.put("task", task)
        self.event("TaskRestored" if p.get("restore") else "TaskArchived", "task", task["id"], task.get("project_id"), {"title": task["title"]})
        return task

    def reopen_task(self, p: dict[str, Any]) -> dict[str, Any]:
        task = self._existing("task", p)
        if task["status"] not in ("Done", "Blocked"):
            raise ValueError("只能重新打开已完成或阻塞任务")
        task.update(status="Inbox", planned_date=None, archived_at=None, review_status=None)
        task.pop("completed_at", None)
        task = self.put("task", task)
        self.event("TaskReopened", "task", task["id"], task.get("project_id"), {"title": task["title"]})
        return task

    def backups(self) -> list[dict[str, str]]:
        return [{"id": path.name, "size": path.stat().st_size} for path in sorted((self.path.parent / "backups").glob("backup-*.sqlite3"), reverse=True) if not path.is_symlink()]

    def export_data(self, p: dict[str, Any]) -> dict[str, Any]:
        folder = self.path.parent / "exports"
        folder.mkdir(exist_ok=True)
        if folder.is_symlink():
            raise ValueError("导出目录不能是符号链接")
        destination = folder / f"personal-os-{identifier()}.json"
        objects = {kind: self.all(kind) for kind in KINDS if kind not in (*PARTNER_KINDS, "mission_base", "mission_receipt")}
        objects["agent_run"] = [{k: v for k, v in run.items() if k != "before_snapshot"} for run in objects["agent_run"]]
        events = [dict(row) for row in self.db.execute("SELECT * FROM activity ORDER BY created_at")]
        for event in events:
            event["details"] = json.loads(event["details"])
        with destination.open("x", encoding="utf-8") as stream:
            json.dump({"version": 2, "objects": objects, "events": events, "attachments": self.export_blobs()}, stream, ensure_ascii=False, indent=2)
        destination.chmod(0o600)
        return {"path": str(destination), "message": "JSON 导出已保存到本机"}

    def _write_backup(self, suffix: str) -> Path:
        folder = self.path.parent / "backups"
        folder.mkdir(exist_ok=True)
        if folder.is_symlink():
            raise ValueError("备份目录不能是符号链接")
        destination = folder / f"backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{suffix}.sqlite3"
        with closing(sqlite3.connect(destination)) as target:
            self.db.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
        destination.chmod(0o600)
        return destination

    def create_backup(self, p: dict[str, Any]) -> dict[str, Any]:
        destination = self._write_backup(identifier()[:8])
        return {"id": destination.name, "path": str(destination), "message": "本地备份已创建"}

    @synchronized
    def daily_backup(self) -> str | None:
        """Once a day unless a backup was already made today; keeps the newest automatic copies, never deletes manual ones."""
        if any(item["id"].startswith(f"backup-{datetime.now().strftime('%Y%m%d')}-") for item in self.backups()):
            return None
        created = self._write_backup("auto").name
        for old in [item["id"] for item in self.backups() if item["id"].endswith("-auto.sqlite3")][AUTO_BACKUPS:]:
            (self.path.parent / "backups" / old).unlink(missing_ok=True)
        return created

    def restore_backup(self, p: dict[str, Any]) -> dict[str, Any]:
        if self._workers or self._active_jobs:
            raise ValueError("请等待执行、同步或 AI 生成结束后再恢复")
        name = p.get("id", "")
        if not isinstance(name, str) or not re.fullmatch(r"backup-\d{8}-\d{6}-(?:[a-f0-9]{8}|auto)\.sqlite3", name):
            raise ValueError("备份名称无效")
        folder = self.path.parent / "backups"
        source = folder / name
        if folder.is_symlink() or source.is_symlink() or not source.is_file():
            raise ValueError("备份不存在或路径无效")
        try:
            with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
                if original.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("备份完整性检查失败")
                for kind, object_id, raw in original.execute("SELECT kind,id,data FROM objects"):
                    item = json.loads(raw)
                    if kind not in KINDS or not isinstance(item, dict) or item.get("id") != object_id:
                        raise ValueError("备份对象格式不兼容")
                original.execute("SELECT id,type,details,created_at FROM activity LIMIT 1")
                if not original.execute("SELECT 1 FROM objects WHERE kind='settings' AND id='settings'").fetchone():
                    raise ValueError("备份缺少设置")
                previous = self.create_backup({})
                if self.command_bridge:
                    self.command_bridge.close()
                if self.partner_bridge:
                    self.partner_bridge.close()
                original.backup(self.db)
        except (sqlite3.DatabaseError, json.JSONDecodeError) as exc:
            raise ValueError("备份格式不可读取，未恢复") from exc
        self.init_workspace()
        self.init_partners()
        self._recover_interrupted_runs()
        self.init_missions()
        self.migrate_obsidian()
        self.split_todos()
        self.init_learning()
        self.init_summaries()
        self.event("BackupRestored", details={"backup": name, "previous": previous["id"]})
        return {"message": "已恢复；恢复前数据另存为备份", "previous_backup": previous["id"]}

    def create_decision(self, p: dict[str, Any]) -> dict[str, Any]:
        project_id = p.get("project_id") or None
        if project_id and not self.get("project", project_id):
            raise ValueError("项目不存在")
        item = self.put("decision", {
            "title": required_text(p.get("title"), "决策标题", 200),
            "content": required_text(p.get("content") or p.get("title"), "决策内容", 5000),
            "reason": (p.get("reason") or "").strip()[:2000],
            "project_id": project_id, "task_id": p.get("task_id") or None,
            "status": "Active", "decided_at": stamp(),
        })
        self.event("DecisionCreated", "decision", item["id"], project_id, {"title": item["title"]})
        return item

    def update_decision(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("decision", p)
        for field in ("title", "content", "reason", "status"):
            if field in p:
                item[field] = str(p[field]).strip()
        if item["status"] not in ("Active", "Superseded", "Archived"):
            raise ValueError("决策状态无效")
        item = self.put("decision", item)
        self.event("DecisionUpdated", "decision", item["id"], item.get("project_id"), {"title": item["title"], "status": item["status"]})
        return item

    def draft_log(self, p: dict[str, Any]) -> dict[str, Any]:
        day = past_or_today(p.get("date") or local_day())
        log = next((x for x in self.all("daily_log") if x["date"] == day), None)
        if log and log.get("confirmed_at"):
            raise ValueError("日报已经确认")
        if log and not p.get("regenerate"):
            return log
        events = self.log_events(day)
        summary = draft_text(self._report_facts(day))
        revisions = list(log.get("revisions", [])) if log else []
        if log:
            revisions.append({"summary": log["summary"], "saved_at": stamp()})
        item = self.put("daily_log", {"id": log["id"] if log else identifier(), "date": day, "summary": summary, "source_event_ids": [e["id"] for e in events], "confirmed_at": None, "revisions": revisions})
        self.event("DailyLogDrafted", "daily_log", item["id"], details={"date": day})
        return item

    def _report_facts(self, day: str) -> dict[str, Any]:
        events = self.log_events(day)
        reopened = {e["subject_id"] for e in events if e["type"] == "TodoReopened"}
        done = []
        for e in reversed(events):
            if e["type"] == "TaskCompleted":
                done.append(e["details"].get("title", "任务"))
            elif e["type"] == "TodoCompleted":
                todo = self.get("todo", e["subject_id"] or "")
                if e["subject_id"] not in reopened or (todo and (todo.get("done_at") or "")[:10] == day):
                    done.append(e["details"].get("title", "待办"))
        traces: dict[str, dict[str, list[str]]] = {}
        for e in reversed(events):
            if e["type"] in ("TraceCommit", "TraceSession"):
                trace = traces.setdefault(e["details"].get("project") or "未关联项目", {"commits": [], "sessions": []})
                if e["type"] == "TraceCommit":
                    trace["commits"].append(e["details"].get("title", ""))
                else:
                    trace["sessions"].append(f"{e['details'].get('label', '会话')}：{e['details'].get('title', '')}")
        for trace in traces.values():
            trace["commits"] = list(dict.fromkeys(trace["commits"]))[:20]
            trace["sessions"] = list(dict.fromkeys(trace["sessions"]))[:20]
        planned = self.todos_for_day(day)
        brief = lambda t: {"title": t["title"], "priority": t.get("priority", "medium"), "carried_days": t.get("carried_days", 0)}
        current = day == local_day()
        return {
            "done": list(dict.fromkeys(done)),
            "decisions": [e["details"].get("title", "决策") for e in reversed(events) if e["type"] == "DecisionCreated"],
            "artifacts": [e["details"].get("name", "产物") for e in reversed(events) if e["type"] == "ArtifactCreated"],
            "unfinished": [brief(t) for t in planned if not t.get("done_at") or t["done_at"][:10] > day],
            "blocked": list(dict.fromkeys(e["details"].get("title", "执行异常，请核对任务") for e in events if e["type"] in ("AgentRunFailed", "AgentRunCanceled", "AgentRunInterrupted"))),
            "traces": traces,
            "external": list(dict.fromkeys(e["details"].get("title", "外部资料") for e in reversed(events) if e["type"] in ("ExternalRecordImported", "ExternalRecordUpdated"))),
            "pool_high": [brief(t) for t in sorted(self._open_todos(), key=todo_order) if current and t.get("priority") == "high" and not t.get("planned_date")],
            "agent_tasks": [{"title": t["title"], "status": t["status"]} for t in self.all("task") if current and t["status"] in ("Review", "Blocked") and not t.get("archived_at")],
            "cards_reviewed": sum(1 for e in self.events(day) if e["type"] == "LearningCardReviewed"),
        }

    def update_log(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("daily_log", p)
        if item.get("confirmed_at"):
            raise ValueError("日报已封存")
        item["summary"] = required_text(p.get("summary"), "日报内容", 20000)
        if self.log_view(item)["stale"]:
            if not p.get("acknowledge_events") or set(p.get("source_event_ids", [])) != {e["id"] for e in self.log_events(item["date"])}:
                raise ValueError("存在新增事件，请核对最新事件后勾选确认")
            item["source_event_ids"] = [e["id"] for e in self.log_events(item["date"])]
        item = self.put("daily_log", item)
        self.event("DailyLogEdited", "daily_log", item["id"], details={"date": item["date"]})
        return item

    def confirm_log(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("daily_log", p)
        if item.get("confirmed_at"):
            raise ValueError("日报已确认")
        if self.log_view(item)["stale"]:
            raise ValueError("日报有新增事件，请更新草稿或核对修改后再结束今天")
        item["confirmed_at"] = stamp()
        item = self.put("daily_log", item)
        self.event("DailyLogConfirmed", "daily_log", item["id"], details={"date": item["date"]})
        return item

    def create_channel(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self.put("intelligence_channel", {
            "name": required_text(p.get("name"), "频道名称", 80),
            "boundary": (p.get("boundary") or "").strip()[:2000],
            "sources": (p.get("sources") or "").strip()[:2000],
            "filter_rule": (p.get("filter_rule") or "").strip()[:2000],
            "daily_limit": max(1, min(50, int(p.get("daily_limit") or 8))),
        })
        self.event("IntelligenceChannelCreated", "intelligence_channel", item["id"], details={"name": item["name"]})
        return item

    def update_channel(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("intelligence_channel", p)
        for field in ("name", "boundary", "sources", "filter_rule"):
            if field in p:
                item[field] = str(p[field]).strip()
        if "daily_limit" in p:
            item["daily_limit"] = max(1, min(50, int(p["daily_limit"])))
        item["name"] = required_text(item["name"], "频道名称", 80)
        item = self.put("intelligence_channel", item)
        self.event("IntelligenceChannelUpdated", "intelligence_channel", item["id"], details={"name": item["name"]})
        return item

    def create_intelligence(self, p: dict[str, Any]) -> dict[str, Any]:
        channel = self.get("intelligence_channel", p.get("channel_id") or "")
        if not channel:
            raise ValueError("频道不存在")
        item = self.put("intelligence_item", {
            "title": required_text(p.get("title"), "标题", 300),
            "source": required_text(p.get("source"), "来源", 200),
            "url": (p.get("url") or "").strip()[:2000],
            "summary": (p.get("summary") or "").strip()[:5000],
            "why_recommended": required_text(p.get("why_recommended"), "推荐原因", 1000),
            "channel_id": channel["id"], "project_id": p.get("project_id") or None,
            "published_at": p["published_at"] if "published_at" in p else stamp(),
            "fetched_at": stamp(),
            "feedback": "unread",
        })
        self.event("IntelligenceItemAdded", "intelligence_item", item["id"], item.get("project_id"), {"title": item["title"]})
        return item

    def feedback_intelligence(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("intelligence_item", p)
        if p.get("feedback") not in ("read", "ignore", "save", "deep_research"):
            raise ValueError("反馈操作无效")
        item["feedback"] = p["feedback"]
        item = self.put("intelligence_item", item)
        self.event("IntelligenceFeedback", "intelligence_item", item["id"], item.get("project_id"), {"feedback": item["feedback"]})
        return item

    def research_intelligence(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self.get("intelligence_item", p.get("id") or "")
        if not item:
            raise ValueError("情报不存在")
        task = self.create_task({
            "title": f"深入研究：{item['title']}"[:200],
            "description": f"来源：{item['source']}\n{item.get('source_path') or item.get('url') or ''}\n\n研究原因：{item['why_recommended']}\n\n来源摘要：{item.get('summary') or ''}",
            "project_id": p.get("project_id") or item.get("project_id"), "runtime": p.get("runtime"),
            "source": "Intelligence", "intelligence_id": item["id"],
        })
        return task

    def refresh_channel(self, p: dict[str, Any]) -> dict[str, Any]:
        channel = self.get("intelligence_channel", p.get("id") or "")
        if not channel:
            raise ValueError("频道不存在")
        source_urls = [line.strip() for line in channel.get("sources", "").splitlines() if line.strip()]
        if not source_urls:
            raise ValueError("请先为频道设置 RSS/Atom 来源地址，每行一个")
        existing = self.all("intelligence_item")
        known_urls = {item.get("url") for item in existing if item["channel_id"] == channel["id"]}
        today_count = sum(1 for item in existing if item["channel_id"] == channel["id"] and item["created_at"][:10] == local_day())
        remaining = max(0, channel["daily_limit"] - today_count)
        if not remaining:
            return {"added": 0, "errors": [], "reason": "已达到今日频道上限"}
        keywords = [word.casefold() for word in re.split(r"[\s,，、;；/]+", channel.get("boundary") or "") if len(word.strip()) >= 2]
        excluded = [word.casefold() for word in re.split(r"[\n,，、;；]+", channel.get("filter_rule") or "") if word.strip()]
        added, errors = 0, []
        for url in source_urls[:20]:
            if added >= remaining:
                break
            try:
                entries = fetch_feed(url)
            except (ValueError, OSError, TimeoutError) as exc:
                errors.append({"source": url, "error": str(exc)})
                continue
            source_name = Path(url.split("/", 3)[2]).name
            for entry in entries:
                if added >= remaining:
                    break
                if entry["url"] in known_urls:
                    continue
                haystack = (entry["title"] + " " + entry["summary"]).casefold()
                if any(word in haystack for word in excluded):
                    continue
                matched = [word for word in keywords if word in haystack]
                if keywords and not matched:
                    continue
                reason = f"命中 {channel['name']} 频道边界：{', '.join(matched[:3])}" if matched else f"来自你设定的 {channel['name']} 频道来源"
                self.create_intelligence({
                    "title": entry["title"], "source": source_name, "url": entry["url"],
                    "summary": entry["summary"], "why_recommended": reason,
                    "channel_id": channel["id"], "published_at": published_time(entry.get("published", "")),
                })
                known_urls.add(entry["url"])
                added += 1
        channel["last_refresh"] = {"at": stamp(), "added": added, "errors": errors}
        self.put("intelligence_channel", channel)
        self.event("IntelligenceChannelRefreshed", "intelligence_channel", channel["id"], details={"added": added, "sources": len(source_urls), "failed_sources": len(errors)})
        return {"added": added, "errors": errors}

    def create_rule(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self.put("personal_rule", {"text": required_text(p.get("text"), "规则内容", 1000), "category": p.get("category") or "General", "enabled": True})
        self.event("PersonalRuleCreated", "personal_rule", item["id"], details={"text": item["text"]})
        return item

    def update_rule(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("personal_rule", p)
        if "text" in p:
            item["text"] = required_text(p["text"], "规则内容", 1000)
        if "enabled" in p:
            item["enabled"] = bool(p["enabled"])
        item = self.put("personal_rule", item)
        self.event("PersonalRuleUpdated", "personal_rule", item["id"], details={"enabled": item["enabled"]})
        return item

    def delete_rule(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("personal_rule", p)
        self.delete("personal_rule", item["id"])
        self.event("PersonalRuleDeleted", "personal_rule", item["id"])
        return {"deleted": item["id"]}

    def configure_native(self, p):
        if not self.partner_bridge or self._stopping:
            raise ValueError("请在 Mac 工作台设置原生协作")
        return self.partner_bridge.configure(p)

    def configure_commands(self, p: dict[str, Any]) -> dict[str, Any]:
        if not self.command_bridge or self._stopping:
            raise ValueError("请在桌面工作台操作本机指令")
        return self.command_bridge.configure(p)

    def save_desk_view(self, p: dict[str, Any]) -> dict[str, Any]:
        """Persist presentation only. A new WKWebView gets a different localhost origin."""
        ids, active, ratio, themed = p.get("ids"), p.get("active"), p.get("ratio"), p.get("themed")
        if (not isinstance(ids, list) or len(ids) > 2 or not all(isinstance(k, str) for k in ids)
                or len(set(ids)) != len(ids) or (active not in ids if ids else active is not None)
                or type(ratio) is not int or not 32 <= ratio <= 68 or not isinstance(themed, bool)):
            raise ValueError("工作台布局无效")
        for key in ids:
            task = self._existing("task", {"id": key})
            if task.get("archived_at"):
                raise ValueError("会话已归档，请刷新工作台")
        side_width = p.get("side_width", 356)
        side_fold = p.get("side_fold", False)
        if type(side_width) is not int or not 280 <= side_width <= 540 or not isinstance(side_fold, bool):
            raise ValueError("工作台布局无效")
        view = {"ids": ids, "active": active, "ratio": ratio, "themed": themed,
                "side_width": side_width, "side_fold": side_fold}
        settings = self.get("settings", "settings")
        if settings.get("desk_view") != view:
            self.put("settings", {**settings, "desk_view": view})
        return view

    def save_settings(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self.get("settings", "settings") or {"id": "settings", **DEFAULT_SETTINGS}
        previous_scan_root = item.get("repo_scan_root", DEFAULT_SETTINGS["repo_scan_root"])
        for field in ("theme_mode", "manual_theme", "nickname", "reports_root", "motion", "workbuddy_root", "workbuddy_since", "repo_scan_root"):
            if field in p:
                item[field] = str(p[field]).strip()
        for runtime in RUNTIMES.values():
            if runtime.setting in p:
                value = str(p[runtime.setting] or "").strip()
                if value and not resolve_command(value):
                    raise ValueError(f"找不到 {runtime.label} 命令：{value}")
                item[runtime.setting] = value
        if item.get("glm_command") and "glm_command" in p and not RUNTIMES["glm"].command_path(item):
            raise ValueError("请选择独立的 GLM 启动器绝对路径，不能直接使用默认 Claude 命令")
        if "model_default" in p:
            preference = p["model_default"]
            key = preference.get("runtime") if isinstance(preference, dict) else None
            runtime = RUNTIMES.get(key) if isinstance(key, str) else None
            if not runtime or runtime.remote or not runtime.model_flag:
                raise ValueError("请选择可指定模型的本机通道")
            choice = model_choice(runtime, preference.get("model"), preference.get("effort"))
            defaults = dict(item.get("model_defaults", {}))
            if choice["model"] or choice.get("effort"):
                defaults[key] = choice
            else:
                defaults.pop(key, None)
            item["model_defaults"] = defaults
        for field in ("multica_profile", "multica_agent"):
            if field in p:
                item[field] = str(p[field] or "").strip()[:100]
        if not re.fullmatch(r"[A-Za-z0-9_.-]*", item.get("multica_profile", "")):
            raise ValueError("Multica 配置档名称只能包含字母、数字、点、下划线和连字符")
        if item.get("repo_scan_root", previous_scan_root) != previous_scan_root and not Path(item["repo_scan_root"] or "~/My-Item").expanduser().is_dir():
            raise ValueError("仓库扫描目录不存在")
        raw_theme = str(item.get("manual_theme") or "")
        mapped_theme = THEME_LEGACY.get(raw_theme, raw_theme)
        if item["theme_mode"] not in ("auto", "manual") or mapped_theme not in THEME_IDS:
            raise ValueError("主题设置无效")
        item["manual_theme"] = mapped_theme
        item["nickname"] = item["nickname"][:50]
        if item.get("reports_root") and not Path(item["reports_root"]).expanduser().is_dir():
            raise ValueError("日报根目录不存在")
        if "theme_transparency" in p:
            transparency = p["theme_transparency"]
            if type(transparency) is not int or not 0 <= transparency <= 100:
                raise ValueError("主题透明度必须是 0 到 100 的整数")
            item["theme_transparency"] = transparency
        if "daily_reports_folder" in p:
            item["daily_reports_folder"] = folder_name(p["daily_reports_folder"])
        if "report_modules" in p:
            item["report_modules"] = module_list(p["report_modules"])
        if "workbuddy_enabled" in p:
            if not isinstance(p["workbuddy_enabled"], bool):
                raise ValueError("WorkBuddy 开关必须为布尔值")
            item["workbuddy_enabled"] = p["workbuddy_enabled"]
        if item.get("workbuddy_root"):
            item["workbuddy_root"] = str(source_root(item["workbuddy_root"]))
            item["workbuddy_since"] = past_or_today(item.get("workbuddy_since") or (date.today() - timedelta(days=7)).isoformat())
        elif item.get("workbuddy_enabled"):
            raise ValueError("请先填写 WorkBuddy 数据目录")
        item = self.put("settings", item)
        self.event("SettingsUpdated", "settings", "settings", details={"fields": list(p)})
        return item

    def sync_workbuddy(self, p: dict[str, Any]) -> dict[str, Any]:
        if not self._sync_lock.acquire(blocking=False):
            raise ValueError("WorkBuddy 正在同步，请等待完成")
        try:
            settings = self.get("settings", "settings")
            root = settings.get("workbuddy_root")
            if not root:
                raise ValueError("请先保存 WorkBuddy 数据目录")
            since = settings.get("workbuddy_since") or (date.today() - timedelta(days=7)).isoformat()
            previous = {x["external_id"]: x for x in self.all("intelligence_item") if x.get("source_kind") == "workbuddy" and x.get("source_root") == root}
            result = read_updates(root, since, {sid: item.get("source_fingerprint", "") for sid, item in previous.items()})
            with self.lock:
                if self._stopping:
                    raise ValueError("服务正在关闭，同步未写入")
                current_settings = self.get("settings", "settings")
                if current_settings.get("workbuddy_root") != root or current_settings.get("workbuddy_since") != settings.get("workbuddy_since"):
                    raise ValueError("同步期间配置已改变，请重新同步")
                if not self.get("intelligence_channel", "workbuddy"):
                    self.put("intelligence_channel", {"id": "workbuddy", "name": "WorkBuddy", "boundary": "本地会话与研究资料", "sources": "", "filter_rule": "", "daily_limit": 50, "connector": "workbuddy"})
                added, updated = 0, 0
                for record in result["records"]:
                    record_id = uuid.uuid5(uuid.NAMESPACE_URL, f"personal-os:workbuddy:{root}:{record['external_id']}").hex
                    old = self.get("intelligence_item", record_id)
                    item = self.put("intelligence_item", {
                        **(old or {}), **record,
                        "id": record_id,
                        "source": "WorkBuddy", "source_kind": "workbuddy", "source_root": root,
                        "url": "", "channel_id": "workbuddy", "project_id": old.get("project_id") if old else None,
                        "why_recommended": "来自你连接的 WorkBuddy 本地会话；外部结果需要核对，不自动计为完成。",
                        "fetched_at": stamp(), "feedback": old.get("feedback", "unread") if old else "unread",
                    })
                    added += int(old is None)
                    updated += int(old is not None)
                    self.event("ExternalRecordUpdated" if old else "ExternalRecordImported", "intelligence_item", item["id"], item.get("project_id"), {"title": item["title"], "source": "WorkBuddy", "source_updated_at": item["source_updated_at"]})
                status = {"at": stamp(), "added": added, "updated": updated, "unchanged": result["unchanged"], "checked": result["checked"], "errors": result["errors"][:30], "error_count": len(result["errors"])}
                current_settings["workbuddy_last_sync"] = status
                self.put("settings", current_settings)
                return {**status, "message": f"WorkBuddy 新增 {added} 条，更新 {updated} 条，未变化 {result['unchanged']} 条"}
        finally:
            self._sync_lock.release()

    def propose_intelligence_knowledge(self, p: dict[str, Any]) -> dict[str, Any]:
        source = self._existing("intelligence_item", p)
        pending = next((x for x in self.all("knowledge_proposal") if x.get("intelligence_id") == source["id"] and x["status"] == "Review"), None)
        if pending:
            return pending
        content = source.get("content") or source.get("summary") or source["title"]
        content = f"来源：{source['source']}\n{source.get('source_path') or source.get('url') or ''}\n\n{content}"
        if len(content) > 20000:
            content = content[:19900] + "\n\n[内容较长，草稿已截断；请核对原会话后再批准写入。]"
        item = self.put("knowledge_proposal", {"task_id": None, "intelligence_id": source["id"], "source_title": source["title"], "title": source["title"][:200], "content": content, "status": "Review", "path": None})
        self.event("KnowledgeProposed", "knowledge_proposal", item["id"], source.get("project_id"), {"title": item["title"]})
        return item

    def propose_knowledge(self, p: dict[str, Any]) -> dict[str, Any]:
        task = self.get("task", p.get("task_id") or "")
        if not task:
            raise ValueError("任务不存在")
        item = self.put("knowledge_proposal", {
            "task_id": task["id"], "title": required_text(p.get("title"), "知识标题", 200),
            "content": required_text(p.get("content"), "知识内容", 20000),
            "status": "Review", "path": None,
        })
        self.event("KnowledgeProposed", "knowledge_proposal", item["id"], task.get("project_id"), {"title": item["title"]})
        return item

    def approve_knowledge(self, p: dict[str, Any]) -> dict[str, Any]:
        item = self._existing("knowledge_proposal", p)
        if item["status"] != "Review":
            raise ValueError("这条提案已经处理")
        choice = p.get("choice")
        if choice not in ("write", "keep", "discard"):
            raise ValueError("知识审核选择无效")
        if choice == "write":
            title = required_text(p.get("title") or item["title"], "知识标题", 200)
            content = required_text(p.get("content") or item["content"], "知识内容", 20000)
            safe_name = re.sub(r"[/\\:\x00-\x1f]", "-", title).strip(" .")
            if not safe_name or safe_name in (".", ".."):
                raise ValueError("知识标题不能作为文件名")
            root = self.path.parent.resolve()
            destination = root / "exports" / "knowledge" / f"{safe_name}.md"
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.parent.resolve().is_relative_to(root):
                raise ValueError("知识导出目录必须位于数据目录内")
            try:
                with destination.open("x", encoding="utf-8") as stream:
                    stream.write(f"# {title}\n\n{content}\n")
            except FileExistsError as exc:
                raise ValueError("导出目录中已存在同名文件，请修改标题") from exc
            item["title"], item["content"], item["path"] = title, content, str(destination)
        item["status"] = {"write": "Written", "keep": "KeptInTask", "discard": "Discarded"}[choice]
        item = self.put("knowledge_proposal", item)
        task = self.get("task", item["task_id"])
        self.event("KnowledgeReviewed", "knowledge_proposal", item["id"], task.get("project_id") if task else None, {"choice": choice, "title": item["title"]})
        return item

    def _resumable(self, run: dict[str, Any]) -> bool:
        runtime = RUNTIMES.get(run.get("runtime") or "codex")
        return bool(runtime and runtime.remote and run.get("external_id"))

    def _recover_interrupted_runs(self) -> None:
        for run in self.all("agent_run"):
            executable = self._resumable(run) and RUNTIMES[run["runtime"]].command_path(self._settings())
            if run.get("status") == "Running" and executable:
                worker = threading.Thread(target=self._run_agent, args=(run["id"], "", run.get("before_snapshot", {}), executable),
                                          kwargs={"external_id": run["external_id"]}, daemon=True)
                self._workers[run["id"]] = worker
                worker.start()
            elif run.get("status") == "Running":
                run["status"] = "Interrupted"
                run["error"] = "服务重启，无法确认外部执行结果。请检查工作目录后重试。"
                run["finished_at"] = stamp()
                self.put("agent_run", run)
                self._record_artifacts(run, run.get("before_snapshot", {}), recovered=True)
                task = self.get("task", run["task_id"])
                if task and task["status"] == "Running":
                    task["status"] = "Blocked"
                    self.put("task", task)
                self.event("AgentRunInterrupted", "agent_run", run["id"], task.get("project_id") if task else None)
            elif "before_snapshot" in run and not run.get("evidence_recorded"):
                self._record_artifacts(run, run["before_snapshot"], recovered=True)

    @staticmethod
    def _task_choice(runtime, task, data):
        same = runtime.id == task.get("runtime")
        previous = task.get("model") or ""
        model = data.get("model", previous if same else "")
        level = task.get("effort") if same and model == previous else ""
        return model_choice(runtime, model, data.get("effort", level))

    def start_agent(self, p: dict[str, Any]) -> dict[str, Any]:
        if self._stopping:
            raise ValueError("服务正在关闭")
        task = self.get("task", p.get("task_id") or "")
        if not task:
            raise ValueError("任务不存在")
        if task.get("mission_id"):
            raise ValueError("请从目标内继续会话")
        if task.get("archived_at"):
            raise ValueError("请先取消归档")
        if task["status"] not in ("Inbox", "Planned", "Blocked", "Review"):
            raise ValueError("当前任务不能启动 Agent")
        runtime = RUNTIMES[self._task_runtime(p.get("runtime") or task.get("runtime"))]
        choice = self._task_choice(runtime, task, p)
        executable = runtime.command_path(self._settings())
        if not executable:
            raise ValueError(f"本机未找到 {runtime.label} 命令行，可在设置中填写路径")
        project = self.get("project", task.get("project_id") or "")
        workspace = Path(project.get("workspace_path") or "") if project else None
        if not workspace or not project.get("workspace_path") or not workspace.is_dir():
            raise ValueError("请先在项目设置中填写有效的本地工作目录")
        workspace = workspace.resolve()
        if self._workspace_busy(workspace):
            raise ValueError("该工作目录已有执行或正在停止的任务，请等待结束")
        message = (p.get("message") or p.get("instruction") or "").strip()
        if len(message) > 4000:
            raise ValueError("消息过长")
        description = (task.get("description") or "").strip()
        prompt = f"任务：{task['title']}\n" + (f"\n{description}\n" if description and description != task["title"] else "")
        prompt += "\n" + AGENT_RULE
        constraints = [f"- {d['title']}：{d['content']}" for d in self.all("decision") if d["status"] == "Active" and d.get("project_id") in (None, project["id"])]
        constraints += [f"- {r['text']}" for r in self.all("personal_rule") if r["enabled"] and r["category"] in ("Agent", "General")]
        if constraints:
            prompt += "\n\n请遵守以下约束，与任务冲突时先提问：\n" + "\n".join(constraints)
        runs = [r for r in self.all("agent_run") if r["task_id"] == task["id"]]
        previous = runs[0] if runs else None
        rerun_id = previous["external_id"] if p.get("rerun") and runtime.remote and previous and previous.get("runtime") == runtime.id and previous.get("external_id") else ""
        session, full_prompt = "", prompt
        if message:
            full_prompt = prompt + self._conversation_history(task, runs) + f"\n\n用户的新消息：\n{message}\n" + FOLLOW_UP_TAIL
            last = next((r for r in runs if r.get("external_id")), None)
            if can_resume(runtime, last, choice):
                session = last["external_id"]
        prompt = f"{message}\n\n{FOLLOW_UP_TAIL}" if session else full_prompt
        extra = {}
        if files := p.get("attachments"):
            attachments.check_routes(files, [{"runtime": runtime.id, **choice}])
            extra["id"] = identifier()
            extra["attachments"] = attachments.save_files(self, extra["id"], files)
        return self._launch_agent(task, runtime, choice["model"], executable, workspace, message, prompt, extra=extra, effort=choice.get("effort", ""),
                                  session=session, full_prompt=full_prompt, rerun_id=rerun_id)

    def _launch_agent(self, task, runtime, model, executable, workspace, message, prompt, *,
                      session="", full_prompt="", rerun_id="", extra=None, effort=""):
        before = self._workspace_snapshot(workspace)
        run = self.put("agent_run", {**(extra or {}), "task_id": task["id"], "agent_id": runtime.label, "runtime": runtime.id, "external_id": rerun_id, "log_tail": [],
                                     "status": "Running", "started_at": stamp(), "finished_at": None, "result": "", "error": "",
                                     "workspace_path": str(workspace), "before_snapshot": before, "channel_stamp": command_stamp(executable),
                                     "message": message or None, "resumed": bool(session), "transcript": [],
                                     "model": model, "effort": effort})
        task["status"] = "Running"
        task["executor_type"] = "agent"
        task["runtime"] = runtime.id
        task["agent_id"] = runtime.label
        task["model"] = model
        task["effort"] = effort
        task["review_status"] = None
        self.put("task", task)
        self.event("AgentRunStarted", "agent_run", run["id"], task.get("project_id"), {"title": task["title"], "agent": runtime.label})
        worker = threading.Thread(target=self._guard_agent, args=(run["id"], prompt, before, executable),
                                  kwargs={"external_id": rerun_id, "rerun": bool(rerun_id), "session": session, "fallback_prompt": full_prompt}, daemon=True)
        self._workers[run["id"]] = worker
        try:
            worker.start()
        except RuntimeError:
            self._workers.pop(run["id"], None)
            self.put("agent_run", {**run, "status": "Failed", "finished_at": stamp(), "error": "无法启动执行线程"})
            self.put("task", {**task, "status": "Blocked"})
            raise ValueError("无法启动执行线程，未派发") from None
        return {k: v for k, v in run.items() if k != "before_snapshot"}

    def _workspace_busy(self, workspace: Path) -> bool:
        for active in self.all("agent_run"):
            if active["status"] == "Running" or active["id"] in self._workers:
                other = Path(active["workspace_path"]).resolve()
                if workspace.is_relative_to(other) or other.is_relative_to(workspace):
                    return True
        return False

    @staticmethod
    def _conversation_history(task: dict[str, Any], runs: list[dict[str, Any]]) -> str:
        """Earlier turns, oldest first, for agents that start a fresh session."""
        turns = []
        for run in reversed(runs):
            reply = "\n".join(e["text"] for e in run.get("transcript") or [] if e.get("type") == "text") or run.get("result") or run.get("error") or "（没有回复）"
            asked = run.get("message") or "按上面的任务开始执行。"
            turns.append(f"用户：{asked[:2000]}\n{run.get('agent_id') or 'Agent'}：{reply[-4000:]}")
        return "\n\n此前的对话（最早的在前）：\n" + "\n\n".join(turns[-10:]) if turns else ""

    def send_agent_message(self, p: dict[str, Any]) -> dict[str, Any]:
        task = self.get("task", p.get("task_id") or "")
        if not task:
            raise ValueError("任务不存在")
        text = required_text(p.get("text"), "消息", 4000)
        if task["status"] not in ("Review", "Blocked"):
            raise ValueError("Agent 回复后才能接着说")
        if not any(r["task_id"] == task["id"] for r in self.all("agent_run")):
            raise ValueError("请先派出这个任务")
        return self.start_agent({"task_id": task["id"], "message": text,
                                 **{k: p[k] for k in ("runtime", "model", "effort", "attachments") if k in p}})

    @staticmethod
    def _workspace_snapshot(workspace: Path) -> dict[str, tuple[int, int]]:
        """Record visible workspace files so an Agent Run can show changed artifacts."""
        ignored = {".git", "node_modules", ".venv", "venv", "dist", "build", "__pycache__"}
        files: dict[str, tuple[int, int]] = {}
        for root, dirs, names in os.walk(workspace):
            dirs[:] = [name for name in dirs if name not in ignored and not name.startswith(".")]
            for name in names:
                if name.startswith("."):
                    continue
                path = Path(root) / name
                try:
                    if path.is_symlink() or not path.is_file():
                        continue
                    stat = path.stat()
                    files[str(path.relative_to(workspace))] = (stat.st_mtime_ns, stat.st_size)
                except OSError:
                    continue
                if len(files) >= 20000:
                    return files
        return files

    def _record_artifacts(self, run: dict[str, Any], before: dict, recovered: bool = False) -> None:
        if run.get("evidence_recorded"):
            return
        # Older runs have no baseline; never label the whole workspace as new.
        if "before_snapshot" not in run:
            run["evidence_note"] = "旧执行没有文件基线，请直接核对工作目录。"
            self.put("agent_run", run)
            return
        after = self._workspace_snapshot(Path(run["workspace_path"]))
        baseline = {name: tuple(value) for name, value in before.items()}
        task = self.get("task", run["task_id"])
        for relative in sorted(after.keys() | baseline.keys()):
            if baseline.get(relative) == after.get(relative):
                continue
            change = "Deleted" if relative not in after else "Created" if relative not in baseline else "Modified"
            artifact = self.put("artifact", {
                "task_id": run["task_id"], "agent_run_id": run["id"], "name": relative,
                "path": str(Path(run["workspace_path"]) / relative), "change": change,
                "status": "Review", "recovered": recovered,
            })
            self.event("ArtifactCreated", "artifact", artifact["id"], task.get("project_id") if task else None,
                       {"name": relative, "change": change, "recovered": recovered})
        run["evidence_recorded"] = True
        run["evidence_note"] = "重启后补采，可能包含中断后的其他改动，请核对。" if recovered else "文件元数据比较；请核对工作目录中的实际内容。"
        run.pop("before_snapshot", None)
        self.put("agent_run", run)

    def _guard_agent(self, run_id, *args, **kwargs):
        try:
            self._run_agent(run_id, *args, **kwargs)
        except Exception:
            # A malformed CLI event must not leave a live process or a permanent write lock.
            with self.lock:
                process = self._processes.pop(run_id, None)
                if process and process.poll() is None:
                    stop_process(process)
                self._workers.pop(run_id, None)
                timer = self._flush_timers.pop(run_id, None)
                if timer:
                    timer.cancel()
                for cache in (self._run_logs, self._run_transcripts, self._log_flushed):
                    cache.pop(run_id, None)
                if not self._stopping:
                    run = self.get("agent_run", run_id)
                    if run and run["status"] == "Running":
                        self.put("agent_run", {**run, "status": "Failed", "finished_at": stamp(),
                                               "error": "运行通道异常，请先核对副本和执行记录"})
                        task = self.get("task", run["task_id"])
                        if task:
                            self.put("task", {**task, "status": "Blocked"})

    def _run_agent(self, run_id: str, prompt: str, before: dict[str, tuple[int, int]], executable: str,
                   external_id: str = "", rerun: bool = False, session: str = "", fallback_prompt: str = "") -> None:
        with self.lock:
            run = self.get("agent_run", run_id)
        if not run or run["status"] != "Running" or self._stopping:
            with self.lock:
                if run:
                    self._record_artifacts(run, before)
                self._workers.pop(run_id, None)
            return
        runtime = RUNTIMES[run.get("runtime") or "codex"]
        if run.get("mission_id"):
            runtime = runtime.for_mission()
            if run.get("chatgpt") and runtime.id == "codex":
                runtime.chatgpt = True

        def started(process: Any) -> None:
            with self.lock:
                self._processes[run_id] = process
                current = self.get("agent_run", run_id)
                if self._stopping or not current or current["status"] != "Running":
                    stop_process(process)
                else:
                    self.put("agent_run", {**current, "process_started_at": stamp()})

        def remember(issue: str) -> None:
            with self.lock:
                current = self.get("agent_run", run_id)
                if current:
                    current["external_id"] = issue
                    self.put("agent_run", current)

        log = lambda text: self._agent_log(run_id, text)
        live = lambda entries: self._agent_transcript(run_id, entries)
        options = {"on_transcript": live, "model": run.get("model") or "", "keep_session": True}
        if run.get("attachments"):
            files = attachments.read_files(self, run.get("mission_id") or run_id, run["attachments"])
            attachments.check_routes(files, [run])
            options["files"] = files
        if run.get("effort"):
            options["effort"] = run["effort"]
        outcome = runtime.run(executable, prompt, Path(run["workspace_path"]), started, log, self._settings(),
                              external_id, rerun, remember, session=session, **options)
        if (session and not run.get("mission_id") and not outcome.succeeded and not outcome.incomplete
                and not outcome.transcript and not outcome.detached):
            with self.lock:
                current = self.get("agent_run", run_id)
                retry = bool(current and current["status"] == "Running" and not self._stopping)
                if retry:
                    current.update({"resumed": False, "resume_failed": True})
                    self.put("agent_run", current)
            if retry:
                log("原会话无法续接，已开新会话并附上之前的对话")
                outcome = runtime.run(executable, fallback_prompt, Path(run["workspace_path"]), started, log,
                                      self._settings(), "", False, remember, **options)
        with self.lock:
            self._processes.pop(run_id, None)
            self._log_flushed.pop(run_id, None)
            self._run_transcripts.pop(run_id, None)
            timer = self._flush_timers.pop(run_id, None)
            if timer:
                timer.cancel()
            log_tail = self._run_logs.pop(run_id, None)
            run = self.get("agent_run", run_id)
            if outcome.detached:
                self._workers.pop(run_id, None)
                if run and log_tail is not None:
                    run["log_tail"] = log_tail
                    self.put("agent_run", run)
                return
            if run:
                self._record_artifacts(run, before)
                run = self.get("agent_run", run_id)
            self._workers.pop(run_id, None)
            if run and log_tail is not None:
                run["log_tail"] = log_tail
            if run and outcome.external_id:
                run["external_id"] = outcome.external_id
            if run and outcome.outside_writes:
                run["outside_writes"] = outcome.outside_writes
            asked = False
            if outcome.transcript:
                texts = [e for e in outcome.transcript if e.get("type") == "text"]
                if texts:
                    texts[-1]["text"], asked = strip_ask_marker(texts[-1]["text"])
            result, asked_in_result = strip_ask_marker(outcome.result)
            if run and getattr(outcome, "reported_model", ""):
                run["reported_model"] = outcome.reported_model
            if run and outcome.transcript:
                run["transcript"] = outcome.transcript
            if not run or run["status"] != "Running":
                if run:
                    self.put("agent_run", run)
                return
            task = self.get("task", run["task_id"])
            run["status"] = "Finished" if outcome.succeeded else "Failed"
            run["result"] = result[:30000]
            run["needs_reply"] = outcome.succeeded and (asked or asked_in_result)
            if not outcome.succeeded and runtime.id == "kimi" and (hint := kimi_storage_error(outcome.error)):
                run["failure_reason"] = "storage"
                run["error"] = hint
            elif not outcome.succeeded and login_failure(outcome.error):
                run["failure_reason"] = "login"
                run["error"] = f"{runtime.label} 登录失效，请先在原客户端重新登录，再继续这项工作。"
            elif not outcome.succeeded and runtime.id == "cursor" and opus_mismatch(run.get("model", ""), run.get("reported_model")):
                run["failure_reason"] = "model"
                run["error"] = "Cursor 回报的实际模型与指定的 Opus 不符，请核对客户端设置"
            else:
                if outcome.incomplete:
                    run["failure_reason"] = "incomplete"
                run["error"] = outcome.error
            run["finished_at"] = stamp()
            self.put("agent_run", run)
            if task:
                task["status"] = "Review" if outcome.succeeded else "Blocked"
                task["result"] = run["result"] if outcome.succeeded else ""
                task["review_status"] = "Pending" if outcome.succeeded else "Failed"
                self.put("task", task)
            self.event("AgentRunFinished" if outcome.succeeded else "AgentRunFailed", "agent_run", run_id, task.get("project_id") if task else None, {"title": task["title"] if task else "Agent Run", "status": run["status"]})
            if task and not run.get("mission_id"):
                self.assistant_task_finished(task, run)

    def _agent_log(self, run_id: str, text: str) -> None:
        with self.lock:
            lines = self._run_logs.setdefault(run_id, [])
            lines.append(text[:RUN_LOG_LINE_LIMIT])
            del lines[:-RUN_LOG_LINES]
            self._flush_run(run_id)

    def running_agent_runs(self) -> list[dict[str, Any]]:
        with self.lock:
            return [{k: v for k, v in run.items() if k != "before_snapshot"} for run in self.all("agent_run") if run["status"] == "Running"]

    def _agent_transcript(self, run_id: str, entries: list[dict[str, str]]) -> None:
        with self.lock:
            self._run_transcripts[run_id] = entries
            self._flush_run(run_id)

    def _flush_run(self, run_id: str, trailing: bool = False) -> None:
        """Save live log and transcript at most once a second; a trailing save keeps the last step from waiting on the next one."""
        if trailing:
            self._flush_timers.pop(run_id, None)
        if self._stopping or (run_id not in self._run_logs and run_id not in self._run_transcripts):
            return
        now = time.monotonic()
        if not trailing and now - self._log_flushed.get(run_id, 0) < 1:
            if run_id not in self._flush_timers:
                timer = threading.Timer(1, self._trailing_flush, (run_id,))
                timer.daemon = True
                self._flush_timers[run_id] = timer
                timer.start()
            return
        self._log_flushed[run_id] = now
        run = self.get("agent_run", run_id)
        if run and run["status"] == "Running":
            run.update(last_output_at=stamp(), reminder_at=None)
            if run_id in self._run_logs:
                run["log_tail"] = list(self._run_logs[run_id])
            if run_id in self._run_transcripts:
                run["transcript"] = list(self._run_transcripts[run_id])
            self.put("agent_run", run)

    def _trailing_flush(self, run_id: str) -> None:
        with self.lock:
            self._flush_run(run_id, trailing=True)

    def cancel_agent(self, p: dict[str, Any]) -> dict[str, Any]:
        run = self._existing("agent_run", p)
        if run["status"] != "Running":
            raise ValueError("Agent 当前不在运行")
        process = self._processes.get(run["id"])
        if process:
            stop_process(process)
        if run.get("transport") == "mcp" and self.partner_bridge:
            self.partner_bridge.pending.pop(run["id"], None)
        run["status"] = "Canceled"
        run["finished_at"] = stamp()
        self.put("agent_run", run)
        task = self.get("task", run["task_id"])
        if task:
            task["status"] = "Blocked"
            self.put("task", task)
        self.event("AgentRunCanceled", "agent_run", run["id"], task.get("project_id") if task else None)
        return run

    def review_agent(self, p: dict[str, Any]) -> dict[str, Any]:
        task = self.get("task", p.get("task_id") or "")
        choice = p.get("choice")
        finished_with_failure = task and task["status"] == "Blocked" and choice == "approve" and any(r["task_id"] == task["id"] for r in self.all("agent_run"))
        if not task or (task["status"] != "Review" and not finished_with_failure):
            raise ValueError("任务不在等你回复的状态")
        if choice == "approve":
            task["status"] = "Done"
            task["review_status"] = "Approved"
            task["completed_at"] = stamp()
            task = self.put("task", task)
            for artifact in self.all("artifact"):
                if artifact.get("task_id") == task["id"] and artifact.get("status") == "Review":
                    artifact["status"] = "Approved"
                    self.put("artifact", artifact)
            self.event("TaskReviewed", "task", task["id"], task.get("project_id"), {"title": task["title"], "choice": choice})
            self.event("TaskCompleted", "task", task["id"], task.get("project_id"), {"title": task["title"]})
            return task
        if choice in ("revise", "rerun"):
            return self.start_agent({"task_id": task["id"], "instruction": p.get("instruction") or "", "rerun": choice == "rerun"})
        raise ValueError("审核选择无效")

    def generate_brief(self, p: dict[str, Any]) -> dict[str, Any]:
        if not self.codex_command():
            raise ValueError("本机未找到 Codex CLI")
        todos = self._open_todos()
        if not todos:
            raise ValueError("先添加待办，才能生成建议")
        today = local_day()
        decisions = [d for d in self.all("decision") if d["status"] == "Active"]
        logs = sorted([log for log in self.all("daily_log") if log["date"] < today and log.get("confirmed_at")], key=lambda item: item["date"], reverse=True)
        context = {
            "today": today,
            "open_todos": [{"id": t["id"], "title": t["title"], "note": t.get("note", "")[:300], "in_today": bool(t.get("planned_date") and t["planned_date"] <= today),
                            "planned_date": t.get("planned_date"), "project_id": t.get("project_id")} for t in todos[:60]],
            "projects": [{"id": x["id"], "name": x["name"], "stage": x["stage"]} for x in self.all("project")],
            "active_decisions": [{"title": x["title"], "content": x["content"]} for x in decisions[:30]],
            "yesterday_log": logs[0]["summary"] if logs else "",
            "previous_log_date": logs[0]["date"] if logs else None,
            "intelligence": [{"title": x["title"], "why_recommended": x["why_recommended"], "source": x["source"], "source_updated_at": x.get("source_updated_at")} for x in self.intelligence_items() if x.get("feedback") != "ignore" and x.get("source_kind") != "workbuddy"][:15],
            "personal_rules": [r["text"] for r in self.all("personal_rule") if r["enabled"]],
        }
        prompt = (
            "你是 Personal OS 的待办排序助手。只根据提供的 JSON 上下文，从 open_todos 选出今天最值得先做的最多 3 项。"
            "尊重 active_decisions。reason 用一句简短中文说明原因，不要复述字段名或英文枚举值。"
            "仅输出 JSON 对象，形如 {\"priorities\":[{\"todo_id\":\"原始 id\",\"reason\":\"具体原因\"}]}。"
            "不得虚构待办或完成状态。\n" + json.dumps(context, ensure_ascii=False)
        )
        raw = self._codex_readonly(prompt)
        try:
            proposed = json.loads(raw)["priorities"]
            if not isinstance(proposed, list):
                raise ValueError("格式无效")
            index = {t["id"]: t for t in todos}
            priorities = []
            for item in proposed[:3]:
                todo = index.get(item.get("todo_id"))
                if todo and todo["id"] not in [x["todo_id"] for x in priorities]:
                    priorities.append({"todo_id": todo["id"], "title": todo["title"], "reason": required_text(item.get("reason"), "建议原因", 300)})
        except (ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
            raise ValueError("Codex 返回的建议格式无效") from exc
        if not priorities:
            raise ValueError("Codex 没有选出有效待办")
        current = next((x for x in self.all("daily_brief") if x["date"] == today), None)
        brief = self.put("daily_brief", {"id": current["id"] if current else identifier(), "date": today, "priorities": priorities, "source": "Codex"})
        self.event("MorningBriefGenerated", "daily_brief", brief["id"], details={"todo_ids": [x["todo_id"] for x in priorities]})
        return brief

    def generate_project_pulse(self, p: dict[str, Any]) -> dict[str, Any]:
        project = self.get("project", p.get("id") or "")
        if not project:
            raise ValueError("项目不存在")
        tasks = [task for task in self.all("task") if task.get("project_id") == project["id"]]
        decisions = [decision for decision in self.all("decision") if decision.get("project_id") == project["id"] and decision["status"] == "Active"]
        events = [event for event in self.events() if event.get("project_id") == project["id"]][:30]
        context = {"project": project, "tasks": [{"title": task["title"], "status": task["status"], "deadline": task.get("deadline")} for task in tasks], "active_decisions": [{"title": d["title"], "content": d["content"]} for d in decisions], "recent_events": [{"type": e["type"], "details": e["details"]} for e in events]}
        prompt = "根据以下真实项目上下文，用中文写不超过 180 字的项目态势，包含当前阶段、进展、重点、风险。尊重已有决策，不虚构进度。只输出态势正文。\n" + json.dumps(context, ensure_ascii=False)
        pulse = required_text(self._codex_readonly(prompt), "项目态势", 2000)
        current = self.get("project", project["id"])
        if not current or current["updated_at"] != project["updated_at"]:
            raise ValueError("项目在生成期间已更新，请重新生成")
        project["pulse"] = pulse
        project["pulse_manual"] = False
        project["pulse_generated_at"] = stamp()
        project = self.put("project", project)
        self.event("ProjectPulseGenerated", "project", project["id"], project["id"])
        return project

    def summarize_log(self, p: dict[str, Any]) -> dict[str, Any]:
        engine = p.get("engine") or "codex"
        runtime = RUNTIMES.get(engine)
        if not runtime or runtime.remote:
            raise ValueError("该通道不能生成日报")
        with self.lock:
            if p.get("id"):
                day = self._existing("daily_log", p)["date"]
            else:
                day = past_or_today(p.get("date") or local_day())
            log = next((x for x in self.all("daily_log") if x["date"] == day), None)
            if log and log.get("confirmed_at"):
                raise ValueError("日报已封存")
            facts = self._report_facts(day)
            event_ids = [e["id"] for e in self.log_events(day)]
            rules = [rule["text"] for rule in self.all("personal_rule") if rule["enabled"] and rule["category"] in ("Daily Log", "General")]
            base = log["updated_at"] if log else None
        summary = required_text(clean_report(self._generate_text(engine, report_prompt(day, facts, rules, log["summary"] if log else ""))), "日报内容", 20000)
        with self.lock:
            if self._stopping:
                raise ValueError("服务正在关闭，生成结果未写入")
            current = next((x for x in self.all("daily_log") if x["date"] == day), None)
            if (current["updated_at"] if current else None) != base or (current and current.get("confirmed_at")):
                raise ValueError("日报在生成期间已修改或确认，请重新生成")
            revisions = [*current.get("revisions", []), {"summary": current["summary"], "saved_at": stamp()}] if current else []
            item = self.put("daily_log", {**(current or {"id": identifier(), "date": day}), "summary": summary, "source_event_ids": event_ids,
                                          "confirmed_at": None, "revisions": revisions, "engine": runtime.label})
            settings = self.get("settings", "settings") or {"id": "settings"}
            if settings.get("report_engine") != engine:
                self.put("settings", {**settings, "report_engine": engine})
            self.event("DailyLogSummarized", "daily_log", item["id"], details={"date": day, "engine": runtime.label})
            return {**self.log_view(item), "message": f"{runtime.label} 已生成工作日报"}

    def _codex_readonly(self, prompt: str) -> str:
        executable = self.codex_command()
        if not executable:
            raise ValueError("本机未找到 Codex CLI")
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "result.txt"
            try:
                process = subprocess.run(
                    [executable, "exec", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "-C", str(self.path.parent), "-o", str(output), "-"],
                    input=prompt, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ValueError(f"Codex 生成失败：{exc}") from exc
            if process.returncode != 0 or not output.exists():
                raise ValueError("Codex 未能返回结果，请检查运行时配置")
            if self._stopping:
                raise ValueError("服务正在关闭，生成结果未写入")
            return output.read_text(encoding="utf-8").strip()

    def _public_settings(self) -> dict[str, Any]:
        item = {**DEFAULT_SETTINGS, **(self.get("settings", "settings") or {})}
        item["manual_theme"] = migrate_manual_theme(item.get("manual_theme"))
        return item

    def _settings(self) -> dict[str, Any]:
        return self._public_settings()

    def codex_command(self) -> str | None:
        return RUNTIMES["codex"].command_path(self._settings())

    @staticmethod
    def _task_runtime(value: Any) -> str:
        value = value or "codex"
        if value not in RUNTIMES:
            raise ValueError("未知的执行通道")
        return value

    @staticmethod
    def runtime_status(settings: dict[str, Any]) -> dict[str, Any]:
        agents = []
        for r in RUNTIMES.values():
            executable = r.command_path(settings)
            agents.append({"id": r.id, "label": r.label, "setting": r.setting, "binary": r.binary,
                           "sandboxed": r.sandboxed, "remote": r.remote, "available": bool(executable),
                           "resumable": r.resumable, "model_select": bool(r.model_flag), "efforts": list(r.efforts),
                           "stamp": command_stamp(executable)})
        return {"codex_available": next(a["available"] for a in agents if a["id"] == "codex"), "agents": agents}

    def login_cursor(self, p):
        if not self.partner_bridge or set(p) != {"stamp", "confirmed"} or p["confirmed"] is not True:
            raise ValueError("请从桌面端确认登录 Cursor")
        with tempfile.TemporaryDirectory(prefix="pos-cursor-login-") as folder:
            with self.lock:
                if self._stopping or self._cursor_login:
                    raise ValueError("正在关闭或已有登录请求，请稍后重试")
                path = channel_health.cursor_login_path(p["stamp"])
                if not path or command_stamp(RUNTIMES["cursor"].command_path(self._settings())) != p["stamp"]:
                    raise ValueError("请检查 Cursor 命令路径和登录方式，或在终端运行 cursor-agent login")
                try:
                    proc = self._cursor_login = subprocess.Popen(
                        [path, "login"], cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, start_new_session=True, env={**os.environ, "PERSONAL_OS_CHILD": "1"})
                except OSError:
                    raise ValueError("未能打开 Cursor 登录，请在终端运行 cursor-agent login") from None
            try:
                if proc.wait(timeout=150):
                    raise ValueError("Cursor 登录未完成，请在终端运行 cursor-agent login 后重新读取模型")
                # Successful exit alone is not evidence that the service accepts this login.
                return self.agent_models("cursor", refresh=True, expected_stamp=p["stamp"])
            except subprocess.TimeoutExpired:
                stop_process(proc, signal.SIGKILL)
                proc.wait()
                raise ValueError("Cursor 登录超时，请在终端运行 cursor-agent login 后重新读取模型") from None
            finally:
                with self.lock:
                    self._cursor_login = None

    def check_agent_login(self, p):
        rid = p.get("runtime")
        if not isinstance(rid, str) or rid not in channel_health.STATUS_ARGS or set(p) != {"runtime", "stamp"}:
            raise ValueError("请在原客户端核对登录状态")
        runtime = RUNTIMES[rid]
        executable = runtime.command_path(self._settings())
        signature = command_stamp(executable)
        if not signature or signature != p["stamp"]:
            raise ValueError("命令已有变化，请刷新后再检查")
        started = stamp()
        state = channel_health.check_login(rid, executable)
        key = (rid, signature, "login")
        with self.lock:
            if signature != command_stamp(runtime.command_path(self._settings())):
                raise ValueError("命令已改变，未采用旧的登录结果")
            if started > self.channel_checks.get(key, {}).get("at", ""):
                self.channel_checks[key] = {"at": started, "state": state}
            return self.channel_checks[key]

    def agent_models(self, runtime_id: str, *, refresh: bool = False, expected_stamp: str = "") -> dict[str, Any]:
        runtime = RUNTIMES.get(runtime_id)
        if not runtime or runtime.remote:
            raise ValueError("该通道不支持选择模型")
        with self.lock:
            if self._stopping:
                raise ValueError("工作台正在关闭")
            executable = runtime.command_path(self._settings())
            signature = command_stamp(executable)
            if expected_stamp and signature != expected_stamp:
                raise ValueError("命令已有变化，请重新读取模型")
            key = (runtime_id, signature, "catalog")
            if runtime_id == "cursor" and self.channel_checks.get(key, {}).get("issue") == "login":
                refresh = True
        if not executable:
            return {"models": [], "default": ""}
        started = stamp()
        found = discover_models(runtime, executable, refresh=refresh)
        if signature and not runtime.local_catalog and (refresh or found.get("issue") == "login"):
            with self.lock:
                if expected_stamp and (self._stopping or command_stamp(runtime.command_path(self._settings())) != signature):
                    raise ValueError("命令已有变化，未采用旧的登录结果")
                previous = self.channel_checks.get(key, {})
                inconclusive = runtime_id == "cursor" and not found["models"] and not found.get("issue")
                if started > previous.get("at", "") and not (inconclusive and previous):
                    self.channel_checks[key] = {"at": started, "issue": found.get("issue"), "count": len(found["models"])}
        return found

    def _existing(self, kind: str, p: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(p.get("id"), str) or len(p["id"]) > 200:
            raise ValueError("对象标识无效")
        item = self.get(kind, p.get("id") or "")
        if not item:
            raise ValueError("对象不存在")
        return item
