"""End-to-end test of examples/openai_chat.py against a loopback endpoint.

No network and no API key: the example is pointed at a local server that streams
the reply in chunks which deliberately split placeholders in half. The behaviour
worth pinning is exactly that -- "<PHO" + "NE_1>" must still come out as the real
number, because the restore happens while the stream is arriving.
"""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
EXAMPLE = os.path.join(ROOT, "examples", "openai_chat.py")

# Three deltas whose boundaries cut both placeholders apart.
CHUNKS = ["Reached you on <PHO", "NE_1> and will reply to <EMA", "IL_1>."]

# Same, plus a placeholder this vault never issued.
CHUNKS_WITH_UNKNOWN = ["Reached you on <PHO", "NE_1>. Ticket <TICKET_9", "> stays as it is."]


def start_server(chunks=CHUNKS):
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            received["messages"] = body.get("messages", [])
            received["model"] = body.get("model")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in chunks:
                event = {"choices": [{"delta": {"content": piece}}]}
                self.wfile.write(b"data: " + json.dumps(event).encode("utf-8") + b"\n\n")
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, received


def test_example_masks_sends_and_restores_a_streamed_reply():
    server, received = start_server()
    try:
        env = dict(
            os.environ,
            PYTHONPATH=SRC,
            OPENAI_API_KEY="sk-test-not-a-real-key",
            OPENAI_BASE_URL="http://127.0.0.1:%d/v1" % server.server_address[1],
            OPENAI_MODEL="fake-model",
        )
        proc = subprocess.run(
            [sys.executable, EXAMPLE, "call 13800138000 or a@b.com"],
            capture_output=True,
            env=env,
            cwd=ROOT,
            timeout=60,
        )
    finally:
        server.shutdown()

    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    out = proc.stdout.decode("utf-8")
    assert "13800138000" in out and "a@b.com" in out
    assert "<PHO" not in out and "<EMA" not in out

    # Whatever the model saw, it was not the real values.
    user_message = received["messages"][-1]["content"]
    assert "13800138000" not in user_message
    assert "a@b.com" not in user_message
    assert "<PHONE_1>" in user_message and "<EMAIL_1>" in user_message
    assert received["model"] == "fake-model"

    # And the instructions tell the model to hand placeholders back untouched.
    assert "exactly as written" in received["messages"][0]["content"]


def test_example_leaves_unknown_placeholders_alone():
    # The vault knows PHONE_1 but not TICKET_9, so the latter has to survive as-is
    # instead of being stripped or expanded into something.
    server, received = start_server(CHUNKS_WITH_UNKNOWN)
    try:
        env = dict(
            os.environ,
            PYTHONPATH=SRC,
            OPENAI_API_KEY="sk-test-not-a-real-key",
            OPENAI_BASE_URL="http://127.0.0.1:%d/v1" % server.server_address[1],
        )
        proc = subprocess.run(
            [sys.executable, EXAMPLE, "call 13800138000"],
            capture_output=True,
            env=env,
            cwd=ROOT,
            timeout=60,
        )
    finally:
        server.shutdown()

    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    out = proc.stdout.decode("utf-8")
    assert "13800138000" in out
    assert "<TICKET_9>" in out
    assert "<TICKET_9" not in out.replace("<TICKET_9>", "")  # not left split either


def test_example_without_a_key_explains_what_is_missing():
    env = dict(os.environ, PYTHONPATH=SRC)
    env.pop("OPENAI_API_KEY", None)
    proc = subprocess.run([sys.executable, EXAMPLE, "hi"], capture_output=True, env=env, cwd=ROOT, timeout=60)
    assert proc.returncode == 2
    assert b"OPENAI_API_KEY" in proc.stderr
