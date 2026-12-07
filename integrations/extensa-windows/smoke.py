"""Run the desktop against a mock Chat Completions server on a Windows x64 runner."""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "qwen4-abliterated"


def run(root, evidence, executable=None):
    evidence.mkdir(parents=True, exist_ok=True)
    project = evidence / "project"
    project.mkdir(exist_ok=True)
    prompt = "Pipeline check " + uuid.uuid4().hex
    answer = "EXTENSA_OK_" + uuid.uuid4().hex
    observed = []

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body, kind="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                payload = {"status": "ok", "sleeping": False, "model": MODEL, "max_ctx": 131072}
            elif self.path == "/v1/models":
                payload = {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "extensa", "max_model_len": 131072}]}
            else:
                self.send_error(404)
                return
            self.reply(json.dumps(payload).encode())

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            targeted = any(m.get("role") == "user" and prompt in json.dumps(m.get("content")) for m in data.get("messages", []))
            streaming = data.get("stream") is True
            observed.append({"model": data.get("model"), "probe": targeted, "stream": streaming})
            if data.get("model") != MODEL:
                self.send_error(404, "Unknown local model")
                return
            content = answer if targeted else "Ready"
            common = {"id": "chatcmpl-" + uuid.uuid4().hex, "created": int(time.time()), "model": MODEL}
            usage = {"prompt_tokens": 9, "completion_tokens": 4, "total_tokens": 13}
            if not streaming:
                message = {"role": "assistant", "content": content}
                reply = dict(common, object="chat.completion", choices=[{"index": 0, "message": message, "finish_reason": "stop"}], usage=usage)
                self.reply(json.dumps(reply).encode())
                return
            chunks = [([{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}], {}),
                      ([{"index": 0, "delta": {"content": content}, "finish_reason": None}], {}),
                      ([{"index": 0, "delta": {}, "finish_reason": "stop"}], {}), ([], {"usage": usage})]
            events = [json.dumps(dict(common, object="chat.completion.chunk", choices=choices, **extra)) for choices, extra in chunks]
            self.reply("".join("data: " + event + "\n\n" for event in events + ["[DONE]"]).encode(), "text/event-stream")

    screenshot = evidence / "qwen-chat.png"
    transcript = evidence / "qwen-chat.md"
    automation = evidence / "steps.json"
    steps = [{"wait_ready": 60000}, {"new_thread": str(project)}, {"wait_idle": 30000},
             {"send": prompt}, {"wait": 750}, {"wait_idle": 60000}, {"wait": 300},
             {"transcript": "export:" + str(transcript)}, {"snapshot": str(screenshot)}, {"quit": True}]
    automation.write_text(json.dumps(steps), encoding="utf-8")
    env = dict(os.environ, EXTENSA_HOME=str(root), CODEX_GUI_AUTOMATION=str(automation),
               EXTENSA_DESKTOP_SMOKE="1")
    with ThreadingHTTPServer(("127.0.0.1", 8087), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            launcher = Path(__file__).with_name("Start Qwen.pyw")
            command = [str(executable.resolve())] if executable else [sys.executable, str(launcher)]
            subprocess.run(command, cwd=evidence, env=env, check=True, timeout=600)
        finally:
            server.shutdown()
            worker.join()
            (evidence / "requests.json").write_text(json.dumps(observed, indent=2), encoding="utf-8")
    assert any(r == {"model": MODEL, "probe": True, "stream": True} for r in observed), observed
    assert answer in transcript.read_text(encoding="utf-8"), "GUI transcript lacks the backend reply"
    assert screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "GUI screenshot is missing or invalid"
    for journal in (root / "extensa-desktop" / "codex-home").rglob("rollout-*.jsonl"):
        for line in journal.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            item = record.get("payload", {})
            assistant = item.get("role") == "assistant" or item.get("type") == "agent_message"
            if record.get("type") == "response_item" and assistant and answer in json.dumps(item):
                print("Passed model, streaming, Codex journal, GUI transcript and screenshot checks")
                return
    raise AssertionError("Codex journal lacks the assistant response")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--exe", type=Path, help="Test the packaged Windows launcher")
    args = parser.parse_args()
    run(args.root.resolve(), args.evidence.resolve(), args.exe)
