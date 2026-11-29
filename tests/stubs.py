"""A tiny fake of the Colab proxy, good enough to test against offline."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "test-token-123"


class StubHandler(BaseHTTPRequestHandler):
    models = ["qwen3.8:27b", "devstral:24b"]
    require_token = True
    tags_status = 200

    def log_message(self, *args):  # keep pytest output clean
        pass

    def _authorised(self) -> bool:
        if not self.require_token:
            return True
        return self.headers.get("authorization") == f"Bearer {TOKEN}"

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - stdlib naming
        if not self._authorised():
            self._json({"detail": "invalid or missing token"}, status=401)
            return

        if self.path == "/health":
            self._json({"ok": True, "upstream": "http://127.0.0.1:11434", "models": self.models})
        elif self.path == "/api/tags":
            if self.tags_status != 200:
                self._json({"detail": "nope"}, status=self.tags_status)
                return
            self._json(
                {
                    "models": [
                        {
                            "name": name,
                            "size": 18_000_000_000,
                            "details": {
                                "parameter_size": "27B",
                                "quantization_level": "Q4_K_M",
                            },
                        }
                        for name in self.models
                    ]
                }
            )
        elif self.path == "/v1/models":
            self._json({"data": [{"id": name} for name in self.models]})
        else:
            self._json({"detail": "not found"}, status=404)

    def do_POST(self):  # noqa: N802 - stdlib naming
        # Read the body before answering, otherwise a 401 can reset the socket
        # under the client's feet on Windows.
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        if not self._authorised():
            self._json({"detail": "invalid or missing token"}, status=401)
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self._json({"detail": "bad json"}, status=400)
            return

        if payload.get("stream"):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for piece in ("he", "llo"):
                chunk = {"choices": [{"delta": {"content": piece}}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        self._json({"choices": [{"message": {"role": "assistant", "content": "ready"}}]})


@contextmanager
def running_server(**overrides) -> Iterator[tuple[str, str]]:
    """Yield ``(base_url_with_v1, root_url)`` for a throwaway stub server."""
    handler = type("Handler", (StubHandler,), overrides)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}/v1", f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
