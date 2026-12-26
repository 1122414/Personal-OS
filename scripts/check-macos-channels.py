"""Exercise installed Codex and Kimi clients with fake answers and no subscription calls.

Run explicitly on a Mac with both CLIs. The synthetic provider is local to this
process. Its output never invokes a tool or counts as a real model evaluation.
"""

import base64
import json
import os
import shlex
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import runtime
from server.store import Store

ANSWERS = {"codex": "本地主会话回复", "kimi": "本地协作建议"}
PLAN = {"strategy": "pair", "reason": "核对并行会话", "peer_assignment": "核对用词"}
# Distinct 2x2 PNGs. Check actual bytes at the provider, never just a file name in a prompt.
SHARED = "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGPokUkCIgYIBQAdzgQppS5qwAAAAABJRU5ErkJggg=="
DIRECT = "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGPg9/0NRAwQCgAh4gVd+BzeqgAAAABJRU5ErkJggg=="


def responses_sse(model, text, index):
    item = {"id": f"msg_{index}", "type": "message", "role": "assistant", "status": "in_progress", "content": []}
    response = {"id": f"resp_{index}", "object": "response", "created_at": int(time.time()),
                "model": model, "status": "in_progress", "output": []}
    content = {"item_id": item["id"], "output_index": 0, "content_index": 0}
    part = {"type": "output_text", "text": "", "annotations": []}
    yield {"type": "response.created", "response": response}
    yield {"type": "response.output_item.added", "output_index": 0, "item": item}
    yield {"type": "response.content_part.added", **content, "part": part}
    yield {"type": "response.output_text.delta", **content, "delta": text}
    yield {"type": "response.output_text.done", **content, "text": text}
    part.update(text=text)
    yield {"type": "response.content_part.done", **content, "part": part}
    item.update(status="completed", content=[part])
    yield {"type": "response.output_item.done", "output_index": 0, "item": item}
    response.update(status="completed", output=[item], usage={"input_tokens": 30, "output_tokens": 10, "total_tokens": 40})
    yield {"type": "response.completed", "response": response}


