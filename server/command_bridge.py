"""Optional single-goal handoff for a trusted local user. No TCP listener or second Store."""

from __future__ import annotations

import json
import os
import socketserver
import stat
import threading
import time
from pathlib import Path

LIMIT = 64 * 1024
SOCKET_NAME = "commands.sock"


def private_folder(root: Path, *, create=False) -> Path:
    folder = root.resolve() / ".control"
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("指令目录必须仅当前用户可访问")
    return folder


def owned_socket(path: Path):
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("本机指令通道身份无效")
    return info.st_ino


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(4)
        try:
            raw = self.rfile.readline(LIMIT + 1)
            if len(raw) > LIMIT or not raw.endswith(b"\n"):
                raise ValueError("指令不完整或过长")
            request = json.loads(raw)
            bridge = self.server.bridge
            with bridge.store.lock:
                if bridge.server is not self.server:
                    raise ValueError("本次授权已结束")
                value = {"result": bridge.handle(request)}
        except (json.JSONDecodeError, UnicodeError, TypeError, RecursionError):
            value = {"error": "指令格式无效"}
        except ValueError as exc:
            value = {"error": str(exc)[:300]}
        except (OSError, RuntimeError):
            value = {"error": "本机通道无法处理指令，请核对回执"}
        try:
            self.wfile.write(json.dumps(value, ensure_ascii=False).encode() + b"\n")
        except OSError:
            pass  # A lost reply must not re-dispatch the request.


