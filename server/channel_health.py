"""Passive evidence for the desk, partner replies and planner. Never probe a client here."""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

from .partner_mcp import CLIENTS
from .runtime import command_stamp, login_failure

STATUS_ARGS = {"codex": ("login", "status"), "cursor": ("status",)}


def cursor_login_path(signature):
    """Only the standard user installation may start an interactive browser sign-in."""
    if not signature or os.environ.get("CURSOR_API_KEY"):
        return None
    try:
        home = Path.home().resolve()
        path = (home / ".local/bin/cursor-agent").resolve(strict=True)
        if (path.parent.parent == home / ".local/share/cursor-agent/versions" and path.name == "cursor-agent"
                and os.access(path, os.X_OK) and command_stamp(path) == signature):
            return str(path)
    except (OSError, RuntimeError):
        pass
    return None


def check_login(rid, executable):
    """Inspect an explicitly selected CLI. Never retain or return status output (may contain account IDs)."""
    try:
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([executable, *STATUS_ARGS[rid]], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=12, cwd=folder,
                                    env={**os.environ, "PERSONAL_OS_CHILD": "1", "NO_COLOR": "1"})
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    text = result.stdout.decode("utf-8", errors="replace")
    if login_failure(text):
        return "required"
    if not result.returncode and (rid == "codex" or re.search(r"\blogged in (?:as|with)\b", text, re.I)):
        return "reported"
    return "unknown"


def _time(row):
    return row.get("finished_at") or row.get("updated_at") or ""


def snapshot(rid, signature, runs, turns, checks, grant, *, chatgpt=False):
    def matches(row):
        return (signature and row.get("channel_stamp") == signature and row.get("runtime") == rid
                and bool(row.get("chatgpt")) == chatgpt and row.get("transport") != "mcp")

    terminal = ("Finished", "Failed")
    current = [r for r in runs if matches(r)]
    running = sum(1 for r in current if r.get("status") == "Running" and r.get("process_started_at"))
    jobs = [r for r in current if r.get("status") in terminal]
    chats = [r for r in turns if matches(r) and r.get("status") in terminal and not r.get("action")]
    latest = max([*jobs, *chats], key=_time, default={})
    job = max((r for r in jobs if r["status"] == "Finished" and r.get("process_started_at")
               and not r.get("outside_writes")), key=_time, default={})
    chat = max((r for r in chats if r["status"] == "Finished" and r.get("answer")), key=_time, default={})
    catalog = {} if chatgpt else checks.get((rid, signature, "catalog"), {})
    auth = {} if chatgpt else checks.get((rid, signature, "login"), {})
    login = latest.get("failure_reason") == "login"
    if auth.get("at", "") > _time(latest) and auth.get("state") != "unknown":
        login = auth["state"] == "required"
    # Cursor status reads local account information. Only a model listing or a live
    # response from the same CLI can resolve a previous service-side rejection.
    success = max(_time(job), _time(chat))
    catalog_denied = rid == "cursor" and catalog.get("issue") == "login" and catalog["at"] > success
    if rid == "cursor":
        if catalog.get("count"):
            success = max(success, catalog["at"])
        failed = max((_time(r) for r in jobs + chats if r.get("failure_reason") == "login"), default="")
        if auth.get("state") == "required":
            failed = max(failed, auth["at"])
        login = catalog_denied or failed > success
    elif catalog.get("issue") == "login" and catalog["at"] > max(_time(latest), auth.get("at", "") if auth.get("state") == "reported" else ""):
        login = True
    client = "antigravity" if rid == "gemini" else rid
    native = None
    if client in CLIENTS and grant.get("enabled") and client in grant.get("clients", ()):
        native = {**grant["presence"][client], "can_claim": client in grant["native"]}
    last_failure = (latest.get("failure_reason") or "failed") if latest.get("status") == "Failed" else None
    if rid == "cursor" and last_failure == "login" and not login:
        last_failure = None
    return {
        "running_count": running, "login_needed": login, "last_response_at": _time(job) or None,
        "last_model": job.get("model"), "last_effort": job.get("effort"), "last_chat_at": _time(chat) or None,
        "last_failure": last_failure,
        "can_check_login": rid in STATUS_ARGS and bool(signature), "login_check": auth or None,
        "catalog_check": catalog or None, "catalog_denied": catalog_denied,
        "native_status": native,
    }


def check_catalog(store, route, signature=None):
    """Stop only on a known rejection of the same CLI, never an editor pickup."""
    if route.get("runtime") != "cursor" or route.get("transport") == "mcp":
        return
    signature = signature or route.get("stamp")
    if store.channel_checks.get(("cursor", signature, "catalog"), {}).get("issue") != "login":
        return
    evidence = snapshot("cursor", signature, store.all("agent_run"), store.all("partner_turn"), store.channel_checks, {})
    if evidence["catalog_denied"]:
        raise ValueError("Cursor 命令行认证失败。请重新登录并读取模型，或单独授权桌面接单。未切换通道。")


def availability(store, item, allowed):
    """Only coarse, scoped evidence belongs in the planner context, never a private receipt."""
    runs, turns = store.all("agent_run"), store.all("partner_turn")
    grant = store.partner_bridge.view() if item.get("bridge_id") else {}
    states = {}
    for rid in allowed:
        route = item["pool"][rid]
        if route.get("transport") == "mcp":
            states[rid] = "native_" + grant["presence"][route["client"]]["state"]
        else:
            info = snapshot(rid, route["stamp"], runs, turns, store.channel_checks, {}, chatgpt=route.get("chatgpt", False))
            states[rid] = ("login_required" if info["login_needed"] else "recent_failure" if info["last_failure"]
                           else "previous_delivery" if info["last_response_at"] else "unverified")
    return states
