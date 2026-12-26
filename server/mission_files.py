"""Frozen local inputs and independently measured candidate evidence for missions."""

from __future__ import annotations

import base64
import difflib
import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path

from .common import required_text

MAX_FILES = 20000
MAX_SIZE = 512 * 1024 * 1024
MAX_TEST_BYTES = 4 * 1024 * 1024
PREVIEW_CHARS = 75000
MAX_DIFF_BYTES = 300000
PRIVATE = {".git", ".ssh", ".aws", "id_rsa", "id_ed25519", ".npmrc", ".pypirc", ".netrc", ".env"}


def safe_relative(value):
    name = required_text(value, "相对文件名", 512)
    parts = name.split("/")
    if (name != value or "\\" in name or any(ord(c) < 32 for c in name)
            or any(p in ("", ".", "..") or p.lower() in PRIVATE or p.lower().startswith(".env.")
                   or p.lower().endswith((".p12", ".key", ".pem", ".sqlite3")) for p in parts)):
        raise ValueError("副本含不允许的路径、配置或凭据文件")
    return name


def criteria(value):
    if not isinstance(value, list) or len(value) > 8:
        raise ValueError("最多填写 8 项文件检查")
    checks = []
    for item in value:
        if not isinstance(item, dict) or item.get("op") not in ("exists", "contains", "absent", "changed", "switch"):
            raise ValueError("未知的验收方式")
        op = item["op"]
        if op == "switch":
            steps = item.get("steps")
            path = safe_relative(item.get("path"))
            if (not path.lower().endswith((".html", ".htm")) or not isinstance(steps, list)
                    or not 2 <= len(steps) <= 6 or not all(isinstance(s, dict) for s in steps)
                    or any(c["op"] == "switch" for c in checks)):
                raise ValueError("切换检查需要一个独立 HTML 文件和 2 至 6 个步骤")
            steps = [{k: required_text(row.get(k), k, 180) for k in ("click", "target", "text")} for row in steps]
            if len({s["text"] for s in steps}) < 2 or len({s["click"] for s in steps}) < 2:
                raise ValueError("切换检查需要不同控件和可区分的显示内容")
            checks.append({"op": op, "path": path, "steps": steps})
            continue
        checks.append({"op": op, "path": safe_relative(item.get("path")),
                       "value": required_text(item.get("value"), "检查文字", 1000) if op in ("contains", "absent") else ""})
    return checks


