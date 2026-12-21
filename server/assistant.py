"""Personal assistant: a DeepSeek Harness agent that sees and dispatches work only through Personal OS tools."""

from __future__ import annotations

import importlib.util
import json
import os
import queue
import shlex
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any

from .common import required_text, stamp, synchronized
from .runtime import RUNTIMES

ASSISTANT_KINDS = ("assistant_message",)
ASSISTANT_ACTIONS = ("send_assistant_message", "new_assistant_session", "save_assistant_settings")
KEYCHAIN_SERVICE = "personal-os-deepseek"
KEYCHAIN_ACCOUNT = "api-key"
DEFAULT_MODEL = "deepseek-v4-flash"
MESSAGE_LIMIT = 4000
VIEW_MESSAGES = 120
MAX_PENDING = 5
RECAP_MESSAGES = 20
RECAP_CHARS = 800
ROLE_LABELS = {"user": "用户", "assistant": "助手", "note": "系统通知"}
TOOL_PREFIX = "mcp__pos__"

SYSTEM_PROMPT = """你是 Personal OS 里的个人助手，负责统筹用户的编程 Agent（Codex、Claude Code、Cursor 等）。你不能直接读写文件或运行命令，只能通过 Personal OS 的工具查看数据和派出任务。

工作方式：
- 用户想继续某个项目时，先用 list_projects 和 project_context 弄清它停在哪：阶段、最近的提交和会话、未完成或待验收的任务。
- 小而明确的活（修一个 bug、补测试、改文档）直接用 dispatch_task 派出，不必先问用户。任务描述写清目标、范围和验收方式；reason 写明为什么派、为什么选这个通道。
- 需要用户和 Agent 反复讨论的活（设计取舍、需求不清），不要派后台任务：先向用户问清楚，或用 handoff 给出在原生客户端里继续的命令。
- dispatch_task 报告工作目录有未提交改动时，先把改动告诉用户并询问是否继续；用户明确同意后，才能带 allow_dirty=true 重试。
- 已派出的任务回复后，可以用 message_task 在同一会话里补一句话；任务结束后用 get_task 读取结果，向用户总结改了什么、需要用户确认什么、下一步建议。验收只能由用户在 Personal OS 里完成。
- 用中文回答，简短直接。不要编造项目、任务或结果；工具没返回的信息就说不知道。"""

