"""Servidor mock OpenAI-compatible para pruebas locales y smoke (solo biblioteca estándar)."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

RECEIVED: list[dict[str, Any]] = []
MODEL_MODES: dict[str, str] = {}
ALLOWED_MODES = frozenset({"503", "503pii", "cut"})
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

    def _send_sse(self, body: dict[str, Any], req_num: int, *, cut: bool = False) -> None:
        """Responde con una secuencia `chat.completion.chunk` compatible con OpenAI (SSE)."""
        base: dict[str, Any] = {
            "id": f"chatcmpl-mock-{req_num}",
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": body.get("model", "mock-chat"),
        }
        events: list[dict[str, Any]] = [
            {
                **base,
                "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
            },
            {
                **base,
                "choices": [{"index": 0, "delta": {"content": "mock-"}, "finish_reason": None}],
            },
            {**base, "choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        ]
        if cut:
            events = events[:2]
        else:
            stream_options = body.get("stream_options")
            if isinstance(stream_options, dict) and stream_options.get("include_usage") is True:
                events.append(
                    {
                        **base,
                        "choices": [],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    }
                )

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        for event in events:
            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
        if not cut:
            self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        if cut:
            self.close_connection = True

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
                MODEL_MODES.clear()
            self._send_json(200, {"status": "reset"})
            return

        if self.path == "/_mode":
            modes = self._read_json_body()
            if any(
                not isinstance(mode, str) or mode not in ALLOWED_MODES for mode in modes.values()
            ):
                self._send_json(400, {"error": "invalid_mode"})
                return
            with _LOCK:
                MODEL_MODES.update({str(k): str(v) for k, v in modes.items()})
            self._send_json(200, {"status": "ok"})
            return

        if self.path == "/v1/chat/completions":
            body = self._read_json_body()
            with _LOCK:
                RECEIVED.append(body)
                req_num = len(RECEIVED)
                mode = MODEL_MODES.get(str(body.get("model", "")))
            if mode == "503":
                self._send_json(
                    503, {"error": {"message": "mock_unavailable", "type": "server_error"}}
                )
                return
            if mode == "503pii":
                self._send_json(
                    503,
                    {"error": {"message": "mock_unavailable 12345678Z", "type": "server_error"}},
                )
                return
            if body.get("stream") is True:
                self._send_sse(body, req_num, cut=(mode == "cut"))
                return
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


class DualMockServer:
    """Gestiona los dos servidores HTTP (puerto general y puerto del primario)."""

    def __init__(
        self,
        main_port: int = 8080,
        primary_port: int = 8081,
        host: str = "127.0.0.1",
    ) -> None:
        self.host = host
        self.main_server = build_server(main_port, host=host)
        self.primary_server = build_server(primary_port, host=host)
        self.main_port: int = int(self.main_server.server_address[1])
        self.primary_port: int = int(self.primary_server.server_address[1])
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for server in (self.main_server, self.primary_server):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self._threads.append(thread)

    def close(self) -> None:
        for server in (self.primary_server, self.main_server):
            server.shutdown()
            server.server_close()
        for thread in self._threads:
            thread.join(timeout=2)
        self._threads.clear()


def build_dual_servers(
    main_port: int = 8080,
    primary_port: int = 8081,
    host: str = "127.0.0.1",
) -> DualMockServer:
    """Construye los dos servidores (general y primario) en el host indicado."""
    return DualMockServer(main_port=main_port, primary_port=primary_port, host=host)


if __name__ == "__main__":
    build_server(8080, host="0.0.0.0").serve_forever()  # noqa: S104
