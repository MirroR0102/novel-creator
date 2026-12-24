from __future__ import annotations

import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any
from urllib.parse import urlparse


class FakeLlmState:
    def __init__(self) -> None:
        self.valid_key = "sk-fake-" + secrets.token_hex(8)
        self.models = ["fake-chat", "fake-chat-mini"]


STATE = FakeLlmState()


class FakeLlmHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _auth_key(self) -> str:
        header = self.headers.get("Authorization", "")
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return ""

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/")
        if path not in {"/models", "/v1/models"}:
            self._send(404, {"error": {"message": "not found"}})
            return
        if self._auth_key() != STATE.valid_key:
            self._send(401, {"error": {"message": "invalid api key", "code": "invalid_api_key"}})
            return
        self._send(200, {"data": [{"id": name} for name in STATE.models]})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/")
        if path not in {"/chat/completions", "/v1/chat/completions"}:
            self._send(404, {"error": {"message": "not found"}})
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        payload = json.loads(raw.decode("utf-8") or "{}")
        if self._auth_key() != STATE.valid_key:
            self._send(401, {"error": {"message": "invalid api key", "code": "invalid_api_key"}})
            return
        model = payload.get("model")
        if model not in STATE.models:
            self._send(404, {"error": {"message": f"model {model} not found", "code": "model_not_found"}})
            return
        self._send(
            200,
            {
                "choices": [
                    {"message": {"role": "assistant", "content": "pong"}},
                ]
            },
        )


class FakeLlmServer:
    def __init__(self) -> None:
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlmHandler)
        self._thread = Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
