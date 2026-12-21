"""Kimi Code ACP input for images. Print mode otherwise receives only a path."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import re
import subprocess


def prompt_turn(process, workspace: Path, prompt, files, session, model, effort):
    """One image or document turn over stdio. The runtime owns timeout, sandbox and cancellation."""
    sequence, parts = 0, []

    def send(message):
        process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n")
        process.stdin.flush()

    def request(method, **params):
        nonlocal sequence
        sequence += 1
        send({"id": sequence, "method": method, "params": params})
        for raw in process.stdout:
            event = json.loads(raw)
            if "method" in event:
                if "id" in event:
                    # The noninteractive runner never approves extra client capabilities.
                    if event["method"] == "session/request_permission":
                        send({"id": event["id"], "result": {"outcome": {"outcome": "cancelled"}}})
                    else:
                        send({"id": event["id"], "error": {"code": -32601, "message": "Unsupported method"}})
                    continue
                if method == "session/prompt" and event["method"] == "session/update":
                    body = event.get("params", {})
                    update = body.get("update", {})
                    content = update.get("content", {})
                    if (body.get("sessionId") == key and update.get("sessionUpdate") == "agent_message_chunk"
                            and content.get("type") == "text"):
                        parts.append(content["text"])
                continue
            if event.get("id") != sequence or not isinstance(event.get("result"), dict):
                raise ValueError("Kimi 未确认当前操作")
            return event["result"]
        raise ValueError("Kimi 通道提前结束")

    try:
        caps = request("initialize", protocolVersion=1, clientCapabilities={},
                       clientInfo={"name": "Personal OS", "version": "0.2.2"})["agentCapabilities"]
        images = [f for f in files if f.meta["mime"].startswith("image/")]
        if images and not caps.get("promptCapabilities", {}).get("image"):
            raise ValueError("此 Kimi 客户端不支持图片")
        args = {"cwd": str(workspace), "mcpServers": []}
        opened = (request("session/resume", sessionId=session, **args) if session
                  else request("session/new", **args))
        key = session or opened["sessionId"]
        if not re.fullmatch(r"[\w.-]{1,160}", key, re.ASCII):
            raise ValueError("未识别的 Kimi 会话")
        options = opened.get("configOptions", [])
        for field, value in (("model", model), ("thinking", effort)):
            if not value:
                continue
            if not any(o["id"] == field and o["currentValue"] == value for o in options):
                options = request("session/set_config_option", sessionId=key, configId=field,
                                  value=value)["configOptions"]
                if not any(o["id"] == field and o["currentValue"] == value for o in options):
                    raise ValueError("Kimi 未采用指定模型或思考强度")
        content = [{"type": "text", "text": prompt}]
        content.extend({"type": "image", "mimeType": f.meta["mime"], "data": base64.b64encode(f.body).decode("ascii")}
                       for f in images)
        result = request("session/prompt", sessionId=key, prompt=content)
        if result.get("stopReason") != "end_turn" or not "".join(parts).strip():
            raise ValueError("未收到完整的 Kimi 回复")
        return key, "".join(parts)
    finally:
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
