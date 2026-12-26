"""Channel choices for private dialogue and structured supervision. No project is mounted here."""
from __future__ import annotations

import json
import re
import signal
import tempfile
import threading
from pathlib import Path

from .codex_learning import LearningCancelled
from .runtime import RUNTIMES, kimi_storage_error, login_failure, model_choice, stop_process


class PartnerError(ValueError):
    def __init__(self, message: str, reason: str = "failed"):
        super().__init__(message)
        self.reason = reason


def login_message(rid: str, label: str) -> str:
    if rid == "cursor":
        return f"{label} CLI 登录已失效，请在终端运行 cursor-agent login 后重试"
    if rid == "workbuddy":
        return f"{label} CLI 尚未登录或登录已失效，请在 WorkBuddy / CodeBuddy CLI 执行 /login 后重试"
    return f"{label} 登录已失效，请先在原客户端重新登录后重试"


def defaults(settings, partner):
    saved = settings.get("partner_models", {}).get(partner)
    return saved or {"runtime": "codex", **settings.get("model_defaults", {}).get("codex", {})}


def checked(rid, model, effort):
    client = RUNTIMES.get(rid) if isinstance(rid, str) else None
    if not client or client.remote or rid == "claude":
        raise ValueError("请选择已授权的本机伙伴通道。Claude 请使用 Cursor 内的模型。")
    return {"runtime": rid, **model_choice(client, model, effort)}


def resolve(settings, partner, payload, prefix="partner_"):
    base = defaults(settings, partner)
    rid = payload.get(prefix + "runtime", base["runtime"])
    if rid != base["runtime"]:
        base = {}
    keys = ("model", "effort") if prefix == "partner_" else (prefix + "model", prefix + "effort")
    model = payload.get(keys[0], base.get("model"))
    effort = payload.get(keys[1], base.get("effort") if model == base.get("model") else "")
    return checked(rid, model, effort)


def one_turn(question, settings):
    """Only a leading, explicit owner instruction may choose a different channel for this message."""
    match = re.match(r"^(?:晴|砚)?[，, ]*(?:这次|本次|这条|临时)?你(?:这次|本次|临时)?(?:改用|切到|使用|用)\s*"
                     r"(Cursor|Codex|Kimi|WorkBuddy|GLM|Antigravity|Gemini|Claude|Opus)"
                     r"\s*(?:里的|的|内的)?\s*([^，,。\n？?！!]{0,100})[，,]\s*(.+)$", question, re.I | re.S)
    if not match:
        return None
    channel, name, body = match.groups()
    key = channel.lower()
    if key in {"claude", "opus"}:
        name = channel + " " + name
        key = "cursor"
    if key == "antigravity":
        key = "gemini"
    preset = settings.get("model_defaults", {}).get(key, {})
    effort = preset.get("effort", "")
    if level := re.search(r"(?:^|\s)(minimal|low|medium|high|xhigh|max|ultra|persistent|持续模式)$", name, re.I):
        effort = "persistent" if level[1] == "持续模式" else level[1].lower()
        name = name[:level.start()]
    name = name.strip()
    model = preset.get("model", "")
    if name:
        def compact(text):
            return re.sub(r"[\s_.-]", "", text.lower())
        candidates = [model] + [r["model"] for r in settings.get("partner_models", {}).values() if r["runtime"] == key]
        match_id = next((m for m in candidates if m and compact(name) == compact(m)), None)
        if not match_id and (" " in name or name.lower() in ("opus", "claude")):
            raise ValueError("请在输入框选择具体的伙伴模型，未切换通道。")
        model = match_id or name
    return checked(key, model, effort), body


def command(store, route):
    rid = route["runtime"]
    executable = store.codex_command() if rid == "codex" else RUNTIMES[rid].command_path(store._settings())
    if not executable:
        raise ValueError(f"未找到本机 {RUNTIMES[rid].label}。请先核对伙伴通道，未自动更换。")
    return executable


def turn(codex, route, executable, cancel, rules, prompt, receive, schema=None, files=()):
    """Only the service consumes structured decisions. Non-Codex clients run in a fresh disposable directory."""
    if cancel.is_set():
        raise LearningCancelled()
    rid = route.get("runtime", "codex")
    kwargs = {k: route[k] for k in ("model", "effort") if route.get(k)}
    if files:
        kwargs["files"] = files
    if rid == "codex" and not route.get("chatgpt"):
        return codex(executable, cancel, rules, prompt, receive, *([schema] if schema else []), **kwargs)
    client = RUNTIMES[rid].for_mission()
    if rid == "codex":
        # exec can ignore a custom provider for this turn without changing normal app-server chats.
        client.chatgpt = True
        client.read_only = True
    finished = threading.Event()

    def watch(proc):
        while not finished.wait(0.12):
            if cancel.is_set():
                stop_process(proc, signal.SIGKILL)
                return

    def capture(proc):
        threading.Thread(target=watch, args=(proc,), daemon=True).start()

    if schema:
        rules += "\n只回复符合以下 JSON Schema 的单个对象，不能加解释或 Markdown。\n" + json.dumps(schema, ensure_ascii=False)
    body = rules + "\n只处理提供的材料。不得使用工具、读写文件、访问其他会话或执行命令。\n\n" + prompt
    with tempfile.TemporaryDirectory(prefix="pos-partner-") as directory:
        try:
            answer = client.run(executable, body, Path(directory), capture, lambda _: None, {}, **kwargs)
        finally:
            finished.set()
        if cancel.is_set():
            raise LearningCancelled()
        if not answer.succeeded:
            if rid == "kimi" and (hint := kimi_storage_error(answer.error)):
                raise PartnerError(hint, reason="storage")
            if login_failure(answer.error):
                raise PartnerError(login_message(rid, client.label), reason="login")
            raise PartnerError(f"{client.label} 未能完成回复，请检查本机登录、额度和连接后重试", reason="failed")
        if answer.outside_writes or answer.incomplete or not answer.result.strip():
            raise PartnerError(f"{client.label} 未返回完整回复，请稍后重试", reason="incomplete")
        if any(t.get("type") == "tool" for t in answer.transcript or []):
            raise PartnerError("伙伴对话不接受工具执行结果", reason="tool")
        content = answer.result.strip()
        if schema and (match := re.fullmatch(r"\x60{3}(?:json)?\s*(.+?)\s*\x60{3}", content, re.S)):
            content = match[1]
        receive("message", {"id": "answer", "text": content})


def collect(codex, route, exe, cancel, rules, prompt, schema=None, files=()):
    parts = {}

    def receive(kind, value):
        if kind == "message" and value.get("phase") != "commentary":
            parts[value["id"]] = value["text"]

    turn(codex, route, exe, cancel, rules, prompt, receive, schema, files)
    text = "\n\n".join(parts.values()).strip()
    if not text or len(text) > 80000:
        raise ValueError("伙伴未返回长度有效的文字")
    return text
