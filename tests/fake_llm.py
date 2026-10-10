"""A scripted chat-completions endpoint for driving DeepSeek Harness without a real model."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _chunks(delta: dict, finish: str) -> bytes:
    frames = [{"id": "fake", "object": "chat.completion.chunk", "model": "fake", "choices": [{"index": 0, "delta": {"role": "assistant", **delta}, "finish_reason": None}]},
              {"id": "fake", "object": "chat.completion.chunk", "model": "fake", "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
               "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}]
    return b"".join(f"data: {json.dumps(frame, ensure_ascii=False)}\n\n".encode() for frame in frames) + b"data: [DONE]\n\n"


class FakeModel:
    """``script(body)`` returns ("tool", name_suffix, arguments) or ("text", text) for each request."""

    def __init__(self, script):
        self.script = script
        self.requests: list[dict] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                fake.requests.append(body)
                step = fake.script(body)
                if step[0] == "tool":
                    name = next(t["function"]["name"] for t in body.get("tools", []) if t["function"]["name"].endswith(step[1]))
                    call = {"index": 0, "id": f"call_{len(fake.requests)}", "type": "function", "function": {"name": name, "arguments": json.dumps(step[2])}}
                    payload = _chunks({"content": "", "tool_calls": [call]}, "tool_calls")
                else:
                    payload = _chunks({"content": step[1]}, "stop")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def tool_results(body: dict) -> list[str]:
    """Text of every tool result the harness sent back, oldest first."""
    found = []
    for message in body.get("messages", []):
        if message.get("role") == "tool":
            content = message.get("content")
            found.append("".join(c.get("text", "") for c in content) if isinstance(content, list) else str(content))
    return found


def offered_tools(body: dict) -> list[str]:
    return [t["function"]["name"] for t in body.get("tools", [])]