def git(root, *args):
    try:
        result = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *args],
                                env={**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                                     "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
                                capture_output=True, timeout=25, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("无法读取本机 Git 项目，请检查目录和 Git 版本") from None
    if result.returncode:
        raise ValueError("无法确认项目基线，请选择干净的 Git 仓库根目录或空目录")
    return result.stdout


def takeover_files(payload):
    requested = payload.get("takeover", False)
    extra = payload.get("untracked", [])
    if (type(requested) is not bool or not isinstance(extra, list) or len(extra) > 100
            or (extra and not requested)):
        raise ValueError("请确认接管范围，最多逐项选择 100 个新文件")
    return {"takeover": True, "untracked": sorted({safe_relative(name) for name in extra})} if requested else {}


def source_files(root, *, takeover=False, untracked=()):
    if not root.is_dir() or root.resolve() != root or root == Path(root.anchor) or root == Path.home().resolve():
        raise ValueError("不能使用这个项目目录")
    if not any(root.iterdir()) and not takeover:
        return "empty", []
    if Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve() != root:
        raise ValueError("请选择项目仓库的根目录")
    if not takeover and git(root, "status", "--porcelain=v1", "--untracked-files=normal"):
        raise ValueError("原目录有未提交内容。请在分派新任务时勾选「接管当前修改」，或选择干净的副本。未派发。")
    head = git(root, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
    names = [os.fsdecode(raw) for raw in git(root, "ls-files", "-z").split(b"\0") if raw]
    if takeover:
        if git(root, "ls-files", "-u", "-z"):
            raise ValueError("项目仍有未合并冲突，请先解决冲突")
        # Index membership, on-disk content. A deleted file stays deleted, even if it is in HEAD.
        names = [name for name in names if os.path.lexists(root / name)]
        if untracked:
            eligible = {os.fsdecode(n) for n in git(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0") if n}
            if not set(untracked) <= eligible:
                raise ValueError("指定的新文件已更改、被忽略或不在本次项目内，请逐项核对")
            names = sorted([*names, *untracked])
    return head, names


def regular_path(root, name):
    safe_relative(name)
    file = root / name
    if file.resolve() != file or not file.is_file() or file.stat().st_nlink != 1:
        raise ValueError("文件缺失或含链接、子模块或特殊文件，无法安全核验")
    return file


def preview_bytes(root, name, expected, limit=8_000_000):
    """Read only a known regular file, including the executable bit in the comparison."""
    file = regular_path(root, name)
    info = file.stat()
    if info.st_size > limit:
        raise ValueError("文件超过预览大小，请在副本中查看")
    with os.fdopen(os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
        opened = os.fstat(src.fileno())
        if not os.path.samestat(info, opened) or opened.st_nlink != 1:
            raise ValueError("读取期间文件已变化")
        data = src.read(limit + 1)
    actual = hashlib.sha256(data).hexdigest() + ("+x" if opened.st_mode & 0o111 else "")
    if len(data) > limit or actual != expected:
        raise ValueError("读取期间文件已变化")
    return data


def text_review(data, baseline, source, name, current):
    """Show changes only when the original bytes still match the frozen manifest."""
    kind = "removed" if data is None else "added" if not baseline else "modified"
    text = (data or b"").decode("utf-8")
    result = {"kind": kind, "text": text[:PREVIEW_CHARS], "truncated": len(text) > PREVIEW_CHARS}
    if kind == "added":
        return result
    if kind == "modified" and baseline.endswith("+x") != current.endswith("+x"):
        result["mode"] = "增加了执行权限" if current.endswith("+x") else "移除了执行权限"
    if not source:
        return {**result, "note": "原项目不可用，无法对照初始内容。"}
    try:
        old = preview_bytes(Path(source), name, baseline, MAX_DIFF_BYTES).decode("utf-8")
    except (ValueError, OSError, RuntimeError):
        return {**result, "note": "原文件已变化、过大或不可读，无法核对初始内容。"}
    if "\0" in old or "\0" in text:
        return {**result, "note": "二进制内容不支持逐行对照。"}
    if kind == "removed":
        return {**result, "text": old[:PREVIEW_CHARS], "truncated": len(old) > PREVIEW_CHARS}
    if text == old:
        return {**result, "note": "文件内容与初始版本相同。"}
    if result["truncated"] or len(old) > PREVIEW_CHARS:
        return {**result, "note": "文件过长，请在本地对照完整内容。"}
    before, after = old.splitlines(True), text.splitlines(True)
    if len(before) + len(after) > 3000:
        return {**result, "note": "行数较多，请在本地对照完整内容。"}
    lines = list(difflib.unified_diff(before, after, n=3))[2:]
    result["diff"] = [line.rstrip("\r\n") + (" ↵ CRLF" if line.endswith("\r\n") else
                      "" if line.endswith("\n") else " ⟵ 行末无换行") for line in lines]
    return result


def _digest_files(root, names, copy_to=None):
    if len(names) > MAX_FILES:
        raise ValueError("副本文件超过 20000 个，请缩小范围")
    if copy_to is not None:
        copy_to.mkdir(mode=0o700, parents=True, exist_ok=False)
        if copy_to.resolve() != copy_to:
            raise ValueError("副本路径含符号链接")
    total = 0
    inventory = {}
    for name in sorted(names):
        file = regular_path(root, name)
        info = file.stat()
        total += info.st_size
        if total > MAX_SIZE:
            raise ValueError("副本超过 512 MB，请缩小项目范围")
        mode = info.st_mode & 0o111
        digest = hashlib.sha256()
        target = None
        if copy_to is not None:
            dest = copy_to / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            target = dest.open("xb")
        try:
            with os.fdopen(os.open(file, os.O_RDONLY | os.O_NOFOLLOW), "rb") as src:
                if not os.path.samestat(info, os.fstat(src.fileno())):
                    raise ValueError("复制时文件已变化，请重试")
                while chunk := src.read(1024 * 1024):
                    digest.update(chunk)
                    if target:
                        target.write(chunk)
            if file.stat().st_mtime_ns != info.st_mtime_ns:
                raise ValueError("核验期间文件已变化")
        finally:
            if target:
                target.close()
                dest.chmod(0o700 if mode else 0o600)
        inventory[name] = digest.hexdigest() + ("+x" if mode else "")
    return inventory


def snapshot(source, destination, **scope):
    head, names = source_files(source, **scope)
    inventory = _digest_files(source, names, destination)
    if (source_files(source, **scope) != (head, names)
            or scope.get("takeover") and _digest_files(source, names) != inventory):
        raise ValueError("复制期间原工程发生变化，未派发")
    return head, inventory


def inventory(root, copy_to=None):
    if root.resolve() != root or not root.is_dir():
        raise ValueError("副本目录丢失或已被替换")
    names = []

    def failed(exc):
        raise exc

    for base, dirs, files in os.walk(root, onerror=failed):
        for folder in dirs:
            path = Path(base) / folder
            if path.is_symlink() or not stat.S_ISDIR(path.stat().st_mode):
                raise ValueError("副本目录含链接")
            safe_relative(path.relative_to(root).as_posix())
        names.extend((Path(base) / f).relative_to(root).as_posix() for f in files)
        if len(names) > MAX_FILES:
            raise ValueError("副本文件过多，请移出构建产物")
    return _digest_files(root, names, copy_to)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def web_helper():
    root = Path(__file__).resolve().parent
    return next((helper for helper in (root / "PersonalOSWebCheck", root.parent / "build" / "PersonalOSWebCheck")
                 if helper.is_file() and not helper.is_symlink() and os.access(helper, os.X_OK)), None)


def inspect_switch(root, check, sample_at=1):
    helper = web_helper()
    if not helper:
        raise ValueError("缺少 WebKit 检查器，无法验证页面。请使用已打包的 Mac 应用")
    source = regular_path(root, check["path"])
    if source.stat().st_size > MAX_TEST_BYTES:
        raise ValueError("切换检查只支持 4 MB 以内的独立 HTML 页面")
    try:
        payload = {"html": source.read_text(encoding="utf-8"), "steps": check["steps"], "sampleAt": sample_at}
        result = subprocess.run([str(helper)], input=json.dumps(payload).encode(), capture_output=True,
                                cwd=helper.parent, timeout=42, check=True)
        row = json.loads(result.stdout)
        if (type(row.get("passed")) is not bool or type(row.get("count")) is not int
                or not 0 <= row["count"] <= 20 or row["passed"] != (row["count"] == 20)
                or type(row.get("sampleAt")) is not int
                or row["sampleAt"] != (sample_at if row["passed"] else row["count"] + 1)):
            raise ValueError()
        png = base64.b64decode(row["png"], validate=True)
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) > 12_000_000:
            raise ValueError()
    except (ValueError, OSError, TypeError, AttributeError, KeyError, subprocess.SubprocessError):
        raise ValueError("WebKit 没有返回可信检查结果，请确认选择器、页面和图形环境") from None
    digest = hashlib.sha256(png).hexdigest()
    parent = root.parent / "evidence"
    parent.mkdir(mode=0o700, exist_ok=True)
    if parent.resolve() != parent:
        raise ValueError("证据目录含链接")
    path = parent / (digest + ".png")
    if not path.exists():
        with path.open("xb") as output:
            output.write(png)
    if regular_path(parent, path.name).read_bytes() != png:
        raise ValueError("截图校验失败")
    return {"passed": row["passed"], "reason": str(row["reason"])[:200], "count": row["count"],
            "screenshot": digest, "sample_at": row["sampleAt"], "environment": "macOS WebKit · 1100 × 720"}


def inspect_candidate(root, baseline, checks, sample_at=1):
    current = inventory(root)
    digest = fingerprint(current)
    changed = sorted(p for p in current.keys() | baseline.keys() if current.get(p) != baseline.get(p))
    results = []
    for check in checks:
        name, op = check["path"], check["op"]
        passed = name in current
        reason = "文件不存在" if not passed else ""
        if passed and op == "switch":
            results.append({**check, **inspect_switch(root, check, sample_at), "hash": current[name]})
            continue
        if passed and op == "changed":
            passed = name in changed
            reason = "" if passed else "与基线相同"
        if passed and op in ("contains", "absent"):
            file = regular_path(root, name)
            if file.stat().st_size > MAX_TEST_BYTES:
                raise ValueError("文字检查只支持不超过 4 MB 的文件")
            try:
                found = check["value"] in file.read_text(encoding="utf-8")
            except UnicodeError:
                raise ValueError("文字检查需要 UTF-8 文件") from None
            passed = found if op == "contains" else not found
            reason = "" if passed else "未找到指定文字" if op == "contains" else "仍有指定文字"
        results.append({**check, "passed": passed, "reason": reason, "hash": current.get(name)})
    if fingerprint(inventory(root)) != digest:
        raise ValueError("核验期间副本已变化，请重新检查")
    kinds = ["removed" if name not in current else "added" if name not in baseline else "modified"
             for name in changed[:200]]
    return {"digest": digest, "changes": changed[:200], "change_kinds": kinds, "change_count": len(changed), "checks": results,
            "verdict": "fail" if any(not c["passed"] for c in results) else ("pass" if checks else "unknown")}
