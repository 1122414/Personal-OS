"""Local HTTP API and production static file server."""

from __future__ import annotations

import argparse
import fcntl
import json
import mimetypes
import os
import re
import secrets
import signal
import sys
import sqlite3
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import attachments, mcp
from .assistant import TOOLS
from .command_bridge import CommandBridge
from .partner_bridge import PartnerBridge
from .common import isolated_workspace
from .partners import PARTNER_ACTIONS
from .missions import MISSION_ACTIONS
from .work_review import REVIEW_ACTIONS
from .store import Store, local_day, stamp
from .reports import read_report, report_index
from .workspace import MAX_ATTACHMENT_BYTES


ROOT = Path(__file__).resolve().parent.parent
MAX_BODY_BYTES = 1_000_000
TRACE_SYNC_SECONDS = 600


def is_local_origin(value: str) -> bool:
    try:
        parsed = urlparse(value)
        return (parsed.scheme == "http"
                and parsed.hostname in ("127.0.0.1", "localhost")
                and parsed.port != 0
                and not (parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment))
    except ValueError:
        # Malformed brackets and ports must fail closed, not abort the handler.
        return False


def migrate_legacy_database(source: Path, target: Path) -> bool:
    """Copy the web MVP database once, using SQLite backup even if it is open."""
    if target.exists() or not source.is_file() or source.resolve() == target.resolve():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix="personal-os-migrate-", suffix=".sqlite3", dir=target.parent, delete=False) as temporary:
        pending = Path(temporary.name)
    try:
        with sqlite3.connect(source) as old, sqlite3.connect(pending) as new:
            old.backup(new)
        try:
            os.link(pending, target)
        except FileExistsError:
            return False
    finally:
        pending.unlink(missing_ok=True)
    return True


@contextmanager
def database_owner(path: Path):
    """One desktop or web server per database, including while recovering interrupted work."""
    if path.expanduser().is_symlink():
        raise RuntimeError("数据库路径不能是符号链接")
    database = path.expanduser().resolve()
    database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = database.with_name(database.name + ".lock")
    descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("这个工作空间已在运行，请回到原窗口") from None
        yield database
    finally:
        os.close(descriptor)


