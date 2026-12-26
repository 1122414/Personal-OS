"""Dependency-free MCP stdio endpoint. Talks only to a private Personal OS socket."""
from __future__ import annotations

import argparse
import json
import os
import socket
import stat
import sys
import time
from pathlib import Path

CLIENTS = ("codex", "cursor", "antigravity")
SOCKET = "partners.sock"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
LIMIT = 64 * 1024
STRING = {"type": "string", "minLength": 1}
GOAL = {"type": "string", "minLength": 1, "maxLength": 6000}
REQUEST = {**STRING, "pattern": "^[A-Za-z0-9_.-]{8,100}$", "description": "本次唯一编号。重试必须使用原编号。"}
WAIT = {"type": "integer", "minimum": 0, "maximum": 20, "description": "最多等待几秒。超时可重试相同请求。"}
OFFSET = {"type": "integer", "minimum": 0}
START = {"request_id": REQUEST, "goal": GOAL, "first": STRING, "reviewer": STRING, "fix_by": STRING,
         "authority": {"type": "string", "enum": ["A", "B", "C", "D"]},
         "intent": {"type": "string", "enum": ["delegate", "consult", "review", "help"]}}
CLAIM = {"run_id": STRING, "claim_id": REQUEST, "revision": {"type": "integer", "minimum": 1}}
TEXTS = {"type": "array", "maxItems": 8, "items": {"type": "object", "additionalProperties": False,
         "properties": {"path": STRING, "text": {"type": "string"}}, "required": ["path", "text"]}}
ASK = ("接收一个目标。consult 只讨论提供的文字，delegate 交办，review 请 first 独立审核，help 请 first 先排查。"
       "A 仅指定执行者，B 指定主力，C 指定首步，D 全权。角色用 partner_status 返回的通道 ID。"
       "review 时可按用户明确指定的修订人填写 fix_by，只有收到反例才交给该执行者，并交回原审核方。"
       "仅在用户明确要求后使用，不转发私聊、凭据或个人资料。请持续用 mission_status 获取交付。")


def tool(name, description, properties, required=()):
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "properties": properties, "additionalProperties": False, "required": list(required)}}


TOOLS = [
    tool("partner_status", "检查此客户端有无 Personal OS 临时授权、可选通道和当前任务，不会启动模型。", {}),
    tool("ask_qing", "由晴·海风" + ASK, START, ("goal", "request_id")),
    tool("ask_yan", "由砚·观潮" + ASK, START, ("goal", "request_id")),
    tool("mission_status", "获取由本会话提交的目标、最新回执、需判断的问题和结果，跟进同一 id。",
         {"id": STRING, "wait_seconds": WAIT, "offset": OFFSET}, ("id",)),
    tool("follow_up", "仅在用户明确追加时补充此目标，最多两次。不用于轮询。",
         {"id": STRING, "version": {"type": "integer", "minimum": 1}, "text": STRING,
          "request_id": REQUEST}, ("id", "version", "text", "request_id")),
    tool("claim_work", "作为指定执行者接手当前分工，重复等待用相同 claim_id。未领取不可称已执行。请用 return_work 回交。",
         {"claim_id": REQUEST, "wait_seconds": WAIT}, ("claim_id",)),
    tool("read_work", "仅查看本次领取的隔离副本。省略 path 列文件，指定相对路径读 UTF-8 文本。"
         "耗时工作可附 progress 汇报当前阶段并检查负责人提醒。只报告实际进展。",
         {**CLAIM, "path": STRING, "offset": OFFSET,
          "progress": {"type": "string", "enum": ["inspecting", "working", "checking"]}}, CLAIM),
    tool("return_work", "回交本次领取的结果。独立复核的 result 是含 verdict 和 reason 的 JSON 字符串。"
         "仅写入角色可附带完整 UTF-8 文本文件，禁止自行写入源项目。", {**CLAIM, "result": STRING,
         "digest": STRING, "files": TEXTS}, (*CLAIM, "result", "digest")),
    tool("read_delivery", "发起者核对已交付副本的文本，省略 path 列文件。不可修改项目或代替用户验收。",
         {"id": STRING, "path": STRING, "offset": OFFSET}, ("id",)),
]


