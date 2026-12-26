"""Bounded, pull-based handoffs for an already open IDE. Never operate on the source directory."""
from __future__ import annotations

import hashlib
import os
import shutil
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import identifier, required_text, stamp, strip_ask_marker
from .mission_files import fingerprint, inventory, regular_path, safe_relative
from .partners import request_key

PAGE = 6000
CLAIM_SECONDS = 10 * 60
IDLE_SECONDS = 15 * 60
REMINDER_SECONDS = 2 * 60
REMINDER = "负责人正在等待本轮进展。请通过 read_work 汇报阶段，或用 return_work 交回结果或具体问题。"
EXPIRED = {"unclaimed": "原生会话十分钟内未领取，已撤回本轮分工",
           "idle": "原生会话接手后十五分钟没有进度回执，已收回本轮回交权限"}


def age(store, run):
    return store.mission_elapsed(run["mission_id"]) - run["active_at"]


def expired(store, run):
    if run.get("process_started_at"):
        return "idle" if age(store, run) >= IDLE_SECONDS else None
    return "unclaimed" if age(store, run) >= CLAIM_SECONDS else None


def remind(store, item, run):
    with store.atomic():
        run = store.put("agent_run", {**run, "reminder_at": stamp()})
        note = ("已留进度提醒，等待客户端下次读取" if run.get("process_started_at")
                else "尚未领取。请让对应客户端调用 claim_work")
        return store._mission_change(item, run["agent_id"] + " · " + note)


def monitor(store, item, run):
    """Called under the same lock as claim and return. A retired receipt can never write."""
    reason = expired(store, run)
    if reason:
        task = store.get("task", run["task_id"])
        with store.atomic():
            run = store.put("agent_run", {**run, "status": "Failed", "failure_reason": reason,
                                         "error": EXPIRED[reason], "finished_at": stamp()})
            store.put("task", {**task, "status": "Blocked", "review_status": "Failed"})
            store.event("AgentRunFailed", "agent_run", run["id"], item.get("project_id"), {"reason": reason})
        store.partner_bridge.pending.pop(run["id"], None)
    elif not run.get("reminder_at") and age(store, run) >= REMINDER_SECONDS:
        remind(store, item, run)
    return run


