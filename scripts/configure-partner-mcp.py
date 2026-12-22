"""Pair existing native clients with the Personal OS stdio adapter. Dry-run by default."""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import tomllib
from datetime import datetime
from pathlib import Path

HOME = Path.home().resolve()
BASE = HOME / "Library/Application Support/Personal OS/mcp"
ENDPOINT = BASE / "partner_mcp.py"
SOURCE = Path(__file__).resolve().parents[1] / "server/partner_mcp.py"
CONFIGS = {"codex": HOME / ".codex/config.toml", "cursor": HOME / ".cursor/mcp.json",
           "antigravity": HOME / ".gemini/config/mcp_config.json"}
ANTIGRAVITY_ALTERNATE = HOME / ".gemini/antigravity/mcp_config.json"
APPS = {"codex": "ChatGPT", "cursor": "Cursor", "antigravity": "Antigravity"}
SERVICE = "personal_os"
BEGIN = "# Personal OS / managed MCP entry"
END = "# Personal OS / end"


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 含重复键，请先核对原配置")
    return result


def read(path):
    if not path.is_relative_to(HOME) or path.resolve() != path:
        raise ValueError("配置路径需位于用户目录且不含符号链接")
    if not os.path.lexists(path):
        return None
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_size > 4_000_000:
        raise ValueError("配置文件类型、所有者或长度异常，未写入")
    return path.read_bytes()


def replace(path, data, expected):
    if read(path) != expected:
        raise ValueError("配置在检查后被更改，未覆盖")
    if data is None:
        path.unlink()  # Only a new file from this invocation, during rollback.
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        if expected is not None and (path in CONFIGS.values() or path == ANTIGRAVITY_ALTERNATE):
            os.fchmod(f.fileno(), stat.S_IMODE(path.stat().st_mode))
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        if read(path) != expected:
            raise ValueError("配置在写入前被更改，未覆盖")
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def entry(client, endpoint=ENDPOINT):
    return {"command": sys.executable, "args": ["-I", "-B", str(endpoint), "--client", client]}


def parse(client, text):
    try:
        obj = tomllib.loads(text) if client == "codex" else json.loads(text or "{}", object_pairs_hook=unique)
    except (tomllib.TOMLDecodeError, json.JSONDecodeError):
        raise ValueError("无法无损读取现有配置，请核对格式或按 README 手动添加") from None
    if not isinstance(obj, dict):
        raise ValueError("现有配置顶层应为对象")
    return obj


def modify(client, content, remove):
    old = (content or b"").decode("utf-8")
    data = parse(client, old)
    key = "mcp_servers" if client == "codex" else "mcpServers"
    entries = data.get(key, {})
    if not isinstance(entries, dict):
        raise ValueError("现有 MCP 列表格式无效")
    desired = entry(client)
    if SERVICE in entries:
        existing = entries[SERVICE]
        if (not isinstance(existing, dict) or existing.get("args") != desired["args"]
                or set(existing) != set(desired)):
            raise ValueError("已有同名自定义 MCP 配置，未覆盖")
        if not remove and existing == desired:
            return content
    elif remove:
        return content
    remaining = {name: value for name, value in entries.items() if name != SERVICE}
    wanted = {**data, key: remaining if remove else {**remaining, SERVICE: desired}}
    if client == "codex":
        block = re.compile(r"(?ms)^" + re.escape(BEGIN) + r"\r?\n.*?^" + re.escape(END) + r"\r?\n?")
        if len(block.findall(old)) != int(SERVICE in entries):
            raise ValueError("Codex 配置含非托管的同名条目，未更改")
        text = block.sub("", old)
        if not remove:
            line = "" if not text or text.endswith("\n") else "\n"
            quoted = json.dumps(desired["command"], ensure_ascii=False)
            args = json.dumps(desired["args"], ensure_ascii=False)
            text += f"{line}{BEGIN}\n[mcp_servers.{SERVICE}]\ncommand = {quoted}\nargs = {args}\n{END}\n"
    else:
        text = json.dumps(wanted, ensure_ascii=False, indent=2) + "\n"
    if parse(client, text) != wanted:
        raise ValueError("合并会影响其他配置，未写入")
    return text.encode()


