"""Servidor mock OpenAI-compatible para pruebas locales y smoke (solo biblioteca estándar)."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

RECEIVED: list[dict[str, Any]] = []
_LOCK = threading.Lock()


class MockLLMHandler(BaseHTTPRequestHandler):
    """Manejador HTTP mínimo para chat, embeddings, salud e inspección en memoria."""

    def log_message(self, format: str, *args: Any) -> None:
        """Silencia los logs de peticiones para no registrar cuerpos."""

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(200, {"status": "ok"})
            return
        if self.path == "/_requests":
            with _LOCK:
                snapshot = list(RECEIVED)
            self._send_json(200, snapshot)
            return
        self._send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if self.path == "/_reset":
            with _LOCK:
                RECEIVED.clear()
            self._send_json(200, {"status": "reset"})
            return

        if self.path == "/v1/chat/completions":
            body = self._read_json_body()
            with _LOCK:
                RECEIVED.append(body)
                req_num = len(RECEIVED)
            self._send_json(
                200,
                {
                    "id": f"chatcmpl-mock-{req_num}",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": body.get("model", "mock-chat"),
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "mock-ok"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                },
            )
            return

        if self.path == "/v1/embeddings":
            body = self._read_json_body()
            with _LOCK:
                RECEIVED.append(body)
            raw_input = body.get("input", "")
            inputs = raw_input if isinstance(raw_input, list) else [raw_input]
            self._send_json(
                200,
                {
                    "object": "list",
                    "data": [
                        {"object": "embedding", "index": idx, "embedding": [0.0, 0.0, 0.0]}
                        for idx, _ in enumerate(inputs)
                    ],
                    "model": body.get("model", "mock-embed"),
                    "usage": {"prompt_tokens": len(inputs), "total_tokens": len(inputs)},
                },
            )
            return

        self._send_json(404, {"error": "not_found"})


def build_server(port: int = 8080, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    """Construye el servidor HTTP en la dirección y puerto indicados."""
    return ThreadingHTTPServer((host, port), MockLLMHandler)


if __name__ == "__main__":
    build_server(8080, host="0.0.0.0").serve_forever()  # noqa: S104
