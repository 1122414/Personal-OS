"""Passive evidence for the desk, partner replies and planner. Never probe a client here."""
from __future__ import annotations

import os
import re
import subprocess
import tempfile

from .partner_mcp import CLIENTS
from .runtime import login_failure

STATUS_ARGS = {"codex": ("login", "status"), "cursor": ("status",)}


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
                and bool(row.get("chatgpt")) == chatgpt
                and row.get("status") in ("Finished", "Failed") and row.get("transport") != "mcp")

    jobs = [r for r in runs if matches(r)]
    chats = [r for r in turns if matches(r) and not r.get("action")]
    latest = max([*jobs, *chats], key=_time, default={})
    job = max((r for r in jobs if r["status"] == "Finished" and r.get("process_started_at")
               and not r.get("outside_writes")), key=_time, default={})
    chat = max((r for r in chats if r["status"] == "Finished" and r.get("answer")), key=_time, default={})
    catalog = {} if chatgpt else checks.get((rid, signature, "catalog"), {})
    auth = {} if chatgpt else checks.get((rid, signature, "login"), {})
    login = latest.get("failure_reason") == "login"
    if auth.get("at", "") > _time(latest) and auth.get("state") != "unknown":
        login = auth["state"] == "required"
    if catalog.get("issue") == "login" and catalog["at"] > max(_time(latest), auth.get("at", "") if auth.get("state") == "reported" else ""):
        login = True
    client = "antigravity" if rid == "gemini" else rid
    native = None
    if client in CLIENTS and grant.get("enabled") and client in grant.get("clients", ()):
        native = {**grant["presence"][client], "can_claim": client in grant["native"]}
    return {
        "login_needed": login, "last_response_at": _time(job) or None,
        "last_model": job.get("model"), "last_effort": job.get("effort"), "last_chat_at": _time(chat) or None,
        "last_failure": (latest.get("failure_reason") or "failed") if latest.get("status") == "Failed" else None,
        "can_check_login": rid in STATUS_ARGS and bool(signature), "login_check": auth or None,
        "catalog_check": catalog or None, "native_status": native,
    }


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