def make_handler(store: Store, static_root: Path, *, desktop_session: str = ""):
    report_scan = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def _snapshot(self):
            return store.state(include_reports=self.headers.get("X-Personal-OS-Reports") != "defer")

        def _local_request(self, mutation: bool = False) -> bool:
            if not is_local_origin("http://" + self.headers.get("Host", "")):
                return False
            if mutation:
                origin = self.headers.get("Origin")
                if origin and not is_local_origin(origin):
                    return False
                if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                    return False
            return True

        def _desktop_access(self, *, bootstrap=False) -> bool:
            # WKWebView bootstraps once over an inherited pipe and keeps its cookie in memory.
            # The browser build retains its existing local-only contract.
            if not desktop_session:
                return True
            value = self.headers.get("X-Personal-OS-Session", "") if bootstrap else ""
            if not value:
                try:
                    jar = SimpleCookie(self.headers.get("Cookie", ""))
                    value = jar["pos_desk"].value if "pos_desk" in jar else ""
                except CookieError:
                    return False
            return value.isascii() and secrets.compare_digest(value, desktop_session)

        def _owner_request(self) -> bool:
            # No cross-origin embedding or browser calls from a separate local website.
            origin = self.headers.get("Origin")
            return (self.headers.get("Sec-Fetch-Site") in (None, "none", "same-origin")
                    and (not origin or origin == "http://" + self.headers.get("Host", "")))

        def _json(self, status: int, value: object) -> None:
            body = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if not self._local_request():
                self._json(403, {"error": "仅允许本机访问"})
                return
            route = urlparse(self.path).path
            if not self._desktop_access(bootstrap=route == "/"):
                self._json(403, {"error": "请从对应的桌面窗口访问"})
                return
            if route == "/api/state":
                self._json(200, self._snapshot())
                return
            if route == "/api/report_index":
                if not report_scan.acquire(blocking=False):
                    self._json(409, {"error": "正在等待日报目录响应，请稍后刷新"})
                    return
                try:
                    result = report_index(store.get("settings", "settings"))
                except OSError:
                    self._json(400, {"error": "无法读取日报目录，请检查目录和读取权限"})
                    return
                finally:
                    report_scan.release()
                self._json(200, result)
                return
            if route.startswith("/api/input_file/"):
                if not self._owner_request():
                    self._json(403, {"error": "仅限本机工作台查看附件"})
                    return
                try:
                    mime, body = attachments.original(store, route.removeprefix("/api/input_file/"))
                except ValueError:
                    self._json(404, {"error": "附件不存在"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if route == "/api/mission_preview":
                if not self._owner_request():
                    self._json(403, {"error": "仅限本机工作台访问成果"})
                    return
                query = parse_qs(urlparse(self.path).query)
                try:
                    mime, body = store.mission_preview(query.get("id", [""])[0], query.get("name", [""])[0],
                                                       query.get("proof") == ["1"], review=query.get("review", [None])[0])
                except (ValueError, OSError, RuntimeError):
                    self._json(404, {"error": "无法预览。请核对副本、文件类型和证据版本"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'none'")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if route.startswith("/api/partners/"):
                if not self._owner_request():
                    self._json(403, {"error": "仅限本机工作台访问私聊"})
                    return
                try:
                    self._json(200, store.partner_view(route.removeprefix("/api/partners/")))
                except ValueError as exc:
                    self._json(404, {"error": str(exc)})
                return
            if route == "/api/sources":
                if not self._owner_request():
                    self._json(403, {"error": "仅限本机工作台读取资料"})
                    return
                query = parse_qs(urlparse(self.path).query)
                try:
                    page = store.source_page(query.get("scope", ["notes"])[0],
                                             query.get("channel", [""])[0], int(query.get("page", ["0"])[0]))
                except ValueError:
                    self._json(400, {"error": "资料范围无效"})
                    return
                self._json(200, page)
                return
            if route == "/api/assistant":
                self._json(200, store.assistant_view())
                return
            if route == "/mcp":
                self.send_response(405)
                self.send_header("Allow", "POST")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if route.startswith("/api/learning/"):
                try:
                    self._json(200, store.learning_detail(route.removeprefix("/api/learning/")))
                except ValueError as exc:
                    self._json(404, {"error": str(exc)})
                return
            if route == "/api/agent_runs/running":
                with store.lock:
                    result = {"agent_runs": store.running_agent_runs()}
                    if store.partner_bridge:
                        result["partner_activity"] = store.partner_bridge.view().get("activity")
                self._json(200, result)
                return
            if route == "/api/health":
                self._json(200, {"status": "ok"})
                return
            if route.startswith("/api/material/"):
                try:
                    material, body = store.material_original(route.removeprefix("/api/material/"))
                    self.send_response(200)
                    self.send_header("Content-Type", material["mime"])
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Content-Disposition", f'inline; filename="{material["id"]}{material["extension"]}"')
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                except ValueError as exc:
                    self._json(404, {"error": str(exc)})
                return
            if route == "/api/report":
                try:
                    query = parse_qs(urlparse(self.path).query)
                    self._json(200, read_report(store.get("settings", "settings"), query.get("path", [""])[0], query.get("module", [None])[0]))
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                return
            if route == "/api/agent_models":
                try:
                    query = parse_qs(urlparse(self.path).query)
                    refresh = query.get("refresh", [""])[0] in ("1", "true")
                    self._json(200, store.agent_models(query.get("runtime", [""])[0], refresh=refresh))
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                return
            if route == "/api/history":
                try:
                    day = parse_qs(urlparse(self.path).query).get("date", [local_day()])[0]
                    self._json(200, store.history(day))
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                return
            if route.startswith("/api/"):
                self._json(404, {"error": "未找到接口"})
                return
            relative = unquote(route).lstrip("/") or "index.html"
            target = (static_root / relative).resolve()
            if not target.is_relative_to(static_root.resolve()):
                self._json(403, {"error": "无权访问"})
                return
            if not target.is_file():
                target = static_root / "index.html"
            if not target.is_file():
                self._json(404, {"error": "前端尚未构建，请运行 npm run dev"})
                return
            body = target.read_bytes()
            self.send_response(200)
            if desktop_session and route == "/":
                self.send_header("Set-Cookie", "pos_desk=" + desktop_session + "; Path=/; HttpOnly; SameSite=Strict")
                self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
            self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            if not self._local_request(mutation=True):
                self._json(403, {"error": "仅允许本机 JSON 请求"})
                return
            route = urlparse(self.path).path
            if route == "/mcp":
                if isolated_workspace():
                    self._json(403, {"error": "隔离测试目录未启用助手的 MCP 入口"})
                    return
                self._mcp()
                return
            if not self._desktop_access():
                self._json(403, {"error": "请从对应的桌面窗口操作"})
                return
            if not route.startswith("/api/action/"):
                self._json(404, {"error": "未找到接口"})
                return
            action = route.removeprefix("/api/action/")
            if action == "login_cursor" and (not desktop_session or not self._owner_request()):
                self._json(403, {"error": "仅限本机桌面端发起登录"})
                return
            if action in (*MISSION_ACTIONS, *PARTNER_ACTIONS, *REVIEW_ACTIONS, "save_desk_view", "configure_commands", "configure_native", "check_agent_login", "send_agent_message") and not self._owner_request():
                self._json(403, {"error": "仅限本机工作台操作"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                limit = MAX_ATTACHMENT_BYTES * 4 // 3 + 10000 if route == "/api/action/add_material" else MAX_BODY_BYTES
                if action in attachments.FILE_ACTIONS:
                    limit += attachments.MAX_BYTES * 4 // 3
                if length < 0 or length > limit:
                    raise ValueError("请求内容过大")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("操作参数必须是一个对象")
                if length > MAX_BODY_BYTES and action in attachments.FILE_ACTIONS:
                    if len(json.dumps({k: v for k, v in data.items() if k != "attachments"})) > MAX_BODY_BYTES:
                        raise ValueError("消息内容过大")
                result = store.action(action, data)
            except (ValueError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, {"result": result, "state": self._snapshot()})

        def _mcp(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 0 or length > MAX_BODY_BYTES:
                    raise ValueError("请求内容过大")
                message = json.loads(self.rfile.read(length))
            except (ValueError, json.JSONDecodeError):
                self._json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
                return
            replies = [mcp.handle(item, TOOLS, store.mcp_call) for item in (message if isinstance(message, list) else [message])]
            replies = [reply for reply in replies if reply is not None]
            if not replies:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._json(200, replies if isinstance(message, list) else replies[0])

    return Handler


def daily_automation(store: Store, stop: threading.Event) -> None:
    """Refresh configured context in the morning and draft the log in the evening."""
    while not stop.is_set():
        try:
            hour = datetime.now().hour
            day = local_day()
            events = store.events(day)
            settings = store.get("settings", "settings")
            last_sync = settings.get("workbuddy_last_sync", {}).get("at")
            due = not last_sync or datetime.now().astimezone().timestamp() - datetime.fromisoformat(last_sync).timestamp() >= 300
            if settings.get("workbuddy_enabled") and due:
                try:
                    store.action("sync_workbuddy", {})
                except (ValueError, OSError) as exc:
                    with store.lock:
                        if not store._stopping:
                            settings = store.get("settings", "settings")
                            settings["workbuddy_last_sync"] = {"at": stamp(), "errors": [{"source": "WorkBuddy", "error": str(exc)}], "error_count": 1}
                            store.put("settings", settings)
            if 8 <= hour < 20:
                refreshed = {event["subject_id"] for event in events if event["type"] == "IntelligenceChannelRefreshed"}
                for channel in store.all("intelligence_channel"):
                    if channel["id"] not in refreshed and channel.get("sources"):
                        store.action("refresh_channel", {"id": channel["id"]})
                pulse_attempts = {event["subject_id"] for event in store.events(day) if event["type"] in ("ProjectPulseGenerated", "ProjectPulseFailed")}
                for project in store.all("project"):
                    has_tasks = any(task.get("project_id") == project["id"] for task in store.all("task"))
                    if project["status"] == "Active" and has_tasks and store.pulse_stale(project) and not project.get("pulse_manual") and project["id"] not in pulse_attempts:
                        try:
                            store.action("generate_project_pulse", {"id": project["id"]})
                        except ValueError as exc:
                            store.event("ProjectPulseFailed", "project", project["id"], project["id"], {"error": str(exc)[:200]})
                store.daily_card_push()
            try:
                store.daily_backup()
            except sqlite3.Error as exc:
                print(f"Daily backup: {exc}", flush=True)
            if hour >= 20 and not any(log["date"] == day for log in store.all("daily_log")):
                store.action("draft_log", {})
        except (OSError, ValueError) as exc:
            print(f"Daily automation: {exc}", flush=True)
        stop.wait(60)


def workspace_automation(store: Store, stop: threading.Event) -> None:
    """Keep short workspace jobs independent from slower RSS/daily generation."""
    last_trace_sync = None
    while not stop.is_set():
        try:
            store.summary_tick()
            store.recall_tick()
        except (ValueError, OSError):
            pass
        if last_trace_sync is None or time.monotonic() - last_trace_sync >= TRACE_SYNC_SECONDS:
            last_trace_sync = time.monotonic()
            try:
                store.action("sync_traces", {})
            except (ValueError, OSError) as exc:
                print(f"Trace sync: {exc}", flush=True)
        stop.wait(10)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", default=os.environ.get("PERSONAL_OS_DB", str(ROOT / "data" / "personal-os.sqlite3")))
    parser.add_argument("--ready-file", default="")
    parser.add_argument("--migrate-from", default="")
    parser.add_argument("--desktop-session", action="store_true", help="Read a one-time WebView secret from stdin")
    args = parser.parse_args()
    session = sys.stdin.readline(100).strip() if args.desktop_session else ""
    if args.desktop_session and not re.fullmatch(r"[0-9a-fA-F-]{72}", session):
        parser.error("缺少桌面会话信息")
    try:
        with database_owner(Path(args.db)) as database:
            serve(args, database, session)
    except RuntimeError as exc:
        parser.error(str(exc))


class WorkspaceServer(ThreadingHTTPServer):
    """Use the service's existing poll loop. Do not wake a sleeping Mac or start external clients."""
    next_observation = 0.0

    def service_actions(self):
        super().service_actions()
        if time.monotonic() < self.next_observation:
            return
        self.next_observation = time.monotonic() + 15 * 60
        try:
            self.store.action("review_locally", {})
        except (ValueError, TypeError, OSError, sqlite3.Error):
            print("离线回顾未能读取本机清单，保留上次记录", flush=True)


def serve(args, database: Path, session: str) -> None:
    isolated = isolated_workspace()
    if isolated and database.exists() and database.stat().st_nlink != 1:
        raise RuntimeError("测试数据库不能与其他文件共享内容")
    if args.migrate_from and not isolated:
        migrate_legacy_database(Path(args.migrate_from), database)
    store = Store(database)
    if session:
        store.command_bridge = CommandBridge(store)
        store.partner_bridge = PartnerBridge(store)
    reports_root = "" if isolated else os.environ.get("PERSONAL_OS_REPORTS_ROOT", "")
    if reports_root and not store.get("settings", "settings").get("reports_root"):
        store.action("save_settings", {"reports_root": reports_root})
    server = WorkspaceServer(("127.0.0.1", args.port), make_handler(store, ROOT / "dist", desktop_session=session))
    server.store = store
    port = server.server_address[1]
    store.mcp_url = f"http://127.0.0.1:{port}/mcp"
    ready_file = Path(args.ready_file) if args.ready_file else None
    if ready_file:
        ready_file.write_text(str(port), encoding="ascii")
    stop = threading.Event()
    if not isolated and os.environ.get("PERSONAL_OS_DISABLE_AUTOMATION") != "1":
        worker = threading.Thread(target=daily_automation, args=(store, stop), daemon=True)
        worker.start()
        threading.Thread(target=workspace_automation, args=(store, stop), daemon=True).start()
    def request_shutdown(_signum, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, request_shutdown)
    print(f"Personal OS API running on http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()
        store.close()
        if ready_file:
            ready_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