TOOLS = [
    {"name": "list_projects", "description": "列出 Personal OS 中登记的项目（含工作目录、正在进行的任务）和本机可用的执行通道。",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "project_context", "description": "读取一个项目的上下文：阶段与脉搏、git 分支与未提交改动、最近提交和 Agent 会话、近期任务及结果、生效的决策、相关待办。",
     "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}}, "required": ["project_id"]}},
    {"name": "list_tasks", "description": "列出未归档的 Agent 任务，最近更新的在前。可按项目或状态过滤；状态为 Inbox、Running、Review、Done、Blocked。",
     "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "status": {"type": "string"}}}},
    {"name": "get_task", "description": "读取一个 Agent 任务的详情：最近一次执行的状态、回复、错误、是否在等用户回复、改动的文件。",
     "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]}},
    {"name": "dispatch_task", "description": "新建一个 Agent 任务并立即在项目工作目录中后台执行。同一工作目录同时只能有一个执行中的任务；工作目录有未提交改动时会被拒绝，除非用户已同意并传 allow_dirty=true。",
     "inputSchema": {"type": "object", "properties": {
         "project_id": {"type": "string"},
         "title": {"type": "string", "description": "简短的任务标题"},
         "description": {"type": "string", "description": "给执行 Agent 的完整说明：目标、范围、验收方式"},
         "runtime": {"type": "string", "description": "执行通道 id，来自 list_projects 的 runtimes"},
         "reason": {"type": "string", "description": "给用户看的派出理由：为什么派、为什么选这个通道"},
         "model": {"type": "string", "description": "可选，执行通道的模型"},
         "effort": {"type": "string", "description": "可选，仅在用户明确指定时传入该模型支持的思考强度"},
         "allow_dirty": {"type": "boolean", "description": "用户已同意在有未提交改动时继续"},
     }, "required": ["project_id", "title", "description", "runtime", "reason"]}},
    {"name": "message_task", "description": "在 Agent 回复或失败后，向同一任务追加一条消息让它继续（会续接原会话）。",
     "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}, "message": {"type": "string"}}, "required": ["task_id", "message"]}},
    {"name": "handoff", "description": "给出在原生客户端（Codex、Claude Code、Cursor 等）里接着这个任务会话继续对话的终端命令，用于需要深入讨论的情况。",
     "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]}},
]


def sdk_available() -> bool:
    return importlib.util.find_spec("deepseek_harness") is not None


def key_present() -> bool:
    """Showing the status never needs the value of the Keychain entry."""
    if os.environ.get("PERSONAL_OS_PREVIEW") == "1":
        return False
    if os.environ.get("DEEPSEEK_API_KEY", "").strip():
        return True
    try:
        found = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        return found.returncode == 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def read_key() -> str:
    try:
        found = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT, "-w"],
                               capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError, ValueError):
        found = None
    if found and found.returncode == 0 and isinstance(found.stdout, str) and found.stdout.strip():
        return found.stdout.strip()
    return os.environ.get("DEEPSEEK_API_KEY", "").strip()


def save_key(key: str) -> None:
    """Store the key in the login keychain; an empty key removes it."""
    command = (["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT, "-w", key] if key
               else ["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT])
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("无法访问钥匙串；也可以设置 DEEPSEEK_API_KEY 环境变量") from None
    if result.returncode and key:
        raise ValueError("写入钥匙串失败：" + (result.stderr or "").strip()[:200])


def harness_patch(mcp_url: str) -> str:
    """Invocation patch over sdk-minimal: no shell, only the Personal OS MCP tools."""
    return "\n".join([
        "- id: persistent-bash", "  disabled: true",
        "- id: persistent-pwsh", "  disabled: true",
        "- id: system-prompt", "  config:", "    includeHarnessIdentity: false", "    includeRuntimeContext: false",
        "    personaPrefix: " + json.dumps(SYSTEM_PROMPT, ensure_ascii=False),
        "- insert:",
        "    - id: mcp-personal-os", "      name: '@deepseek-ai/dsh-mcp-client'", "      config:",
        "        serverName: pos", "        transport: streamable-http", "        url: " + json.dumps(mcp_url), "",
    ])


def _clip(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def tool_summary(name: str, arguments: str) -> str:
    try:
        args = json.loads(arguments or "{}")
    except json.JSONDecodeError:
        args = {}
    if not isinstance(args, dict):
        args = {}
    detail = args.get("title") or args.get("message") or args.get("status") or ""
    return _clip(name.removeprefix(TOOL_PREFIX) + (f"：{detail}" if detail else ""), 160)


class AssistantMixin:
    mcp_url = ""

    def init_assistant(self) -> None:
        self._assistant_jobs: queue.Queue = queue.Queue()
        self._assistant_thread: threading.Thread | None = None
        self._harness = None
        self._harness_signature: tuple | None = None
        self._runtime_sessions: dict[str, str] = {}
        self._has_key: bool | None = None
        for message in self.all("assistant_message"):
            if message.get("status") in ("queued", "running"):
                message.update(status="failed", error="客户端已关闭，这条回复中断了，可以重新发送")
                self.put("assistant_message", message)

    def _key_present(self) -> bool:
        if self._has_key is None:
            self._has_key = key_present()
        return self._has_key

    def stop_assistant(self) -> None:
        if self._assistant_thread:
            self._assistant_jobs.put(None)
        harness, self._harness = self._harness, None
        if harness:
            harness.close()

    # ---- conversation -------------------------------------------------

    def _assistant_session(self) -> str:
        settings = self.get("settings", "settings")
        if not settings.get("assistant_session"):
            settings["assistant_session"] = f"pos-{uuid.uuid4().hex[:16]}"
            self.put("settings", settings)
        return settings["assistant_session"]

    @synchronized
    def assistant_view(self) -> dict[str, Any]:
        session = self.get("settings", "settings").get("assistant_session") or ""
        messages = [m for m in self.all("assistant_message") if m.get("session_id") == session]
        messages.sort(key=lambda m: m["created_at"])
        settings = self._settings()
        return {
            "session_id": session, "messages": messages[-VIEW_MESSAGES:],
            "busy": any(m.get("status") in ("queued", "running") for m in self.all("assistant_message")),
            "installed": sdk_available(), "has_key": self._key_present(),
            "model": settings.get("assistant_model") or DEFAULT_MODEL,
        }

    def send_assistant_message(self, p: dict[str, Any]) -> dict[str, Any]:
        text = required_text(p.get("text"), "消息", MESSAGE_LIMIT)
        return self._enqueue_assistant(text, text)

    def new_assistant_session(self, p: dict[str, Any]) -> dict[str, Any]:
        settings = self.get("settings", "settings")
        settings["assistant_session"] = f"pos-{uuid.uuid4().hex[:16]}"
        self.put("settings", settings)
        return {"session_id": settings["assistant_session"], "message": "已开始新对话"}

    def save_assistant_settings(self, p: dict[str, Any]) -> dict[str, Any]:
        if os.environ.get("PERSONAL_OS_PREVIEW") == "1" and "api_key" in p:
            raise ValueError("独立预览不会改动原版助手的钥匙串")
        settings = self.get("settings", "settings")
        if "model" in p:
            settings["assistant_model"] = _clip(p.get("model"), 80) or DEFAULT_MODEL
            self.put("settings", settings)
        if "api_key" in p:
            key = str(p.get("api_key") or "").strip()
            if len(key) > 400 or any(c.isspace() for c in key):
                raise ValueError("API Key 格式无效")
            save_key(key)
            self._has_key = None
        return {"message": "助手设置已保存"}

    def _enqueue_assistant(self, prompt: str, shown: str, note: bool = False) -> dict[str, Any]:
        if os.environ.get("PERSONAL_OS_PREVIEW") == "1":
            raise ValueError("独立预览未启用原版付费助手")
        if not sdk_available():
            raise ValueError("未安装 DeepSeek Harness：python3 -m pip install --pre deepseek-harness-sdk")
        if not self._key_present():
            raise ValueError("请先填写 DeepSeek API Key")
        if sum(m.get("status") in ("queued", "running") for m in self.all("assistant_message")) >= MAX_PENDING:
            raise ValueError("助手还有消息没处理完，请稍等")
        session = self._assistant_session()
        self.put("assistant_message", {"session_id": session, "role": "note" if note else "user", "text": shown})
        reply = self.put("assistant_message", {"session_id": session, "role": "assistant", "text": "", "tools": [],
                                               "status": "queued", "error": ""})
        self._assistant_jobs.put((reply["id"], session, prompt))
        if not self._assistant_thread:
            self._assistant_thread = threading.Thread(target=self._assistant_loop, daemon=True)
            self._assistant_thread.start()
        return reply

    def _assistant_loop(self) -> None:
        while True:
            job = self._assistant_jobs.get()
            if job is None or self._stopping:
                return
            self._assistant_turn(*job)

    def _assistant_harness(self):
        from deepseek_harness import DeepSeekHarness
        settings = self._settings()
        signature = (settings.get("assistant_model") or DEFAULT_MODEL, read_key(), self.mcp_url)
        if self._harness and self._harness_signature == signature:
            return self._harness
        if self._harness:
            self._harness.close()
        if not self.mcp_url:
            raise ValueError("本地服务尚未就绪")
        root = self.path.parent.resolve() / "assistant"
        (root / "workspace").mkdir(parents=True, exist_ok=True)
        (root / "home").mkdir(parents=True, exist_ok=True)
        patch = root / "personal-os.patch.yml"
        patch.write_text(harness_patch(self.mcp_url), encoding="utf-8")
        self._harness = DeepSeekHarness(
            model=signature[0], api_key=signature[1], profile="sdk-minimal", patches=(str(patch),),
            dsh_home=str(root / "home"), cwd=str(root / "workspace"),
            env={k: os.environ[k] for k in ("DEEPSEEK_BASE_URL",) if k in os.environ},
            initialize_timeout_seconds=60,
        )
        self._harness_signature = signature
        self._runtime_sessions = {}
        return self._harness

    def _assistant_recap(self, session: str, reply_id: str) -> str:
        with self.lock:
            messages = sorted((m for m in self.all("assistant_message") if m.get("session_id") == session), key=lambda m: m["created_at"])
        ids = [m["id"] for m in messages]
        earlier = messages[:max(ids.index(reply_id) - 1, 0)] if reply_id in ids else []
        lines = [f"{ROLE_LABELS.get(m.get('role'), '用户')}：{_clip(m.get('text'), RECAP_CHARS)}" for m in earlier if m.get("text")]
        if not lines:
            return ""
        return "（助手刚重启，以下是这段对话之前的记录，请接着继续）\n" + "\n".join(lines[-RECAP_MESSAGES:]) + "\n\n——本次消息——\n"

    def _assistant_turn(self, reply_id: str, session: str, prompt: str) -> None:
        with self.lock:
            reply = self.get("assistant_message", reply_id)
            if not reply:
                return
            reply.update(status="running", started_at=stamp())
            self.put("assistant_message", reply)
        tools: list[dict[str, str]] = []
        runtime_session = ""

        def observe(notification) -> None:
            if notification.method != "session.event" or notification.payload.get("sessionId") != runtime_session:
                return
            event = notification.payload.get("event") or {}
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if event.get("type") == "tool/call":
                tools.append({"id": str(data.get("callId") or ""), "text": tool_summary(str(data.get("name") or ""), str(data.get("arguments") or "")), "status": "running"})
            elif event.get("type") == "tool/result":
                message = data.get("message") if isinstance(data.get("message"), dict) else {}
                blocks = [b for b in message.get("content") or [] if isinstance(b, dict)]
                source = message.get("source") if isinstance(message.get("source"), dict) else {}
                call = str(source.get("callId") or next((b.get("toolCallId") for b in blocks if b.get("toolCallId")), ""))
                failed = bool(message.get("isError") or data.get("error") or any(b.get("isError") for b in blocks))
                for item in tools:
                    if item["id"] == call or (not call and item["status"] == "running"):
                        item["status"] = "error" if failed else "done"
                        break
            else:
                return
            with self.lock:
                if self._stopping:
                    return
                current = self.get("assistant_message", reply_id)
                if current:
                    current["tools"] = [dict(item) for item in tools]
                    self.put("assistant_message", current)

        try:
            harness = self._assistant_harness()
            # The runtime keeps finished sessions on disk and refuses to recreate an id it already
            # stored, so every runtime process gets its own session and starts from a recap.
            runtime_session = self._runtime_sessions.get(session, "")
            if not runtime_session:
                runtime_session = self._runtime_sessions[session] = f"{session}-{uuid.uuid4().hex[:8]}"
                prompt = self._assistant_recap(session, reply_id) + prompt
            result = harness.run(prompt, session_id=runtime_session, on_notification=observe)
            text, failure = result.final_response, "" if result.finish_reason in (None, "completed") else f"回复未正常结束（{result.finish_reason}）"
        except Exception as exc:  # the SDK raises transport, protocol and runtime errors alike
            harness, self._harness = self._harness, None
            if harness:
                try:
                    harness.close()
                except Exception:
                    pass
            text, failure = "", _clip(exc, 600) or "助手运行失败"
        with self.lock:
            if self._stopping:
                return
            reply = self.get("assistant_message", reply_id)
            if reply:
                reply.update(text=text, tools=tools, status="failed" if failure and not text else "done", error=failure, finished_at=stamp())
                self.put("assistant_message", reply)

    def assistant_task_finished(self, task: dict[str, Any], run: dict[str, Any]) -> None:
        """Hand a finished assistant-dispatched run back to the assistant for a summary."""
        if task.get("created_by") != "assistant" or self._stopping:
            return
        state = "需要用户回复" if run.get("needs_reply") else "已完成，待用户验收" if run["status"] == "Finished" else "失败"
        prompt = (f"[Personal OS 通知] 你派出的任务「{task['title']}」（task_id: {task['id']}）{state}。"
                  "请用 get_task 读取结果，向用户总结：改了什么、需要用户确认或回答什么、下一步建议。")
        try:
            self._enqueue_assistant(prompt, f"任务「{task['title']}」{state}，助手正在整理结果", note=True)
        except ValueError:
            pass

    # ---- MCP tools ----------------------------------------------------

    def mcp_call(self, name: str, args: dict[str, Any]) -> Any:
        if name in ("project_context", "dispatch_task"):
            return getattr(self, "tool_" + name)(args)
        with self.lock:
            return getattr(self, "tool_" + name)(args)

    def _tool_project(self, project_id: Any) -> dict[str, Any]:
        project = self.get("project", project_id) if isinstance(project_id, str) else None
        if not project:
            raise ValueError("项目不存在；先用 list_projects 查看项目 id")
        return project

    def _tool_task(self, task_id: Any) -> dict[str, Any]:
        task = self.get("task", task_id) if isinstance(task_id, str) else None
        if not task or task.get("mission_id"):
            raise ValueError("任务不存在；先用 list_tasks 查看任务 id")
        return task

    @staticmethod
    def _task_brief(task: dict[str, Any]) -> dict[str, Any]:
        return {"id": task["id"], "title": task["title"], "status": task["status"], "runtime": task.get("runtime"),
                "project_id": task.get("project_id"), "created_by": task.get("created_by"), "updated_at": task["updated_at"]}

    def tool_list_projects(self, args: dict[str, Any]) -> dict[str, Any]:
        tasks = [t for t in self.all("task") if not t.get("mission_id") and not t.get("archived_at") and t["status"] in ("Running", "Review")]
        projects = [{"id": p["id"], "name": p["name"], "stage": p.get("stage"), "status": p["status"],
                     "workspace_path": p.get("workspace_path") or None,
                     "open_tasks": [self._task_brief(t) for t in tasks if t.get("project_id") == p["id"]]}
                    for p in self.all("project") if p["status"] != "Completed"]
        runtimes = [{"id": r.id, "label": r.label, "available": bool(r.command_path(self._settings())), "sandboxed": r.sandboxed}
                    for r in RUNTIMES.values() if r.id != "multica"]
        return {"projects": projects, "runtimes": runtimes}

    def _git_state(self, workspace: str) -> dict[str, Any]:
        def git(*args: str) -> str:
            result = subprocess.run(["git", "-C", workspace, *args], capture_output=True, text=True, timeout=20)
            if result.returncode:
                raise ValueError(result.stderr.strip()[:200] or "git 读取失败")
            return result.stdout
        try:
            dirty = [line for line in git("status", "--porcelain").splitlines() if line.strip()]
            return {"branch": git("rev-parse", "--abbrev-ref", "HEAD").strip(), "uncommitted": dirty[:30], "uncommitted_count": len(dirty),
                    "recent_commits": git("log", "--max-count=10", "--format=%h %ad %s", "--date=short").splitlines()}
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            return {"error": _clip(exc, 200) or "不是 git 仓库"}

    def tool_project_context(self, args: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            project = self._tool_project(args.get("project_id"))
            rows = self.db.execute(
                "SELECT type, details, created_at FROM activity WHERE project_id=? AND (type LIKE 'Trace%' OR type IN "
                "('TaskCompleted','AgentRunFinished','AgentRunFailed')) ORDER BY created_at DESC LIMIT 20", (project["id"],)).fetchall()
            recent = [{"at": row["created_at"][:16], "type": row["type"], **{k: _clip(v, 300) for k, v in json.loads(row["details"]).items()
                                                                           if k in ("title", "label", "last_text", "source", "ref")}} for row in rows]
            tasks = [{**self._task_brief(t), "result": _clip(t.get("result"), 600)}
                     for t in self.all("task") if t.get("project_id") == project["id"] and not t.get("mission_id") and not t.get("archived_at")][:10]
            decisions = [{"title": d["title"], "content": _clip(d["content"], 400)} for d in self.all("decision")
                         if d["status"] == "Active" and d.get("project_id") in (None, project["id"])][:15]
            todos = [{"title": t["title"], "planned_date": t.get("planned_date")} for t in self._open_todos() if t.get("project_id") == project["id"]][:15]
            workspace = project.get("workspace_path") or ""
        context = {"project": {k: project.get(k) for k in ("id", "name", "description", "stage", "status", "pulse", "workspace_path")},
                   "recent_work": recent, "tasks": tasks, "decisions": decisions, "todos": todos}
        context["git"] = self._git_state(workspace) if workspace and Path(workspace).is_dir() else {"error": "项目没有有效的工作目录"}
        return context

    def tool_list_tasks(self, args: dict[str, Any]) -> dict[str, Any]:
        tasks = [t for t in self.all("task") if not t.get("mission_id") and not t.get("archived_at")
                 and (not args.get("project_id") or t.get("project_id") == args["project_id"])
                 and (not args.get("status") or t["status"] == args["status"])]
        tasks.sort(key=lambda t: t["updated_at"], reverse=True)
        return {"tasks": [self._task_brief(t) for t in tasks[:30]]}

    def tool_get_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task = self._tool_task(args.get("task_id"))
        runs = [r for r in self.all("agent_run") if r["task_id"] == task["id"]]
        latest = runs[0] if runs else None
        detail = {**self._task_brief(task), "description": _clip(task.get("description"), 2000), "review_status": task.get("review_status"),
                  "assistant_reason": task.get("assistant_reason"), "runs": len(runs)}
        if latest:
            replies = [e["text"] for e in latest.get("transcript") or [] if e.get("type") == "text"]
            detail["latest_run"] = {"status": latest["status"], "agent": latest.get("agent_id"), "needs_reply": bool(latest.get("needs_reply")),
                                    "reply": (replies[-1] if replies else latest.get("result") or "")[-6000:], "error": latest.get("error") or "",
                                    "log_tail": (latest.get("log_tail") or [])[-8:]}
        detail["changed_files"] = [f"{a['change']} {a['name']}" for a in self.all("artifact") if a.get("task_id") == task["id"]][:50]
        return detail

    def tool_dispatch_task(self, args: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            project = self._tool_project(args.get("project_id"))
        workspace = project.get("workspace_path") or ""
        if not args.get("allow_dirty") and workspace and Path(workspace).is_dir():
            git = self._git_state(workspace)
            if git.get("uncommitted_count"):
                raise ValueError(f"工作目录有 {git['uncommitted_count']} 个未提交改动：" + "；".join(git["uncommitted"][:10])
                                 + "。请先告诉用户并询问是否继续，用户同意后再带 allow_dirty=true 调用。")
        with self.lock:
            return self._dispatch(project, args)

    def _dispatch(self, project: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
        reason = required_text(args.get("reason"), "派出理由", 500)
        workspace = project.get("workspace_path") or ""
        if not workspace or not Path(workspace).is_dir():
            raise ValueError(f"项目「{project['name']}」没有有效的本地工作目录")
        if self._workspace_busy(Path(workspace).resolve()):
            raise ValueError("该工作目录已有执行中的任务；同一项目同时只跑一个任务，请等它结束")
        runtime = RUNTIMES.get(args.get("runtime") or "")
        if not runtime or runtime.id == "multica":
            raise ValueError("执行通道无效；可用通道见 list_projects 的 runtimes")
        if not runtime.command_path(self._settings()):
            raise ValueError(f"本机未找到 {runtime.label}，请换一个可用的通道")
        task = self.create_task({"project_id": project["id"], "runtime": runtime.id, "title": args.get("title"),
                                 "description": args.get("description"), "model": args.get("model") or "",
                                 "effort": args.get("effort"), "source": "Agent Suggestion"})
        task.update(created_by="assistant", assistant_reason=reason)
        self.put("task", task)
        try:
            self.start_agent({"task_id": task["id"]})
        except ValueError as exc:
            raise ValueError(f"任务已创建（task_id: {task['id']}），但未能派出：{exc}") from None
        return {"task_id": task["id"], "status": "Running", "message": f"已派给 {runtime.label}，在后台执行；结束后你会收到通知。"}

    def tool_message_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task = self._tool_task(args.get("task_id"))
        run = self.send_agent_message({"task_id": task["id"], "text": args.get("message")})
        return {"task_id": task["id"], "status": "Running", "run_id": run["id"]}

    def tool_handoff(self, args: dict[str, Any]) -> dict[str, Any]:
        task = self._tool_task(args.get("task_id"))
        run = next((r for r in self.all("agent_run") if r["task_id"] == task["id"] and r.get("external_id")), None)
        runtime = RUNTIMES.get((run or {}).get("runtime") or "")
        if not run or not runtime or runtime.remote:
            raise ValueError("这个任务还没有可续接的本机会话；可以让用户在原生客户端里新开对话")
        if task["status"] == "Running":
            raise ValueError("任务仍在执行，等它结束后再交接，避免两边同时改动")
        session = run["external_id"]
        resume = ["resume", session] if runtime.id == "codex" else runtime.resume_args(session)
        command = f"cd {shlex.quote(run['workspace_path'])} && " + shlex.join([runtime.binary, *resume])
        return {"agent": runtime.label, "command": command, "note": "在终端运行即可接着原会话对话；之后在那边的改动不会记到这个任务上。"}