def validate(name, args):
    schema = next((t["inputSchema"] for t in TOOLS if t["name"] == name), None)
    if (not schema or not isinstance(args, dict) or set(args) - schema["properties"].keys()
            or not set(schema["required"]) <= args.keys()):
        raise ValueError("工具名称或参数无效")
    for key, val in args.items():
        rule = schema["properties"][key]
        if ((rule["type"] == "string" and (not isinstance(val, str) or not val.strip() or len(val) > rule.get("maxLength", 32000)))
                or (rule["type"] == "integer" and (type(val) is not int or not rule["minimum"] <= val <= rule.get("maximum", 10**8)))
                or (rule["type"] == "array" and (not isinstance(val, list) or len(val) > rule["maxItems"]))
                or ("enum" in rule and val not in rule["enum"])):
            raise ValueError("参数的类型或范围无效")


def private(path, kind):
    info = path.lstat()
    if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("本机配对文件身份不匹配")


def send(root, client, name, args):
    folder = root / ".control"
    key = folder / (client + ".key")
    endpoint = folder / SOCKET
    try:
        private(folder, stat.S_ISDIR)
        private(endpoint, stat.S_ISSOCK)
        private(key, stat.S_ISREG)
        body = {"client": client, "key": key.read_text().strip(), "expires": int(time.time()) + 30,
                "op": name, "args": args}
        payload = json.dumps(body, ensure_ascii=False).encode() + b"\n"
        if len(payload) > LIMIT:
            raise ValueError("单次请求最多 64 KiB，缩小文字后再提交")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(8)
            conn.connect(str(endpoint))
            conn.sendall(payload)
            with conn.makefile("rb") as stream:
                raw = stream.readline(LIMIT + 1)
            if len(raw) > LIMIT or not raw.endswith(b"\n"):
                raise ValueError("回执不完整，请用原编号重试")
            reply = json.loads(raw)
    except (FileNotFoundError, ConnectionRefusedError):
        if name == "partner_status":
            return {"enabled": False, "client": client, "note": "请在 Personal OS 的本机指令中为此客户端开启本次授权"}
        raise ValueError("尚未授权或工作台未启动。请在本机指令中检查授权。") from None
    except OSError:
        raise ValueError("未取得回执，请使用相同请求编号核对") from None
    if "error" in reply:
        raise ValueError(reply["error"])
    return reply["result"]


def call(root, client, name, args):
    validate(name, args)
    if os.environ.get("PERSONAL_OS_CHILD") == "1":
        raise ValueError("工作台派出的子进程不能再次调用伙伴入口")
    deadline = time.monotonic() + args.get("wait_seconds", 0)
    while True:
        result = send(root, client, name, args)
        if not result.get("waiting") or time.monotonic() >= deadline:
            return result
        time.sleep(0.5)


def respond(request, root, client, state):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in request:
        return None
    method, params = request["method"], request.get("params", {})
    data = {"jsonrpc": "2.0", "id": request["id"]}
    if not isinstance(params, dict):
        return {**data, "error": {"code": -32602, "message": "Invalid params"}}
    if method == "initialize":
        version = params.get("protocolVersion")
        state["initialized"] = True
        result = {"protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
                  "serverInfo": {"name": "personal-os", "version": "1.0.0"}, "capabilities": {"tools": {}},
                  "instructions": "只在用户要求后向晴或砚委派。领取工作后通过 read_work 和 return_work 交回，禁止自行修改真实项目。"}
    elif method == "ping":
        result = {}
    elif not state.get("initialized"):
        return {**data, "error": {"code": -32002, "message": "Initialize first"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            reply = call(root, client, params.get("name"), params.get("arguments", {}))
            result = {"content": [{"type": "text", "text": json.dumps(reply, ensure_ascii=False)}], "isError": False}
        except (ValueError, TypeError, OverflowError, RecursionError) as exc:
            message = str(exc) if type(exc) is ValueError else "请求或回执无效"
            result = {"content": [{"type": "text", "text": message[:300]}], "isError": True}
    else:
        return {**data, "error": {"code": -32601, "message": "Method not found"}}
    return {**data, "result": result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--client", choices=CLIENTS, required=True)
    parser.add_argument("--data-dir", type=Path, default=Path.home() / "Library/Application Support/Personal OS")
    options = parser.parse_args()
    state = {}
    stream = sys.stdin.buffer
    while raw := stream.readline(LIMIT + 1):
        try:
            if len(raw) > LIMIT:
                while raw and not raw.endswith(b"\n"):
                    raw = stream.readline(LIMIT + 1)
                raise ValueError()
            response = respond(json.loads(raw), options.data_dir, options.client, state)
        except (ValueError, TypeError, RecursionError):
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if response:
            print(json.dumps(response, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