def read_copy(root, digest, args):
    files = inventory(root)
    if fingerprint(files) != digest:
        raise ValueError("副本已变化，请重新核对")
    offset = args.get("offset", 0)
    if "path" not in args:
        # Page by encoded name size, including unusual Unicode paths.
        names = sorted(files)
        batch = []
        size = 0
        for name in names[offset:offset + 120]:
            size += len(name.encode())
            if size > 16000:
                break
            batch.append(name)
        return {"files": batch, "digest": digest, "next": offset + len(batch) if offset + len(batch) < len(names) else None}
    name = safe_relative(args["path"])
    if name not in files:
        raise ValueError("文件不在本次隔离副本中")
    file = regular_path(root, name)
    if file.stat().st_size > 1024 * 1024:
        raise ValueError("仅支持读取不超过 1 MiB 的文本文件")
    try:
        with os.fdopen(os.open(file, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
            body = stream.read(1024 * 1024 + 1)
        if files[name].split("+")[0] != hashlib.sha256(body).hexdigest() or b"\0" in body:
            raise ValueError("文本已变化或文件格式不支持")
        text = body.decode("utf-8")
    except UnicodeError:
        raise ValueError("仅支持 UTF-8 文本文件") from None
    return {"path": name, "digest": digest, "text": text[offset:offset + PAGE],
            "next": offset + PAGE if offset + PAGE < len(text) else None}


def apply_texts(root, digest, files):
    # Validate the whole set on a fresh sibling. Never expose arbitrary paths, shell or deletes.
    with TemporaryDirectory(dir=root.parent, prefix="handoff-") as temp:
        staged = Path(temp) / "new"
        before = inventory(root, copy_to=staged)
        if fingerprint(before) != digest:
            raise ValueError("副本已变化，不覆盖其他修改")
        seen = set()
        for change in files:
            if not isinstance(change, dict) or set(change) != {"path", "text"}:
                raise ValueError("仅可返回相对路径和完整文本")
            name, text = safe_relative(change["path"]), change["text"]
            path = staged / name
            if (not isinstance(text, str) or "\0" in text or name.casefold() in seen
                    or (path.exists() and (name not in before or not path.is_file()))):
                raise ValueError("文件内容无效或存在路径冲突")
            seen.add(name.casefold())
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if path.resolve() != path:
                raise ValueError("不允许链接")
            path.write_bytes(text.encode("utf-8"))
        after = inventory(staged)
        for name in before.keys() & after.keys():
            if before[name] == after[name]:
                info = (root / name).stat()
                os.utime(staged / name, ns=(info.st_atime_ns, info.st_mtime_ns))
        if fingerprint(inventory(root)) != digest:
            raise ValueError("准备交接时副本已变化，未写入")
        # Keep a recoverable previous candidate if the second rename is interrupted.
        previous = root.parent / ("previous-" + identifier())
        root.rename(previous)
        try:
            staged.rename(root)
        except OSError:
            previous.rename(root)
            raise
        shutil.rmtree(previous, ignore_errors=True)


def offer(store, item, task, runtime, workspace, message, prompt, extra):
    if len(prompt.encode()) > 45000:
        raise ValueError("原生会话材料过长，未截断派发")
    digest = item["journal"][-1]["base"]
    run = store.put("agent_run", {**extra, "task_id": task["id"], "agent_id": runtime.label,
        "runtime": runtime.id, "external_id": "", "log_tail": [], "status": "Running",
        "transport": "mcp", "offered_at": time.time(), "active_at": store.mission_elapsed(item["id"]),
        "started_at": stamp(), "finished_at": None,
        "result": "", "error": "", "workspace_path": str(workspace), "before_snapshot": store._workspace_snapshot(workspace),
        "channel_stamp": "", "message": message, "resumed": False, "transcript": [], "model": "", "effort": "",
        "input_digest": digest})
    store.partner_bridge.pending[run["id"]] = prompt
    store.put("task", {**task, "status": "Running", "review_status": None})
    store.event("NativeWorkOffered", "agent_run", run["id"], task.get("project_id"), {"agent": runtime.label})
    store._mission_change(item, f"等待 {runtime.label} 原生会话领取，尚未执行", status="Running")
    return run


def claim(bridge, item, rid, args):
    claim_key = request_key("claim", args["claim_id"])
    if not item or item["paused"] or item.get("pending_update") or item["status"] != "Running":
        return {"waiting": not item or item["status"] in ("Preparing", "Planning", "Running", "Verifying", "Paused"),
                "status": item["status"] if item else "idle"}
    for run_id, prompt in bridge.pending.items():
        run = bridge.store.get("agent_run", run_id)
        if (not run or run["mission_id"] != item["id"] or run["runtime"] != rid
                or run["status"] != "Running" or run["revision"] != item["revision"]):
            continue
        if run.get("external_id") and run["external_id"] != claim_key:
            raise ValueError("此项已由另一会话领取")
        if reason := expired(bridge.store, run):
            raise ValueError(EXPIRED[reason])
        if not run.get("external_id"):
            run.update(external_id=claim_key, process_started_at=stamp(), claimed_at=time.time(),
                       active_at=bridge.store.mission_elapsed(item["id"]), reminder_at=None)
            bridge.store.put("agent_run", run)
            bridge.store._mission_change(item, run["agent_id"] + " 原生会话已确认接手")
        return {"id": item["id"], "run_id": run_id, "revision": run["revision"], "role": run["role"],
                "digest": run["input_digest"], "instructions": prompt, "claim_id": args["claim_id"],
                **({"reminder": REMINDER} if run.get("reminder_at") else {}),
                "rule": "仅使用 read_work 和 return_work。不要在本机自行改文件。"
                        "十五分钟内交回或用 read_work 的 progress 汇报阶段。"}
    return {"waiting": True}


def handle_work(bridge, item, rid, name, args):
    store = bridge.store
    if name == "claim_work":
        return claim(bridge, item, rid, args)
    run = store.get("agent_run", args["run_id"])
    if (not item or not run or run.get("transport") != "mcp" or run.get("mission_id") != item["id"]
            or run["revision"] != args["revision"] or item["revision"] != run["revision"]
            or run["runtime"] != rid or run.get("external_id") != request_key("claim", args["claim_id"])):
        raise ValueError("领取记录与本次任务、通道或版本不匹配")
    if name == "return_work" and run.get("receipt") == fingerprint(args) and run["status"] == "Finished":
        return {"received": True, "run_id": run["id"], "repeated": True}
    if (run["status"] != "Running" or item["status"] not in ("Running", "Paused")
            or item.get("pending_update") or run["id"] not in bridge.pending):
        raise ValueError("此分工已失效，未覆盖新结果")
    if reason := expired(store, run):
        raise ValueError(EXPIRED[reason])
    root = Path(run["workspace_path"])
    if root.parent != store._mission_root(item) or (run["role"] == "writer" and root != store._candidate(item)):
        raise ValueError("隔离副本不匹配")
    if name == "read_work":
        result = read_copy(root, run["input_digest"], args)
        if run.get("reminder_at"):
            result["reminder"] = REMINDER
        if args.get("progress"):
            with store.atomic():
                store.put("agent_run", {**run, "progress": args["progress"], "progress_at": stamp(),
                                        "active_at": store.mission_elapsed(item["id"]), "reminder_at": None})
                if run.get("reminder_at") and not item["paused"]:
                    store._mission_change(item, run["agent_id"] + " 已回复进度提醒，等待最终回交")
            result["progress_received"] = True
        return result
    text, question = strip_ask_marker(required_text(args["result"], "执行结果", 32000))
    if question and (not text or args.get("files")):
        raise ValueError("请单独交回具体问题，不要在等待答复时一并改动文件")
    if args["digest"] != run["input_digest"] or fingerprint(inventory(root)) != args["digest"]:
        raise ValueError("回执与分配的副本版本不匹配")
    if args.get("files"):
        if run["role"] != "writer":
            raise ValueError("只读角色不能交回文件修改")
        apply_texts(root, run["input_digest"], args["files"])
    task = store.get("task", run["task_id"])
    with store.atomic():
        run.update(status="Finished", finished_at=stamp(), result=text, needs_reply=question, receipt=fingerprint(args))
        store._record_artifacts(run, run["before_snapshot"])
        store.put("task", {**task, "status": "Review", "result": text})
        store.event("AgentRunFinished", "agent_run", run["id"], task.get("project_id"), {"agent": run["agent_id"]})
    bridge.pending.pop(run["id"], None)
    return {"received": True, "run_id": run["id"]}
