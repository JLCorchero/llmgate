"""Servidor mock OpenAI-compatible para pruebas locales y smoke (solo biblioteca estándar)."""

import json
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

RECEIVED: list[dict[str, Any]] = []
MODEL_MODES: dict[str, str] = {}
ALLOWED_MODES = frozenset({"503", "503_once", "503pii", "cut", "hang", "json", "tool"})
HANG_TIMEOUT_S = 10.0
_LOCK = threading.Lock()
_HANG_EVENT = threading.Event()


class _MockHTTPServer(ThreadingHTTPServer):
    """Servidor HTTP multihilo con reutilización de dirección y enlace opcional al par."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self, server_address: tuple[str, int], handler_class: type[BaseHTTPRequestHandler]
    ):
        super().__init__(server_address, handler_class)
        self.dual: DualMockServer | None = None

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Silencia solo los cortes de conexión del cliente (p. ej. timeout en `hang`)."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class MockLLMHandler(BaseHTTPRequestHandler):
    """Manejador HTTP mínimo para chat, embeddings, salud e inspección en memoria."""

    def log_message(self, format: str, *args: Any) -> None:
        """Silencia los logs de peticiones para no registrar cuerpos."""

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            self.close_connection = True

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

    def _first_tool_name(self, body: dict[str, Any]) -> str:
        tools = body.get("tools")
        if isinstance(tools, list) and tools:
            first = tools[0]
            if isinstance(first, dict):
                fn = first.get("function")
                if isinstance(fn, dict) and isinstance(fn.get("name"), str) and fn["name"]:
                    return str(fn["name"])
        return "mock_tool"

    def do_POST(self) -> None:
        global _HANG_EVENT
        if self.path == "/_reset":
            with _LOCK:
                RECEIVED.clear()
                MODEL_MODES.clear()
                prev_hang = _HANG_EVENT
                _HANG_EVENT = threading.Event()
                prev_hang.set()
            dual = getattr(self.server, "dual", None)
            if dual is not None:
                dual.set_primary_open(True)
            self._send_json(200, {"status": "reset"})
            return

        if self.path == "/_listener":
            payload = self._read_json_body()
            primary_state = payload.get("primary")
            if (
                set(payload.keys()) != {"primary"}
                or not isinstance(primary_state, str)
                or primary_state not in ("closed", "open")
            ):
                self._send_json(400, {"error": "invalid_listener_state"})
                return
            dual = getattr(self.server, "dual", None)
            if dual is None:
                self._send_json(400, {"error": "dual_listener_unavailable"})
                return
            dual.set_primary_open(primary_state == "open")
            self._send_json(200, {"status": "ok", "primary": primary_state})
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
                model_key = str(body.get("model", ""))
                mode = MODEL_MODES.get(model_key)
                if mode == "503_once":
                    MODEL_MODES.pop(model_key, None)
                hang_event = _HANG_EVENT
            if mode in ("503", "503_once"):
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
            if mode == "hang":
                hang_event.wait(timeout=HANG_TIMEOUT_S)
                self._send_json(
                    503, {"error": {"message": "mock_hang_released", "type": "server_error"}}
                )
                return
            if body.get("stream") is True:
                self._send_sse(body, req_num, cut=(mode == "cut"))
                return
            if mode == "json":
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
                                "message": {
                                    "role": "assistant",
                                    "content": json.dumps({"ok": True, "status": "ok"}),
                                },
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    },
                )
                return
            if mode == "tool":
                tool_name = self._first_tool_name(body)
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
                                "message": {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "id": f"call_mock_{req_num}",
                                            "type": "function",
                                            "function": {
                                                "name": tool_name,
                                                "arguments": json.dumps({"status": "ok"}),
                                            },
                                        }
                                    ],
                                },
                                "finish_reason": "tool_calls",
                            }
                        ],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    },
                )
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


def build_server(port: int = 8080, host: str = "127.0.0.1") -> _MockHTTPServer:
    """Construye el servidor HTTP en la dirección y puerto indicados."""
    return _MockHTTPServer((host, port), MockLLMHandler)


class DualMockServer:
    """Gestiona los dos servidores HTTP (puerto general y puerto del primario)."""

    def __init__(
        self,
        main_port: int = 8080,
        primary_port: int = 8081,
        host: str = "127.0.0.1",
    ) -> None:
        self.host = host
        self._listener_lock = threading.Lock()
        self.main_server: _MockHTTPServer = build_server(main_port, host=host)
        self.main_server.dual = self
        self.primary_server: _MockHTTPServer | None = build_server(primary_port, host=host)
        self.primary_server.dual = self
        self.main_port: int = int(self.main_server.server_address[1])
        self.primary_port: int = int(self.primary_server.server_address[1])
        self._main_thread: threading.Thread | None = None
        self._primary_thread: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        with self._listener_lock:
            if self._started:
                return
            self._started = True
            self._main_thread = threading.Thread(target=self.main_server.serve_forever, daemon=True)
            self._main_thread.start()
            if self.primary_server is not None:
                self._primary_thread = threading.Thread(
                    target=self.primary_server.serve_forever, daemon=True
                )
                self._primary_thread.start()

    def set_primary_open(self, is_open: bool) -> None:
        """Abre o cierra de verdad el socket del puerto primario de forma idempotente."""
        with self._listener_lock:
            if is_open:
                if self.primary_server is not None:
                    return
                server = build_server(self.primary_port, host=self.host)
                server.dual = self
                self.primary_server = server
                if self._started:
                    thread = threading.Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    self._primary_thread = thread
                return

            server_to_close = self.primary_server
            thread_to_join = self._primary_thread
            self.primary_server = None
            self._primary_thread = None
            if server_to_close is not None:
                if thread_to_join is not None:
                    server_to_close.shutdown()
                server_to_close.server_close()
            if thread_to_join is not None and thread_to_join is not threading.current_thread():
                thread_to_join.join(timeout=2)

    def close(self) -> None:
        # Despertar posibles peticiones en `hang` antes de apagar.
        with _LOCK:
            _HANG_EVENT.set()
        self.set_primary_open(False)
        with self._listener_lock:
            main_thread = self._main_thread
            self._main_thread = None
            self._started = False
            if main_thread is not None:
                self.main_server.shutdown()
            self.main_server.server_close()
            if main_thread is not None and main_thread is not threading.current_thread():
                main_thread.join(timeout=2)


def build_dual_servers(
    main_port: int = 8080,
    primary_port: int = 8081,
    host: str = "127.0.0.1",
) -> DualMockServer:
    """Construye los dos servidores (general y primario) en el host indicado."""
    return DualMockServer(main_port=main_port, primary_port=primary_port, host=host)


def main() -> None:
    """Arranca los puertos 8080 y 8081 en 0.0.0.0 y termina limpiamente ante señales."""
    stop_event = threading.Event()
    dual = build_dual_servers(8080, 8081, host="0.0.0.0")  # noqa: S104

    def _handle_stop(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    dual.start()
    try:
        stop_event.wait()
    finally:
        dual.close()


if __name__ == "__main__":
    main()
