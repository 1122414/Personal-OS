"""Minimal MCP server over Streamable HTTP: JSON responses, tools only, no SSE stream."""

from __future__ import annotations

import json
from typing import Any, Callable

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "personal-os", "version": "0.1.0"}

Tool = dict[str, Any]


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle(message: Any, tools: list[Tool], call: Callable[[str, dict[str, Any]], Any]) -> dict[str, Any] | None:
    """Answer one JSON-RPC message; notifications return None.

    ``tools`` are MCP tool descriptors; ``call(name, arguments)`` runs one and may raise ValueError
    for a failure the model should see.
    """
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")
    method, request_id = message["method"], message.get("id")
    if "id" not in message:
        return None
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if method == "initialize":
        requested = params.get("protocolVersion")
        return {"jsonrpc": "2.0", "id": request_id, "result": {
            "protocolVersion": requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[1],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        }}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools}}
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not any(tool["name"] == name for tool in tools):
            return _error(request_id, -32602, f"Unknown tool: {name}")
        if not isinstance(arguments, dict):
            return _error(request_id, -32602, "Tool arguments must be an object")
        try:
            text, failed = json.dumps(call(name, arguments), ensure_ascii=False, indent=1), False
        except ValueError as exc:
            text, failed = str(exc), True
        return {"jsonrpc": "2.0", "id": request_id, "result": {"content": [{"type": "text", "text": text}], "isError": failed}}
    return _error(request_id, -32601, f"Method not found: {method}")