def chat_sse(model, text, index):
    for delta, reason in [({"role": "assistant", "content": text}, None), ({}, "stop")]:
        yield {"id": f"chatcmpl-test-{index}", "object": "chat.completion.chunk", "model": model,
               "created": int(time.time()), "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}


class Replies(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        if self.path not in ("/v1/responses", "/v1/chat/completions") or not 0 < length < 2_000_000:
            self.send_error(400)
            return
        request = json.loads(self.rfile.read(length))
        schema = request.get("text", {}).get("format", {}).get("schema", {})
        is_chat = self.path.endswith("/chat/completions")
        sender, other = ("kimi", "codex") if is_chat else ("codex", "kimi")
        planning = "strategy" in schema.get("properties", {})
        if hasattr(self.server, "file_inputs"):
            content = json.dumps(request.get("input") or request.get("messages"), ensure_ascii=False)
            self.server.file_inputs.append(("planner" if planning else sender,
                                            "data:image/png;base64," + SHARED in content,
                                            "data:image/png;base64," + DIRECT in content,
                                            "only-from-document" in content))
        if ANSWERS[other] in json.dumps(request.get("input") or request.get("messages"), ensure_ascii=False):
            self.server.received.add(sender)
        self.server.calls.append("planner" if planning else sender)
        metadata = request.get("client_metadata", {}).get("x-codex-turn-metadata") or "{}"
        level = (request.get("thinking") or {}).get("effort") if is_chat else (
            json.loads(metadata).get("reasoning_effort") or (request.get("reasoning") or {}).get("effort"))
        if level == "persistent":
            assert "<persistent_mode>" in json.dumps(request.get("input")), "Missing native persistent mode"
        self.server.choices.append((request["model"], level))
        answer = json.dumps(PLAN, ensure_ascii=False) if planning else ANSWERS[sender]
        generate = chat_sse if is_chat else responses_sse
        lines = []
        for seq, data in enumerate(generate(request["model"], answer, len(self.server.calls))):
            if not is_chat:
                lines.append("event: " + data["type"] + "\n")
                data["sequence_number"] = seq
            lines.append("data: " + json.dumps(data, ensure_ascii=False) + "\n\n")
        if is_chat:
            lines.append("data: [DONE]\n\n")
        payload = "".join(lines).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def exercise(store, server):
    def wait(key, kind="mission"):
        end = time.monotonic() + 65
        while key in store._workers and time.monotonic() < end:
            time.sleep(0.1)
        if key in store._workers:
            raise TimeoutError("Local CLI did not finish")
        return store.get(kind, key)

    astra = "gpt-6.3-astra"
    turn = store.action("chat_partner", {"request_id": "test-chat-qing", "partner": "qing", "question": "本机对话测试",
                                         "model": astra, "effort": "low"})
    chat = wait(turn["id"], "partner_turn")
    assert chat["status"] == "Finished" and chat["answer"] == ANSWERS["codex"], "Codex app-server chat failed"
    assert server.choices == [(astra, "low")], server.choices
    print("PASS private chat using the local Responses fixture, Low")
    sessions = []
    for main, peer in [("codex", "kimi"), ("kimi", "codex")]:
        if main == "codex":
            inputs = {"new_blank": True, "mode": "auto", "planner_model": astra, "planner_effort": "high",
                      "model": astra, "effort": "persistent", "peer_model": "fixture-k3", "peer_effort": "high"}
        else:
            inputs = {"standalone": True, "mode": "pair", "model": "fixture-k3", "effort": "max",
                      "peer_model": astra, "peer_effort": "ultra"}
        mission = store.action("create_mission", {
            **inputs, "request_id": "test-" + main, "goal": "讨论用词，只回复一句话，不调用工具。",
            "runtime": main, "peer_runtime": peer,
        })
        item = wait(mission["id"])
        assert (item["project_id"] is None) == (main == "kimi") and len(store.all("project")) == 1
        assert item["status"] == "NeedsReview" and item["strategy"] == "pair", (main, item["status"], item["note"])
        runs = [r for r in store.all("agent_run") if r.get("mission_id") == item["id"]]
        assert len(runs) == 3 and all(r["status"] == "Finished" and r["process_started_at"] for r in runs)
        assert all(r["result"] == ANSWERS[r["runtime"]] for r in runs)
        assert all((r["model"], r["effort"]) == (inputs["model"], inputs["effort"]) for r in runs if r["runtime"] == main)
        ids = [r.get("external_id") for r in runs if r["runtime"] == main]
        assert len(ids) == 2 and ids[0] and ids[0] == ids[1], (main, "lost native session")
        assert main in server.received, (main, "peer output missing")
        sessions.append((item, ids[0]))
        print(f"PASS {main} resumed with {peer} evidence. No file check, so manual review required.")
    assert sorted(server.calls) == ["codex"] * 4 + ["kimi"] * 3 + ["planner"]
    assert server.choices[1] == (astra, "high"), server.choices
    assert sorted(server.choices[2:5]) == sorted([(astra, "persistent")] * 2 + [("k3", "high")]), server.choices
    assert sorted(server.choices[5:]) == sorted([("k3", "max")] * 2 + [(astra, "ultra")]), server.choices
    print("PASS model and effort on planner, main, peer and resume", server.choices)
    for (item, native), model in zip(sessions, [astra, "k3"]):
        follow = store.action("continue_mission", {"id": item["id"], "version": item["version"], "target": "writer",
                              "request_id": "follow-" + model, "text": "再核对一次。", "effort": "high"})
        updated = wait(follow["id"])
        assert updated["status"] == "NeedsReview", updated["note"]
        latest = store.get("agent_run", updated["evidence"]["run_id"])
        assert latest["external_id"] == native and latest["resumed"] and latest["effort"] == "high"
        assert server.choices[-1] == (model, "high"), server.choices
    assert len(server.choices) == 10
    print("PASS changed effort on both native sessions, 10 local fixture replies, no external inference")

    server.file_inputs = []
    shared = [{"name": "共享.png", "base64": SHARED},
              {"name": "说明.md", "base64": base64.b64encode(b"only-from-document").decode()}]
    direct = [{"name": "补充.png", "base64": DIRECT}]
    chat = store.action("chat_partner", {"request_id": "private-image", "partner": "yan", "question": "看图",
                        "attachments": direct, "model": astra})
    assert wait(chat["id"], "partner_turn")["status"] == "Finished"
    assert server.file_inputs == [("codex", False, True, False)]
    for main, peer in (("codex", "kimi"), ("kimi", "codex")):
        server.file_inputs.clear()
        models = {"codex": astra, "kimi": "fixture-k3"}
        target = store.action("create_mission", {
            "standalone": True, "request_id": "files-" + main, "goal": "根据附件讨论，只回复，不用工具。",
            "mode": "auto", "planner_model": astra, "runtime": main, "model": models[main], "effort": "high",
            "peer_runtime": peer, "peer_model": models[peer], "peer_effort": "high", "attachments": shared})
        item = wait(target["id"])
        assert item["status"] == "NeedsReview" and item["strategy"] == "pair", item["note"]
        assert sorted(server.file_inputs) == sorted((s, True, False, True) for s in ("planner", main, peer, main)), server.file_inputs
        previous = store.get("agent_run", item["evidence"]["run_id"])
        assert not any(Path(item["work_path"]).iterdir())
        new = store.action("continue_mission", {"id": item["id"], "version": item["version"], "text": "看这张新图",
                           "request_id": "direct-image-" + main, "target": "writer", "effort": "max", "attachments": direct})
        after = wait(new["id"])
        assert after["status"] == "NeedsReview", after["note"]
        final = store.get("agent_run", after["evidence"]["run_id"])
        assert final["external_id"] == previous["external_id"] and final["resumed"]
        assert len(server.file_inputs) == 5 and server.file_inputs[-1][0] == main and server.file_inputs[-1][2]
        assert server.choices[-1] == ("k3" if main == "kimi" else astra, "max")
        print(f"PASS {main} native images, document, planner, peer, scoped resume, Max")


def check(root, server):
    codex, kimi = shutil.which("codex"), shutil.which("kimi")
    if not codex or not kimi or not Path("/usr/bin/sandbox-exec").is_file():
        raise SystemExit("Requires macOS sandbox-exec and both CLIs on PATH")
    for name in (".codex", ".kimi-code", "tmp"):
        (root / name).mkdir(mode=0o700)
    url = f"http://127.0.0.1:{server.server_port}/v1"
    # Additional OS-level restriction, including for the planner and the resumed writer.
    restriction = f'(deny network-outbound)(allow network-outbound (remote tcp "localhost:{server.server_port}"))'
    wrapper = root / "codex-local"
    prefix = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)" + restriction, codex]
    wrapper.write_text("#!/bin/sh\nexec " + shlex.join(prefix) + ' "$@"\n')
    wrapper.chmod(0o700)
    (root / ".codex/config.toml").write_text(f"""
model_provider = "fixture"
model = "local-test"
[model_providers.fixture]
name = "Fixture"
base_url = "{url}"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
""")
    (root / ".codex/models_cache.json").write_text(json.dumps({"models": [
        {"slug": "gpt-6.3-astra", "supported_reasoning_levels": [
            {"effort": e} for e in ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")]}
    ]}))
    (root / ".kimi-code/config.toml").write_text(f"""
default_model = "fixture"
[providers.fixture]
type = "kimi"
base_url = "{url}"
api_key = "offline-placeholder"
[models.fixture]
provider = "fixture"
model = "local-test"
max_context_size = 128000
[models.fixture-k3]
provider = "fixture"
model = "k3"
capabilities = ["thinking", "always_thinking", "tool_use", "image_in"]
support_efforts = ["low", "high", "max"]
default_effort = "low"
max_context_size = 128000
""")
    env = {"HOME": str(root), "CFFIXED_USER_HOME": str(root), "LANG": "en_US.UTF-8", "USER": "test",
           "PATH": os.environ["PATH"], "CODEX_HOME": str(root / ".codex"), "KIMI_CODE_HOME": str(root / ".kimi-code"),
           "TMPDIR": str(root / "tmp"), "NO_PROXY": "127.0.0.1"}
    profile = runtime.sandbox_profile
    with (patch.dict(os.environ, env, clear=True), patch.object(runtime, "RUN_TIMEOUT", 25),
          patch.object(runtime, "sandbox_profile", lambda *args: profile(*args) + restriction)):
        store = Store(root / "data/db.sqlite3")
        try:
            store.action("save_settings", {"kimi_command": kimi, "codex_command": str(wrapper)})
            exercise(store, server)
        finally:
            store.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for active assertions")
    with (tempfile.TemporaryDirectory(prefix="pos-local-contract-") as directory,
          ThreadingHTTPServer(("127.0.0.1", 0), Replies) as server):
        server.calls, server.received, server.choices = [], set(), []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            check(Path(directory).resolve(), server)
        finally:
            server.shutdown()
