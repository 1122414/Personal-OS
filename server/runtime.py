"""Agent runtimes: how each agent CLI is launched and how its output is read.

Personal OS owns tasks, runs and review. A runtime only knows its command line
and output format, so adding or replacing an agent never touches that data.
Every run gets its own process group so cancel and timeout also stop the tools
the agent spawned. Agent CLIs without their own write sandbox run under
sandbox-exec, which only lets them write inside the workspace, their own state
directory and the temp directory.
"""

from __future__ import annotations

from copy import copy
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

RUN_TIMEOUT = 3600
STDOUT_LIMIT = 2_000_000
ERROR_LIMIT = 4000
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
OUTSIDE_LIMIT = 50
TRANSCRIPT_ENTRIES = 300
TRANSCRIPT_TEXT = 20000
MODEL_CACHE_SECONDS = 600
_model_cache: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}


def model_name(value: Any) -> str:
    """Empty means the CLI's own default; anything else goes to the model flag as one argument."""
    value = str(value or "").strip()
    if value and (len(value) > 100 or not re.fullmatch(r"[A-Za-z0-9][\w.:/@\[\]+-]*", value)):
        raise ValueError("模型名称无效")
    return value


def discover_models(runtime: "Runtime", executable: str) -> dict[str, Any]:
    """Models the CLI offers, cached for a while because some CLIs have to be asked."""
    key, now = (runtime.id, executable, command_stamp(executable)), time.monotonic()
    cached = _model_cache.get(key)
    if cached and now - cached[0] < MODEL_CACHE_SECONDS:
        return cached[1]
    try:
        found = runtime.models(executable)
    except (OSError, ValueError, subprocess.TimeoutExpired, tomllib.TOMLDecodeError):
        found = {"models": [], "default": ""}
    _model_cache[key] = (now, found)
    return found