def probe(config):
    messages = [{"method": "initialize", "id": 1, "params": {"protocolVersion": "2025-06-18"}},
                {"method": "notifications/initialized"}, {"method": "tools/list", "id": 2}]
    records = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
    out = subprocess.run([config["command"], *config["args"]], input=records, capture_output=True, text=True,
                         timeout=10, check=True)
    hello, tools = [json.loads(r)["result"] for r in out.stdout.splitlines()]
    names = {t["name"] for t in tools["tools"]}
    if hello["serverInfo"]["name"] != "personal-os" or not {"ask_qing", "ask_yan", "return_work", "claim_work"} <= names:
        raise ValueError("本机 MCP 自检失败")


def run(clients, apply=False, remove=False):
    modifications = {}
    targets = {}
    if not remove:
        probe(entry(clients[0], SOURCE))
        old = read(ENDPOINT)
        adapter = SOURCE.read_bytes()
        if old and not old.startswith(b'"""Dependency-free MCP stdio endpoint.'):
            raise ValueError("发现非托管的同名适配器，未覆盖")
        if old != adapter:
            modifications[ENDPOINT] = (old, adapter)
    for client in clients:
        path = CONFIGS[client]
        before = read(path)
        if client == "antigravity" and before is None:
            alternate = read(ANTIGRAVITY_ALTERNATE)
            if alternate is not None:
                path, before = ANTIGRAVITY_ALTERNATE, alternate
        label = f"{client} · ~/{path.relative_to(HOME)}"
        if before is None and not any((folder / (APPS[client] + ".app")).is_dir() for folder in
                                     (Path("/Applications"), HOME / "Applications")):
            print(f"{label} · 没有找到客户端或配置，已跳过")
            continue
        after = modify(client, before, remove)
        targets[client] = path
        if before != after:
            modifications[path] = (before, after)
        print(f"{label} · " + ("保持原样" if before == after else "移除托管条目" if remove else "合并托管条目"))
    if not targets:
        raise ValueError("未找到已安装的客户端")
    if not apply:
        print("预检完成，尚未写入文件")
        return
    backup = None
    if modifications:
        BASE.mkdir(parents=True, mode=0o700, exist_ok=True)
        if BASE.resolve() != BASE or BASE.stat().st_uid != os.getuid() or BASE.stat().st_mode & 0o077:
            raise ValueError("MCP 数据目录需要是本机用户的私有目录")
        backup = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("backup-%Y%m%d-%H%M%S-"), dir=BASE))
        print("本机备份", backup)
        for path, (before, _) in modifications.items():
            if before is not None:
                replace(backup / path.name, before, None)
    written = []
    try:
        for path, (before, after) in modifications.items():
            replace(path, after, before)
            written.append(path)
        for client, path in targets.items():
            raw = read(path)
            if modify(client, raw, remove) != raw:
                raise ValueError("写入后复查失败")
            if not remove:
                probe(entry(client))
        print("已移除选定的 MCP 条目" if remove else "配置和 MCP 握手已验证，尚未授予项目权限")
    except Exception:
        for path in reversed(written):
            before, after = modifications[path]
            if read(path) == after:
                replace(path, before, after)
        raise
    return backup


def main():
    parser = argparse.ArgumentParser(description="预检或更新已有客户端的 Personal OS MCP 入口。不会安装模型客户端。")
    parser.add_argument("--clients", nargs="+", choices=tuple(CONFIGS), default=list(CONFIGS))
    parser.add_argument("--apply", action="store_true", help="备份后实际写入配置")
    parser.add_argument("--remove", action="store_true", help="只移除脚本管理的条目，配合 --apply 生效")
    args = parser.parse_args()
    try:
        run(list(dict.fromkeys(args.clients)), args.apply, args.remove)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + "\n" if type(exc) is ValueError else f"配置自检失败 ({type(exc).__name__})，请核对目录和客户端版本\n")


if __name__ == "__main__":
    main()
