"""Tests del adaptador `ProxyLlmClient` contra servidor HTTP local (sin red externa, T4)."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from llmgate.gate.adapters.litellm_client import ProxyLlmClient
from llmgate.gate.domain.outcome import (
    GuardrailRejection,
    InfraError,
    LlmRequest,
    Response,
)
from llmgate.gate.ports import LlmClient


@contextmanager
def _local_server(
    handler_cls: type[BaseHTTPRequestHandler],
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Levanta un `ThreadingHTTPServer` en un puerto efímero local y lo cierra al salir."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    server.recorded: list[dict[str, Any]] = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}", server.recorded  # type: ignore[attr-defined]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _make_handler(
    status: int,
    payload: Any,
    *,
    headers: dict[str, str] | None = None,
    delay_s: float = 0.0,
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return None

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            self.server.recorded.append(  # type: ignore[attr-defined]
                {
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": json.loads(raw.decode("utf-8")),
                }
            )
            if delay_s > 0:
                time.sleep(delay_s)
            body = (
                payload.encode("utf-8")
                if isinstance(payload, str)
                else json.dumps(payload).encode("utf-8")
            )
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

    return Handler


def test_proxy_client_implements_protocol() -> None:
    client: LlmClient = ProxyLlmClient("http://127.0.0.1:4000", api_key="sk-secret-test")
    assert isinstance(client, ProxyLlmClient)


def test_proxy_client_sends_chat_without_schema_or_num_retries() -> None:
    handler = _make_handler(
        200,
        {
            "choices": [
                {"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        },
        headers={"X-LiteLLM-Response-Cost": "0.00042"},
    )
    with _local_server(handler) as (base_url, recorded):
        client = ProxyLlmClient(base_url, api_key="sk-test-key", timeout_s=2.0)
        req = LlmRequest(
            model="canary-chat",
            messages=[{"role": "user", "content": "Hola"}],
            max_tokens=32,
            temperature=0.2,
        )
        outcome = client.complete(req)

    assert outcome == Response(
        content="ok",
        finish_reason="stop",
        usage={"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        reported_cost_usd=0.00042,
    )
    assert len(recorded) == 1
    sent = recorded[0]
    assert sent["path"] == "/v1/chat/completions"
    assert sent["headers"]["authorization"] == "Bearer sk-test-key"
    assert "x-litellm-num-retries" not in sent["headers"]
    assert "num_retries" not in sent["body"]
    assert "response_format" not in sent["body"]
    assert sent["body"] == {
        "model": "canary-chat",
        "messages": [{"role": "user", "content": "Hola"}],
        "max_tokens": 32,
        "temperature": 0.2,
    }


def test_proxy_client_sends_response_format_when_output_schema_present() -> None:
    handler = _make_handler(
        200,
        {"choices": [{"message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}]},
    )
    schema = {
        "type": "object",
        "properties": {"answer": {"type": "string"}},
        "required": ["answer"],
    }
    with _local_server(handler) as (base_url, recorded):
        client = ProxyLlmClient(base_url, api_key="sk-test-key", timeout_s=2.0)
        req = LlmRequest(
            model="canary-chat",
            messages=[{"role": "user", "content": "JSON"}],
            max_tokens=64,
            output_schema=schema,
            schema_name="finrag_answer",
        )
        outcome = client.complete(req)

    assert isinstance(outcome, Response)
    body = recorded[0]["body"]
    assert "num_retries" not in body
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "finrag_answer",
            "strict": True,
            "schema": schema,
        },
    }


def test_proxy_client_classifies_http_error_from_server() -> None:
    handler = _make_handler(
        400,
        {"error": {"message": "('pii_blocked', ('ES_IBAN',))", "code": "400"}},
    )
    with _local_server(handler) as (base_url, _):
        client = ProxyLlmClient(base_url, api_key="sk-test-key", timeout_s=2.0)
        req = LlmRequest(
            model="canary-chat",
            messages=[{"role": "user", "content": "IBAN"}],
            max_tokens=16,
        )
        assert client.complete(req) == GuardrailRejection("pii_blocked")


def test_proxy_client_timeout_returns_network_error() -> None:
    handler = _make_handler(
        200,
        {"choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}]},
        delay_s=0.35,
    )
    with _local_server(handler) as (base_url, _):
        client = ProxyLlmClient(base_url, api_key="sk-test-key", timeout_s=0.05)
        req = LlmRequest(
            model="canary-chat",
            messages=[{"role": "user", "content": "Hola"}],
            max_tokens=16,
        )
        assert client.complete(req) == InfraError("network")


def test_proxy_client_closed_port_returns_network_error() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]

    client = ProxyLlmClient(
        f"http://127.0.0.1:{closed_port}", api_key="sk-secret-xyz", timeout_s=0.5
    )
    req = LlmRequest(
        model="canary-chat",
        messages=[{"role": "user", "content": "Hola"}],
        max_tokens=16,
    )
    assert client.complete(req) == InfraError("network")


def test_proxy_client_never_leaks_api_key_in_repr() -> None:
    api_key = "sk-test-never-leak-999"
    client = ProxyLlmClient("http://127.0.0.1:4000", api_key=api_key, timeout_s=1.0)
    assert api_key not in repr(client)
    assert api_key not in str(client)