def _cli_output(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    return done.stdout + done.stderr


def resolve_command(value: str) -> str | None:
    """A bare name is looked up on PATH; anything with a slash must be an executable file."""
    value = (value or "").strip()
    if not value:
        return None
    if "/" in value:
        path = Path(value).expanduser()
        return str(path) if path.is_file() and os.access(path, os.X_OK) else None
    return shutil.which(value)


def command_stamp(executable):
    if not executable:
        return ""
    try:
        path = Path(executable).resolve()
        info = path.stat()
    except OSError:
        return ""
    return hashlib.sha256(f"{path}:{info.st_size}:{info.st_mtime_ns}".encode()).hexdigest()[:24]


def stop_process(process: Any, sig: int = signal.SIGTERM) -> None:
    try:
        os.killpg(process.pid, sig)
    except (AttributeError, TypeError, ProcessLookupError, PermissionError):
        (process.kill if sig == signal.SIGKILL else process.terminate)()


@dataclass
class Outcome:
    succeeded: bool
    result: str = ""
    error: str = ""
    external_id: str = ""
    outside_writes: list[str] | None = None
    detached: bool = False
    transcript: list[dict[str, str]] | None = None
    incomplete: bool = False


def _sandbox_string(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _regex_literal(text: str) -> str:
    return re.sub(r"([.^$*+?()[\]{}|\\])", r"\\\1", text)


def sandbox_profile(workspace: Path, state_paths: list[str], temporary: Path | None = None) -> str:
    """Deny every file write except the workspace, the agent's own state and temp files."""
    home = str(Path.home().resolve())
    scratch = [temporary] if temporary else [Path(tempfile.gettempdir()), Path("/tmp")]
    allowed = [f"(subpath {_sandbox_string(str(path.resolve()))})" for path in [workspace, *scratch]]
    allowed.append('(regex #"^/dev/")')
    allowed += [f'(regex #"^{_regex_literal(home + "/" + prefix)}")' for prefix in state_paths]
    return f"(version 1)(allow default)(deny file-write*)(allow file-write* {' '.join(allowed)})"


def note_write(state: dict[str, Any], path: Any) -> None:
    """Remember a tool write that targets a path outside the workspace (shown in review)."""
    if not isinstance(path, str) or not path.strip():
        return
    workspace = state["workspace"]
    target = (workspace / Path(path).expanduser()).resolve()
    if target.is_relative_to(workspace):
        return
    outside = state.setdefault("outside_writes", [])
    if str(target) not in outside and len(outside) < OUTSIDE_LIMIT:
        outside.append(str(target))


def say(state: dict[str, Any], text: Any) -> None:
    """Keep the agent's own words, in order, for the conversation view."""
    text = str(text or "").strip()
    entries = state.setdefault("transcript", [])
    if text and len(entries) < TRANSCRIPT_ENTRIES:
        entries.append({"type": "text", "text": text[:TRANSCRIPT_TEXT]})


def tool(state: dict[str, Any], line: str) -> str:
    entries = state.setdefault("transcript", [])
    if line and len(entries) < TRANSCRIPT_ENTRIES:
        entries.append({"type": "tool", "text": line})
    return line


def _brief(value: Any, limit: int = 160) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _tool_line(name: str, arguments: dict[str, Any], state: dict[str, Any]) -> str:
    path = next((arguments.get(key) for key in ("file_path", "path", "notebook_path") if arguments.get(key)), None)
    if re.search(r"write|edit", name, re.I):
        note_write(state, path)
    detail = path or arguments.get("command") or arguments.get("pattern") or arguments.get("description") or ""
    return _brief(f"{name} {detail}".strip())


class Runtime:
    id = ""
    label = ""
    binary = ""
    state_paths: list[str] | None = None
    prompt_in_argv = False
    remote = False
    managed = False
    resumable = False
    model_flag = ""
    model_position = 1

    def for_mission(self):
        # A shared registry instance can serve a manual task while a mission is running.
        instance = copy(self)
        instance.managed = True
        return instance

    @property
    def setting(self) -> str:
        return f"{self.id}_command"

    def command_path(self, settings: dict[str, Any]) -> str | None:
        return resolve_command(settings.get(self.setting) or self.binary)

    @property
    def sandboxed(self) -> bool:
        return self.state_paths is not None

    def command(self, executable: str, workspace: Path, output: Path, prompt: str) -> list[str]:
        raise NotImplementedError

    def resume_args(self, session: str) -> list[str]:
        """Extra arguments that continue an earlier session of this agent."""
        return []

    def turn_command(self, executable: str, workspace: Path, output: Path, prompt: str,
                     session: str = "", model: str = "", keep_session: bool = False) -> list[str]:
        """The whole command line for one turn; ``keep_session`` asks agents that can to save it for a later resume."""
        command = self.command(executable, workspace, output, prompt) + (self.resume_args(session) if session else [])
        if model and self.model_flag:
            command[self.model_position:self.model_position] = [self.model_flag, model]
        return command

    def models(self, executable: str) -> dict[str, Any]:
        """{"models": [{"id", "label"}], "default": id or ""} as far as this machine can tell."""
        return {"models": [], "default": ""}

    def launcher(self, executable: str) -> list[str]:
        """What has to run the executable when it cannot run on its own."""
        return []

    def run(self, executable: str, prompt: str, workspace: Path, on_start: Callable[[Any], None],
            on_log: Callable[[str], None], settings: dict[str, Any], external_id: str = "", rerun: bool = False,
            on_external_id: Callable[[str], None] = lambda _: None, session: str = "",
            on_transcript: Callable[[list[dict[str, str]]], None] = lambda _: None, model: str = "",
            keep_session: bool = False) -> Outcome:
        return execute(self, executable, prompt, workspace, on_start, on_log, session, on_transcript, model, keep_session)

    def progress(self, line: str, state: dict[str, Any]) -> str | None:
        """Turn one stdout line into a log line; may record result/error/external_id in state."""
        return line.strip() or None

    def result(self, state: dict[str, Any], stdout: str, output: Path) -> str:
        return state.get("result") or stdout


class StructuredRuntime(Runtime):
    """Startup events and diagnostic text do not constitute an answer."""

    def result(self, state, stdout, output):
        return state.get("result") or ""


class CodexRuntime(StructuredRuntime):
    """codex exec --json: one event per line. Agent tasks keep the session so the next turn can ``exec resume`` it;
    resume has no -s/-C, so the sandbox goes in as config and the working directory is the process cwd."""
    id, label, binary = "codex", "Codex", "codex"
    model_flag, model_position = "-m", 2
    resumable = True

    def command(self, executable: str, workspace: Path, output: Path, prompt: str) -> list[str]:
        return [executable, "exec", "--ephemeral", "--skip-git-repo-check", "-s", "workspace-write",
                "-C", str(workspace), "--json", "-o", str(output), "-"]

    def turn_command(self, executable: str, workspace: Path, output: Path, prompt: str,
                     session: str = "", model: str = "", keep_session: bool = False) -> list[str]:
        models = ["-m", model] if model else []
        if session:
            return [executable, "exec", "resume", *models, "--skip-git-repo-check", "-c", 'sandbox_mode="workspace-write"',
                    "--json", "-o", str(output), session, "-"]
        command = self.command(executable, workspace, output, prompt)
        if keep_session:
            command.remove("--ephemeral")
        return [*command[:2], *models, *command[2:]]

    def progress(self, line: str, state: dict[str, Any]) -> str | None:
        event = _json(line)
        if event is None:
            return _brief(line) or None
        kind, item = event.get("type"), event.get("item") or {}
        if kind == "thread.started":
            state["external_id"] = event.get("thread_id") or state.get("external_id")
            return None
        if kind == "turn.failed":
            state["error"] = (event.get("error") or {}).get("message") or "Codex 执行失败"
            return _brief(state["error"])
        if kind == "error":
            return _brief(event.get("message"))
        if kind != "item.completed":
            return None
        if item.get("type") == "agent_message" and item.get("text"):
            state["result"] = item["text"]
            say(state, item["text"])
            return _brief(item["text"])
        if item.get("type") == "command_execution":
            return tool(state, _tool_line("Bash", {"command": item.get("command") or ""}, state))
        if item.get("type") == "file_change":
            return " · ".join(tool(state, _tool_line("Edit", {"path": change.get("path") or ""}, state)) for change in item.get("changes") or []) or None
        if item.get("type") in ("mcp_tool_call", "web_search"):
            return tool(state, _brief(f"{item['type']} {item.get('tool') or item.get('query') or ''}"))
        return None

    def result(self, state: dict[str, Any], stdout: str, output: Path) -> str:
        return (output.read_text(encoding="utf-8") if output.exists() else "") or state.get("result") or ""

    def models(self, executable: str) -> dict[str, Any]:
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        cache = home / "models_cache.json"
        listed = json.loads(cache.read_text(encoding="utf-8")).get("models", []) if cache.is_file() else []
        config = home / "config.toml"
        default = tomllib.loads(config.read_text(encoding="utf-8")).get("model", "") if config.is_file() else ""
        return {"models": [{"id": m["slug"], "label": m.get("display_name") or m["slug"]} for m in listed
                           if m.get("slug") and m.get("visibility") != "hide"], "default": default}


class KimiRuntime(StructuredRuntime):
    """kimi -p stream-json: one JSON message per line; the prompt must be an argument."""
    id, label, binary = "kimi", "Kimi", "kimi"
    state_paths = [".kimi-code/"]
    prompt_in_argv = True
    resumable = True
    model_flag = "-m"

    def command(self, executable: str, workspace: Path, output: Path, prompt: str) -> list[str]:
        return [executable, "--output-format", "stream-json", "-p", prompt]

    def models(self, executable: str) -> dict[str, Any]:
        config = Path.home() / ".kimi-code" / "config.toml"
        settings = tomllib.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}
        return {"models": [{"id": name, "label": name} for name in settings.get("models") or {}], "default": settings.get("default_model", "")}

    def resume_args(self, session: str) -> list[str]:
        return ["-S", session]

    def progress(self, line: str, state: dict[str, Any]) -> str | None:
        event = _json(line)
        if event is None:
            return _brief(line) or None
        if event.get("type") == "session.resume_hint":
            state["external_id"] = event.get("session_id") or state.get("external_id")
            return None
        if event.get("role") == "assistant":
            parts = []
            state["result"] = ""
            if isinstance(event.get("content"), str) and event["content"].strip():
                if not event.get("tool_calls"):
                    state["result"] = event["content"]
                say(state, event["content"])
                parts.append(_brief(event["content"]))
            for call in event.get("tool_calls") or []:
                function = call.get("function") or {}
                arguments = _json(function.get("arguments") or "") or {}
                parts.append(tool(state, _tool_line(function.get("name") or "工具", arguments, state)))
            return " · ".join(parts) or None
        if event.get("role") == "tool":
            return _brief(f"↳ {event.get('content')}")
        return None


class ClaudeRuntime(StructuredRuntime):
    """claude -p stream-json. Edits are auto-accepted and Bash is allowed; sandbox-exec keeps both inside the workspace."""
    id, label, binary = "claude", "Claude Code", "claude"
    state_paths = [".claude"]
    resumable = True
    model_flag = "--model"

    def command(self, executable: str, workspace: Path, output: Path, prompt: str) -> list[str]:
        return [executable, "-p", "--output-format", "stream-json", "--verbose",
                "--allowed-tools", "Bash", "--permission-mode", "acceptEdits"]

    def resume_args(self, session: str) -> list[str]:
        return ["-r", session]

    def models(self, executable: str) -> dict[str, Any]:
        return {"models": [{"id": alias, "label": alias} for alias in ("sonnet", "opus", "haiku")], "default": ""}

    def progress(self, line: str, state: dict[str, Any]) -> str | None:
        event = _json(line)
        if event is None:
            return _brief(line) or None
        kind, subtype = event.get("type"), event.get("subtype")
        if event.get("session_id"):
            state["external_id"] = event["session_id"]
        if kind == "system" and subtype == "init":
            return f"已启动 · {event.get('model') or '默认模型'}"
        if kind == "system" and subtype == "api_retry":
            return f"接口重试 {event.get('attempt')}/{event.get('max_retries')}（{event.get('error_status') or event.get('error')}）"
        if kind == "assistant":
            parts = []
            for item in (event.get("message") or {}).get("content") or []:
                if item.get("type") == "text" and item.get("text"):
                    state["last_text"] = item["text"]
                    say(state, item["text"])
                    parts.append(_brief(item["text"]))
                elif item.get("type") == "tool_use":
                    parts.append(tool(state, _tool_line(item.get("name") or "工具", item.get("input") or {}, state)))
            return " · ".join(parts) or None
        if kind == "result":
            state["result"] = event.get("result") or state.get("last_text") or ""
            if event.get("is_error"):
                state["error"] = event.get("result") or state.get("last_text") or f"{self.label} 执行失败"
            return None
        return None


class GlmRuntime(ClaudeRuntime):
    """Only a separately configured GLM Coding Plan launcher using the Claude Code protocol."""
    id, label, binary = "glm", "GLM", "GLM 专用启动器的绝对路径"
    state_paths = [".claude-glm/"]

    def command_path(self, settings):
        value = settings.get(self.setting) or ""
        dedicated = resolve_command(value) if value.startswith("/") else None
        if not dedicated:
            return None
        standard = resolve_command(settings.get("claude_command") or "claude")
        if standard and Path(standard).resolve() == Path(dedicated).resolve():
            return None
        return dedicated

    def models(self, executable):
        return {"models": [], "default": ""}


class AntigravityRuntime(StructuredRuntime):
    """Antigravity CLI print-mode contract. Never silently use a Gemini API key as a fallback."""
    id, label, binary = "gemini", "Gemini · Antigravity", "agy"
    state_paths = [".gemini/antigravity-cli/"]
    resumable = True
    model_flag = "--model"
    prompt_in_argv = True

    def command(self, executable, workspace, output, prompt):
        return [executable, "--sandbox", "--output-format", "json", "-p", prompt]

    def resume_args(self, session):
        return ["--conversation", session]

    def progress(self, line, state):
        event = _json(line)
        if not event or not isinstance(event.get("status"), str):
            return None
        session = event.get("conversation_id")
        if isinstance(session, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,199}", session):
            state["external_id"] = session
        response = event.get("response")
        if event["status"] != "SUCCESS" or not isinstance(response, str) or not response.strip():
            state["error"] = str(event.get("error") or "Antigravity 未返回有效结果")[:ERROR_LIMIT]
            return "执行失败"
        state["result"] = response
        say(state, response)
        return _brief(response)

    def result(self, state, stdout, output):
        if "result" not in state and "error" not in state:
            state["error"] = "Antigravity 返回格式未识别，请检查 CLI 版本"
        return state.get("result", "")


class WorkBuddyRuntime(ClaudeRuntime):
    """CodeBuddy CLI bundled with WorkBuddy; same print-mode flags and stream-json as Claude Code."""
    id, label, binary = "workbuddy", "WorkBuddy", "codebuddy"
    bundled = "/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy"
    state_paths = [".codebuddy"]

    def command_path(self, settings: dict[str, Any]) -> str | None:
        return resolve_command(settings.get(self.setting) or "") or resolve_command(self.bundled) or resolve_command(self.binary)

    def launcher(self, executable: str) -> list[str]:
        """The CLI is a ``#!/usr/bin/env node`` script; inside the app it runs on the app's own Electron,
        because a client opened from Finder usually has no node on PATH."""
        path = Path(executable)
        app = next((parent for parent in path.parents if parent.suffix == ".app"), None)
        electron = app / "Contents" / "MacOS" / "Electron" if app else None
        if electron and electron.is_file() and os.access(electron, os.X_OK):
            return ["/usr/bin/env", "ELECTRON_RUN_AS_NODE=1", str(electron)]
        return []

    def command(self, executable: str, workspace: Path, output: Path, prompt: str) -> list[str]:
        return [executable, "-p", "--output-format", "stream-json", "--verbose",
                "--allowedTools", "Bash", "--permission-mode", "acceptEdits"]

    def models(self, executable: str) -> dict[str, Any]:
        listed = re.search(r"Currently supported: \(([^)]*)\)", _cli_output(*self.launcher(executable), executable, "--help"))
        names = [name.strip() for name in listed.group(1).split(",") if name.strip()] if listed else []
        return {"models": [{"id": name, "label": name} for name in names], "default": ""}


class CursorRuntime(StructuredRuntime):
    """cursor-agent -p stream-json: one line per complete message. --force lets it run shell commands; sandbox-exec keeps writes inside the workspace."""
    id, label, binary = "cursor", "Cursor", "cursor-agent"
    state_paths = [".cursor/"]
    prompt_in_argv = True
    resumable = True
    model_flag = "--model"

    def command(self, executable: str, workspace: Path, output: Path, prompt: str) -> list[str]:
        flags = ["--sandbox", "enabled"] if self.managed else ["--force", "--trust", "--sandbox", "disabled"]
        return [executable, "-p", "--output-format", "stream-json", *flags, "--workspace", str(workspace), prompt]

    def resume_args(self, session: str) -> list[str]:
        return ["--resume", session]

    def models(self, executable: str) -> dict[str, Any]:
        models, default = [], ""
        for line in _cli_output(executable, "models").splitlines():
            found = re.fullmatch(r"(\S+) - (.+)", line.replace("\u200b", "").strip())
            if found:
                models.append({"id": found[1], "label": found[2].strip()})
                if "(default)" in found[2]:
                    default = found[1]
        return {"models": models, "default": default}

    def progress(self, line: str, state: dict[str, Any]) -> str | None:
        event = _json(line)
        if event is None:
            return _brief(line) or None
        kind, subtype = event.get("type"), event.get("subtype")
        if event.get("session_id"):
            state["external_id"] = event["session_id"]
        if kind == "system" and subtype == "init":
            return f"已启动 · {event.get('model') or '默认模型'}"
        if kind == "assistant":
            parts = []
            for item in (event.get("message") or {}).get("content") or []:
                if item.get("type") == "text" and item.get("text"):
                    state["last_text"] = item["text"]
                    say(state, item["text"])
                    parts.append(_brief(item["text"]))
            return " · ".join(parts) or None
        if kind == "tool_call" and subtype == "started":
            name, call = next(iter((event.get("tool_call") or {}).items()), ("工具", {}))
            if name == "function":
                name, arguments = call.get("name") or "工具", _json(call.get("arguments") or "") or {}
            else:
                name, arguments = name.removesuffix("ToolCall"), call.get("args") or {}
            return tool(state, _tool_line(name, arguments, state))
        if kind == "result":
            # result concatenates every message without separators; the last message reads better.
            state["result"] = state.get("last_text") or event.get("result") or ""
            if event.get("is_error"):
                state["error"] = event.get("result") or "Cursor 执行失败"
        return None


class MulticaHandle:
    """Stands in for a process: cancel asks the Multica server to stop; detach only stops polling."""

    def __init__(self, base: list[str]):
        self.base, self.issue, self.task = base, "", ""
        self.cancelled, self.detached, self.wake = threading.Event(), threading.Event(), threading.Event()

    def poll(self) -> int | None:
        return 0 if self.cancelled.is_set() or self.detached.is_set() else None

    def terminate(self) -> None:
        if self.cancelled.is_set():
            return
        self.cancelled.set()
        self.wake.set()
        if self.task:
            threading.Thread(target=_multica, args=(self.base, "issue", "cancel-task", self.task, "--issue", self.issue), daemon=True).start()

    kill = terminate

    def detach(self) -> None:
        self.detached.set()
        self.wake.set()


def _multica(base: list[str], *args: str, stdin: str | None = None) -> Any:
    done = subprocess.run([*base, *args, "--output", "json"], input=stdin, capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise RuntimeError(_brief(done.stderr or done.stdout, 300) or f"退出码 {done.returncode}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def _items(value: Any, *keys: str) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        value = next((value[key] for key in keys if isinstance(value.get(key), list)), [])
    return [item for item in value or [] if isinstance(item, dict)]


class MulticaRuntime(Runtime):
    """Open-source Multica, driven only through its CLI JSON output.

    The JSON field names below come from hand-written samples and have not yet
    been checked against a real Multica server.
    """
    id, label, binary = "multica", "Multica", "multica"
    remote = True
    poll_seconds = 5.0
    DONE = {"completed", "complete", "succeeded", "success", "done", "finished"}
    FAILED = {"failed", "error", "errored", "cancelled", "canceled", "timeout", "timed_out"}

    def command_path(self, settings: dict[str, Any]) -> str | None:
        if not (settings.get("multica_agent") or "").strip():
            return None
        return resolve_command(settings.get(self.setting) or "")

    def run(self, executable, prompt, workspace, on_start, on_log, settings, external_id="", rerun=False, on_external_id=lambda _: None, session="", on_transcript=lambda _: None, model="", keep_session=False):
        base = [executable, *(["--profile", settings["multica_profile"]] if settings.get("multica_profile") else [])]
        handle = MulticaHandle(base)
        handle.issue = external_id
        on_start(handle)
        state: dict[str, Any] = {"workspace": workspace.resolve()}
        try:
            seen: set[str] = set()
            if rerun and external_id:
                seen = {str(item.get("id")) for item in _items(_multica(base, "issue", "runs", external_id), "runs", "data", "items")}
                _multica(base, "issue", "rerun", external_id)
                on_log(f"已请求 Multica 重跑 {external_id}")
            elif not external_id:
                title = prompt.splitlines()[0].removeprefix("任务：").strip()[:200] or "Personal OS 任务"
                created = _multica(base, "issue", "create", "--title", title, "--description-stdin",
                                   "--assignee", settings["multica_agent"], stdin=f"{prompt}\n\nPersonal OS 本地工作目录：{workspace}")
                handle.issue = str((created or {}).get("id") or "")
                if not handle.issue:
                    raise RuntimeError("Multica 没有返回 issue 编号")
                on_external_id(handle.issue)
                on_log(f"已创建 Multica issue {(created or {}).get('identifier') or handle.issue}，指派给 {settings['multica_agent']}")
            return self._follow(base, handle, seen, state, on_log, on_transcript)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            return Outcome(False, error=f"Multica 调用失败：{exc}", external_id=handle.issue)

    def _follow(self, base, handle, seen, state, on_log, on_transcript=lambda _: None) -> Outcome:
        since, deadline, issue = 0, time.monotonic() + RUN_TIMEOUT, handle.issue
        while True:
            if handle.detached.is_set():
                return Outcome(False, external_id=issue, detached=True)
            if handle.cancelled.is_set():
                return Outcome(False, error="已取消 Multica 执行", external_id=issue)
            runs = [item for item in _items(_multica(base, "issue", "runs", issue), "runs", "data", "items") if str(item.get("id")) not in seen]
            task = max(runs, key=lambda item: str(item.get("created_at") or item.get("started_at") or ""), default=None)
            if task:
                if handle.task != str(task.get("id")):
                    handle.task, since = str(task.get("id")), 0
                for message in _items(_multica(base, "issue", "run-messages", handle.task, "--issue", issue, "--since", str(since)), "messages", "data", "items"):
                    since = max(since, int(message.get("seq") or message.get("sequence") or since))
                    count = len(state.get("transcript") or [])
                    text = self._message(message, state)
                    if text:
                        on_log(text)
                    if len(state.get("transcript") or []) != count:
                        on_transcript(list(state["transcript"]))
                status = str(task.get("status") or "").lower()
                extra = {"external_id": issue, "outside_writes": state.get("outside_writes"), "transcript": state.get("transcript")}
                if status in self.DONE:
                    return Outcome(True, result=state.get("result") or str(task.get("result") or ""), **extra)
                if status in self.FAILED:
                    return Outcome(False, error=str(task.get("error") or f"Multica 执行结束：{status}"), result=state.get("result", ""), **extra)
            if time.monotonic() > deadline:
                handle.terminate()
                return Outcome(False, error="Multica 执行超时", external_id=issue)
            handle.wake.wait(self.poll_seconds)

    @staticmethod
    def _message(message: dict[str, Any], state: dict[str, Any]) -> str | None:
        kind = str(message.get("type") or message.get("kind") or "").lower()
        text = message.get("content") or message.get("text") or message.get("output") or ""
        name = message.get("tool") or message.get("tool_name") or message.get("name")
        if name and "result" not in kind:
            return tool(state, _tool_line(str(name), message.get("input") if isinstance(message.get("input"), dict) else {}, state))
        if kind in ("text", "assistant", "message", "final", "result") and text:
            state["result"] = str(text)
            if not name:
                say(state, text)
        return _brief(f"↳ {text}" if "result" in kind and name else text) or None


def _json(text: str) -> Any:
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


RUNTIMES: dict[str, Runtime] = {runtime.id: runtime for runtime in (CodexRuntime(), KimiRuntime(), AntigravityRuntime(), GlmRuntime(), CursorRuntime(), WorkBuddyRuntime(), ClaudeRuntime(), MulticaRuntime())}


def execute(runtime: Runtime, executable: str, prompt: str, workspace: Path,
            on_start: Callable[[Any], None], on_log: Callable[[str], None], session: str = "",
            on_transcript: Callable[[list[dict[str, str]]], None] = lambda _: None, model: str = "",
            keep_session: bool = False) -> Outcome:
    """Run one agent turn to completion, streaming log lines; never raises for agent failures."""
    workspace = workspace.resolve()
    state: dict[str, Any] = {"workspace": workspace}
    with tempfile.TemporaryDirectory(prefix="personal-os-run-") as temp:
        output = Path(temp) / "result.txt"
        command = runtime.launcher(executable) + runtime.turn_command(executable, workspace, output, prompt, session, model, keep_session)
        options = {}
        if runtime.sandboxed:
            if not Path(SANDBOX_EXEC).is_file():
                return Outcome(False, error=f"本机缺少 sandbox-exec，无法把 {runtime.label} 限制在工作目录内，已拒绝执行")
            scratch = Path(temp) if runtime.managed else None
            if scratch:
                options["env"] = {**os.environ, "TMPDIR": str(scratch) + "/"}
            command = [SANDBOX_EXEC, "-p", sandbox_profile(workspace, runtime.state_paths or [], scratch), *command]
        try:
            process = subprocess.Popen(command, cwd=str(workspace),
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, start_new_session=True, **options)
        except OSError as exc:
            return Outcome(False, error=str(exc))
        on_start(process)
        timed_out = threading.Event()

        def expire() -> None:
            timed_out.set()
            stop_process(process, signal.SIGKILL)

        errors: list[str] = []

        def drain() -> None:
            for line in process.stderr:
                errors.append(line)
                del errors[:-200]
                if line.strip():
                    on_log(line.strip())

        timer = threading.Timer(RUN_TIMEOUT, expire)
        timer.daemon = True
        timer.start()
        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        lines, size = [], 0
        try:
            try:
                process.stdin.write("" if runtime.prompt_in_argv else prompt)
                process.stdin.close()
            except OSError:
                pass
            for line in process.stdout:
                if size < STDOUT_LIMIT:
                    lines.append(line)
                    size += len(line)
                count = len(state.get("transcript") or [])
                text = runtime.progress(line, state)
                if text:
                    on_log(text)
                if len(state.get("transcript") or []) != count:
                    on_transcript(list(state["transcript"]))
            process.wait()
        finally:
            timer.cancel()
        reader.join(5)
        for stream in (process.stdout, process.stderr):
            getattr(stream, "close", lambda: None)()
        extra = {"external_id": str(state.get("external_id") or ""), "outside_writes": state.get("outside_writes"), "transcript": state.get("transcript")}
        if timed_out.is_set():
            return Outcome(False, error=f"{runtime.label} 执行超时", **extra)
        result = runtime.result(state, "".join(lines), output)
        if process.returncode == 0 and not state.get("error"):
            if isinstance(runtime, StructuredRuntime) and (not isinstance(result, str) or not result.strip()):
                return Outcome(False, error=f"{runtime.label} 结束但未收到有效回复，请核对执行记录", incomplete=True, **extra)
            return Outcome(True, result=result, **extra)
        error = state.get("error") or "".join(errors)[-ERROR_LIMIT:].strip() or f"{runtime.label} 执行失败"
        return Outcome(False, result=result, error=error[-ERROR_LIMIT:], **extra)
