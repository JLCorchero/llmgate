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


def _request_stream(base_url: str, payload: dict[str, Any]) -> tuple[int, str, str]:
    """POST al chat con stream y devuelve (estado, Content-Type, cuerpo crudo)."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        f"{base_url}/v1/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310
        return resp.status, resp.headers.get("Content-Type", ""), resp.read().decode("utf-8")


def _sse_data_events(base_url: str, payload: dict[str, Any]) -> list[str]:
    """Valida el framing SSE (`data: <json>\\n\\n`) y devuelve los payloads en orden."""
    status, ctype, raw = _request_stream(base_url, payload)
    assert status == 200
    assert ctype.startswith("text/event-stream")
    assert raw.endswith("\n\n")
    blocks = raw[: -len("\n\n")].split("\n\n")
    for block in blocks:
        assert block.startswith("data: ")
        assert "\n" not in block
    return [block[len("data: ") :] for block in blocks]


def _chunks(events: list[str]) -> list[dict[str, Any]]:
    """Devuelve los chunks JSON previos a [DONE]."""
    assert events[-1] == "[DONE]"
    return [json.loads(event) for event in events[:-1]]


_STREAM_MESSAGES = [{"role": "user", "content": "hola"}]


def test_mock_llm_stream_emits_ordered_openai_chunks(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    events = _sse_data_events(
        base_url, {"model": "mock-chat", "stream": True, "messages": _STREAM_MESSAGES}
    )
    chunks = _chunks(events)

    assert all(chunk["object"] == "chat.completion.chunk" for chunk in chunks)
    assert chunks[0]["choices"][0]["delta"].get("role") == "assistant"
    assert "finish_reason" not in chunks[0]["choices"][0] or (
        chunks[0]["choices"][0]["finish_reason"] is None
    )
    content_chunks = [c for c in chunks[1:-1] if c["choices"][0]["delta"].get("content")]
    assert 1 <= len(content_chunks) <= 2
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
    assert all(c["choices"][0]["finish_reason"] is None for c in chunks[:-1])
    assert all(c.get("usage") is None for c in chunks)


@pytest.mark.parametrize(
    ("stream_options", "expect_usage"),
    [
        (None, False),
        ({"include_usage": False}, False),
        ({"include_usage": True}, True),
    ],
    ids=["sin_stream_options", "include_usage_false", "include_usage_true"],
)
def test_mock_llm_stream_usage_chunk_only_with_include_usage(
    mock_server: tuple[str, ModuleType],
    stream_options: dict[str, Any] | None,
    expect_usage: bool,
) -> None:
    base_url, _ = mock_server
    payload: dict[str, Any] = {"model": "mock-chat", "stream": True, "messages": _STREAM_MESSAGES}
    if stream_options is not None:
        payload["stream_options"] = stream_options
    chunks = _chunks(_sse_data_events(base_url, payload))

    usage_chunks = [c for c in chunks if c.get("usage") is not None]
    if not expect_usage:
        assert usage_chunks == []
        assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
        return

    assert len(usage_chunks) == 1
    usage_chunk = chunks[-1]
    assert usage_chunk is usage_chunks[0]
    assert usage_chunk["choices"] == []
    assert isinstance(usage_chunk["usage"]["prompt_tokens"], int)
    assert isinstance(usage_chunk["usage"]["completion_tokens"], int)
    assert isinstance(usage_chunk["usage"]["total_tokens"], int)
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"


def test_mock_llm_stream_records_request_in_requests(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    _request(base_url, "/_reset", method="POST")
    payload = {"model": "mock-chat", "stream": True, "messages": _STREAM_MESSAGES}
    _sse_data_events(base_url, payload)

    list_status, recorded = _request(base_url, "/_requests")
    assert list_status == 200
    assert recorded == [payload]


def test_mock_llm_without_stream_keeps_json_response(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    data = json.dumps({"model": "mock-chat", "messages": _STREAM_MESSAGES}).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        f"{base_url}/v1/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310
        assert resp.headers.get("Content-Type", "").startswith("application/json")
        body = json.loads(resp.read().decode("utf-8"))
    assert body["object"] == "chat.completion"


# --- Modo de fallo por modelo (Fase 3 · T0-CA5) ---


def _chat(base_url: str, model: str, **extra: Any) -> tuple[int, Any]:
    payload = {"model": model, "messages": [{"role": "user", "content": "hola"}], **extra}
    return _request(base_url, "/v1/chat/completions", method="POST", payload=payload)


@pytest.mark.parametrize("extra", [{}, {"stream": True}], ids=["json", "stream"])
def test_mock_llm_failure_mode_only_affects_its_model(
    mock_server: tuple[str, ModuleType], extra: dict[str, Any]
) -> None:
    base_url, _ = mock_server
    _request(base_url, "/_reset", method="POST")

    mode_status, _ = _request(base_url, "/_mode", method="POST", payload={"mock-primary": "503"})
    assert mode_status == 200

    status, body = _chat(base_url, "mock-primary", **extra)
    assert status == 503
    assert body == {"error": {"message": "mock_unavailable", "type": "server_error"}}
    assert _chat(base_url, "mock-secondary")[0] == 200

    _, recorded = _request(base_url, "/_requests")
    assert [item["model"] for item in recorded] == ["mock-primary", "mock-secondary"]
    _request(base_url, "/_reset", method="POST")


def test_mock_llm_reset_clears_failure_mode(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    _request(base_url, "/_mode", method="POST", payload={"mock-primary": "503"})
    assert _chat(base_url, "mock-primary")[0] == 503

    _request(base_url, "/_reset", method="POST")

    assert _chat(base_url, "mock-primary")[0] == 200


def test_mock_llm_rejects_unknown_failure_mode(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    _request(base_url, "/_reset", method="POST")

    status, body = _request(base_url, "/_mode", method="POST", payload={"mock-primary": "otro"})

    assert status == 400
    assert body == {"error": "invalid_mode"}
    assert _chat(base_url, "mock-primary")[0] == 200
