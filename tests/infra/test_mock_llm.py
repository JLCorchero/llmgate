"""Tests en proceso del servidor mock OpenAI-compatible (ADR-001, CA6.2).

Fase 1 · T6 · ETAPA 1 · ROJO: el stub devuelve 501 y hace fallar por aserción.
"""

import importlib.util
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SERVER_PATH = ROOT / "docker" / "mock-llm" / "server.py"


def _load_server_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mock_llm_server", SERVER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def mock_server() -> Iterator[tuple[str, ModuleType]]:
    """Arranca el servidor mock en 127.0.0.1 con puerto efímero y lo detiene al cerrar."""
    module = _load_server_module()
    server = module.build_server(0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", module
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _request(
    base_url: str,
    path: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else None


def test_mock_llm_health_returns_200(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    status, _ = _request(base_url, "/health")
    assert status == 200


def test_mock_llm_chat_completions_contract(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    status, body = _request(
        base_url,
        "/v1/chat/completions",
        method="POST",
        payload={"model": "mock-chat", "messages": [{"role": "user", "content": "hola"}]},
    )

    assert status == 200
    assert isinstance(body["id"], str)
    assert body["object"] == "chat.completion"
    assert isinstance(body["created"], int)
    assert body["model"] == "mock-chat"
    choice = body["choices"][0]
    assert choice["message"]["role"] == "assistant"
    assert isinstance(choice["message"]["content"], str)
    assert choice["finish_reason"] == "stop"
    usage = body["usage"]
    assert isinstance(usage["prompt_tokens"], int)
    assert isinstance(usage["completion_tokens"], int)
    assert isinstance(usage["total_tokens"], int)


@pytest.mark.parametrize(
    ("raw_input", "expected_count"),
    [
        ("texto único", 1),
        (["primero", "segundo"], 2),
    ],
    ids=["single_str", "list_str"],
)
def test_mock_llm_embeddings_returns_vector_per_input(
    mock_server: tuple[str, ModuleType],
    raw_input: str | list[str],
    expected_count: int,
) -> None:
    base_url, _ = mock_server
    status, body = _request(
        base_url,
        "/v1/embeddings",
        method="POST",
        payload={"model": "mock-embed", "input": raw_input},
    )

    assert status == 200
    assert body["object"] == "list"
    assert body["model"] == "mock-embed"
    assert len(body["data"]) == expected_count
    for idx, item in enumerate(body["data"]):
        assert item["object"] == "embedding"
        assert item["index"] == idx
        assert isinstance(item["embedding"], list)
        assert all(isinstance(val, float) for val in item["embedding"])
    assert isinstance(body["usage"]["total_tokens"], int)


def test_mock_llm_records_requests_and_resets(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    reset_status, _ = _request(base_url, "/_reset", method="POST")
    assert reset_status == 200

    first_payload = {"model": "mock-chat", "messages": [{"role": "user", "content": "uno"}]}
    second_payload = {"model": "mock-embed", "input": "dos"}
    _request(base_url, "/v1/chat/completions", method="POST", payload=first_payload)
    _request(base_url, "/v1/embeddings", method="POST", payload=second_payload)

    list_status, recorded = _request(base_url, "/_requests")
    assert list_status == 200
    assert recorded == [first_payload, second_payload]

    _request(base_url, "/_reset", method="POST")
    after_status, after_reset = _request(base_url, "/_requests")
    assert after_status == 200
    assert after_reset == []


def test_mock_llm_unknown_route_returns_404(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    status, _ = _request(base_url, "/unknown-endpoint")
    assert status == 404