class Listener(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # Do not log request bodies, identifiers or user-provided text.
        print("Local command interrupted", flush=True)


class CommandBridge:
    def __init__(self, store):
        self.store = store
        self.server = None
        self.grant = None

    def view(self):
        return {"enabled": bool(self.server), **(self.grant or {})}

    def configure(self, data):
        from .missions import local_route, route_fields

        if data.get("enabled") is False:
            self.close()
            return self.view()
        if self.server or data.get("enabled") is not True:
            raise ValueError("请先关闭原有的本机指令授权")
        project = self.store._existing("project", {"id": data.get("project_id")})
        root = Path(project.get("workspace_path", "")).expanduser()
        if project["status"] != "Active" or not root.is_absolute() or not root.is_dir():
            raise ValueError("请指定有有效工作目录的进行中项目")
        settings = self.store._settings()
        routes, selection = {}, {}
        for prefix in ("", "peer_"):
            key = prefix + "runtime"
            if data.get(key):
                routes[key] = local_route(data[key], data.get(prefix + "model"), settings, data.get(prefix + "effort"))
                selection.update(route_fields(routes[key], prefix))
        if "runtime" not in routes:
            raise ValueError("请选择本机通道")
        self.routes, self.source = routes, root.resolve()
        grant = {"project_id": project["id"], "project_name": project["name"],
                 "peer_runtime": "", **selection,
                 "mission_id": None, "lead": settings["partner_lead"], "steers_left": 2}
        return self.listen(SOCKET_NAME, grant)

    def listen(self, name, grant):
        try:
            path = private_folder(self.store.path.parent, create=True) / name
            if len(os.fsencode(path)) > 102:
                raise ValueError("工作区路径过长，无法建立本机指令通道")
            if os.path.lexists(path):
                # database_owner guarantees no other serving process owns this database.
                owned_socket(path)
                path.unlink()
            listener = Listener(str(path), Handler)
            try:
                path.chmod(0o600)
                self.inode = owned_socket(path)
                self.grant = grant
                self.server = listener
                listener.bridge = self
                threading.Thread(target=listener.serve_forever, args=(0.1,), daemon=True).start()
            except Exception:
                self.grant = self.server = None
                listener.server_close()
                raise
        except (OSError, RuntimeError) as exc:
            raise ValueError("本机指令通道未能启动") from exc
        return self.view()

    def close(self):
        listener = self.server
        self.grant = self.server = None
        if listener is not None:
            listener.shutdown()
            listener.server_close()
            path = Path(listener.server_address)
            try:
                if owned_socket(path) == self.inode:
                    path.unlink()
            except (ValueError, OSError):
                pass

    def handle(self, request):
        from .missions import local_route, route_fields
        from .partners import request_key

        if not self.server or self.store._stopping or not isinstance(request, dict):
            raise ValueError("无法处理此请求")
        expires, op = request.get("expires"), request.get("op")
        if type(expires) is not int or not time.time() < expires <= time.time() + 90:
            raise ValueError("指令已过期或有效期过长")
        fields = {"doctor": (), "create": ("request_id", "project_id", "goal", "mode", "constraints", "checks"),
                  "status": ("id",), "evidence": ("id",), "steer": ("id", "version", "text", "request_id"),
                  **{op: ("id", "version") for op in ("pause", "resume", "cancel")}}
        if not isinstance(op, str) or op not in fields or set(request) - {"expires", "op", *fields[op]}:
            raise ValueError("不支持的指令或参数")
        g = self.grant
        project = self.store.get("project", g["project_id"])
        if (not project or project["status"] != "Active"
                or Path(project["workspace_path"]).expanduser().resolve() != self.source):
            raise ValueError("项目路径或状态已变更，请在工作台重新授权")
        for route in self.routes.values():
            if local_route(route["runtime"], route["model"], self.store._settings(), route.get("effort")) != route:
                raise ValueError("通道已更新，请在工作台重新授权")
        if op == "doctor":
            return {**g, "transport": "local-unix", "phone": "unverified"}
        if op == "create":
            key = request_key("mission", request.get("request_id"))
            if (request.get("project_id") != g["project_id"] or (g["mission_id"] and g["mission_id"] != key)
                    or (not g["mission_id"] and self.store.get("mission", key))):
                raise ValueError("仅可为本次授权的项目创建一个新目标")
            payload = {k: request[k] for k in fields[op] if k in request}
            payload.update(lead=g["lead"], **route_fields(self.routes["runtime"]))
            if payload.get("mode", "single") != "single":
                if not g["peer_runtime"]:
                    raise ValueError("未授权协作通道")
                if payload.get("mode") == "auto" and "codex" not in (g["runtime"], g["peer_runtime"]):
                    raise ValueError("自动分工需要授权 Codex")
                payload.update(route_fields(self.routes["peer_runtime"], "peer_"))
                if payload.get("mode") == "auto":
                    planner = next(r for r in self.routes.values() if r["runtime"] == "codex")
                    payload.update({f"planner_{k}": planner[k] for k in ("model", "effort") if k in planner})
            item = self.store.action("create_mission", payload)
            g["mission_id"] = item["id"]
        else:
            if not g["mission_id"] or request.get("id") != g["mission_id"]:
                raise ValueError("目标不在本次授权范围内")
            item = self.store._existing("mission", request)
            if op == "steer":
                if any(route != self.routes["runtime" if role == "writer" else "peer_runtime"]
                       for role, route in item["routes"].items()):
                    raise ValueError("会话模型已变化，请在工作台继续")
                receipt = self.store.get("mission_receipt", request_key("continue", request.get("request_id")))
                if receipt and receipt["mission_id"] != item["id"]:
                    raise ValueError("请求编号冲突")
                if not receipt and g["steers_left"] <= 0:
                    raise ValueError("本次追加次数已用完，请回到工作台")
                item = self.store.action("continue_mission", {k: request.get(k) for k in fields[op]})
                if not receipt:
                    g["steers_left"] -= 1
            elif op in ("pause", "resume", "cancel"):
                item = self.store.action("control_mission", {"id": item["id"], "version": request.get("version"), "action": op})
        result = {k: item[k] for k in ("id", "status", "version", "revision", "lead", "calls", "repairs")}
        runs = [r for r in self.store.all("agent_run") if r.get("mission_id") == item["id"] and r.get("revision") == item["revision"]]
        result["started_runs"] = [r["id"] for r in runs if r.get("process_started_at")]
        if op == "evidence":
            evidence = item.get("evidence") or {}
            result.update(digest=evidence.get("digest"), verdict=evidence.get("verdict", "unknown"),
                          review=(evidence.get("review") or {}).get("verdict"),
                          checks=[{key: c[key] for key in ("op", "passed", "count") if key in c}
                                  for c in evidence.get("checks", [])])
        return result
