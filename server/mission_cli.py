"""Local transport client only. Does not open a database, start an agent or expose a port."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
from pathlib import Path

from .command_bridge import LIMIT, SOCKET_NAME, owned_socket, private_folder
from .common import isolated_workspace


def send(root, request):
    wire = json.dumps({**request, "expires": int(time.time()) + 60}, ensure_ascii=False).encode() + b"\n"
    if len(wire) > LIMIT:
        raise ValueError("指令过长")
    try:
        path = private_folder(Path(root).expanduser()) / SOCKET_NAME
        owned_socket(path)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
            channel.settimeout(8)
            channel.connect(str(path))
            channel.sendall(wire)
            with channel.makefile("rb") as stream:
                raw = stream.readline(LIMIT + 1)
            if len(raw) > LIMIT or not raw.endswith(b"\n"):
                raise ValueError("未收到完整回执，请先用相同的请求编号核对")
            reply = json.loads(raw)
    except (FileNotFoundError, ConnectionRefusedError):
        raise ValueError("本机指令尚未启用，请在 Mac 工作台的设置中指定一个项目") from None
    except (OSError, json.JSONDecodeError):
        raise ValueError("本机回执不确定，请使用原请求编号核对，不要重复创建") from None
    if "error" in reply:
        raise ValueError(reply["error"])
    return reply["result"]


def main(argv=None):
    parser = argparse.ArgumentParser(description="连接正在运行的 Personal OS。")
    parser.add_argument("--data-dir", default=os.environ.get("PERSONAL_OS_DATA_DIR"),
                        help="指定数据目录，默认连接 Mac 正式版。")
    cmds = parser.add_subparsers(dest="op", required=True)
    cmds.add_parser("doctor", help="核对本次授权与目标编号")
    create = cmds.add_parser("create", help="本次仅限一个目标，重试时复用原请求编号")
    create.add_argument("--request-id", required=True)
    create.add_argument("--project", dest="project_id", required=True)
    create.add_argument("--goal", required=True, help="填 - 从标准输入读取")
    create.add_argument("--mode", choices=("single", "auto", "pair", "review"), default="single")
    create.add_argument("--constraints", default="")
    create.add_argument("--checks", type=json.loads, default=[], help="验收条件 JSON 数组")
    for action in ("status", "evidence", "pause", "resume", "cancel", "steer"):
        cmd = cmds.add_parser(action)
        cmd.add_argument("id")
        if action not in ("status", "evidence"):
            cmd.add_argument("--version", type=int, required=True)
        if action == "steer":
            cmd.add_argument("--request-id", required=True)
            cmd.add_argument("--text", required=True, help="填 - 从标准输入读取")
    payload = vars(parser.parse_args(argv))
    root = payload.pop("data_dir")
    desktop = "~/Library/Application Support/Personal OS"
    if root is None:
        if isolated_workspace():
            parser.error("隔离测试需要指定 --data-dir")
        root = desktop
    elif not root.strip():
        parser.error("数据目录不能为空")
    elif isolated_workspace() and Path(root).expanduser().resolve() == Path(desktop).expanduser().resolve():
        parser.error("隔离测试需要独立的数据目录")
    for key in ("goal", "text"):
        if payload.get(key) == "-":
            payload[key] = sys.stdin.read(LIMIT + 1).strip()
    try:
        print(json.dumps(send(root, payload), ensure_ascii=False))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
