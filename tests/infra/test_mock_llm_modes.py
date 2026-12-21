"""Tests de modos adicionales de `mock-llm` (`503pii` y `cut`) (Fase 3 · T3a.2 · ROJO)."""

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
    spec = importlib.util.spec_from_file_location("mock_llm_server_modes", SERVER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def mock_server() -> Iterator[tuple[str, ModuleType]]:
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


def _post_json(base_url: str, path: str, payload: dict[str, Any]) -> tuple[int, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        f"{base_url}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else None


def test_mock_llm_mode_503pii_returns_503_with_dni(mock_server: tuple[str, ModuleType]) -> None:
    base_url, _ = mock_server
    status, _ = _post_json(base_url, "/_mode", {"mock-primary": "503pii"})
    assert status == 200

    err_status, body = _post_json(
        base_url,
        "/v1/chat/completions",
        {"model": "mock-primary", "messages": [{"role": "user", "content": "hola"}]},
    )
    assert err_status == 503
    assert "12345678Z" in body["error"]["message"]


def test_mock_llm_mode_cut_closes_stream_after_second_event(
    mock_server: tuple[str, ModuleType],
) -> None:
    base_url, _ = mock_server
    status, _ = _post_json(base_url, "/_mode", {"mock-primary": "cut"})
    assert status == 200

    data = json.dumps(
        {
            "model": "mock-primary",
            "stream": True,
            "messages": [{"role": "user", "content": "hola"}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        f"{base_url}/v1/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310
        raw = resp.read().decode("utf-8")

    lines = [line for line in raw.splitlines() if line.startswith("data: ")]
    assert len(lines) == 2
    assert "data: [DONE]" not in lines


def test_mock_llm_mode_503_once_fails_first_call_then_recovers(
    mock_server: tuple[str, ModuleType],
) -> None:
    base_url, _ = mock_server
    status, _ = _post_json(base_url, "/_mode", {"mock-chat": "503_once"})
    assert status == 200

    first_status, _ = _post_json(
        base_url,
        "/v1/chat/completions",
        {"model": "mock-chat", "messages": [{"role": "user", "content": "hola"}]},
    )
    assert first_status == 503

    second_status, body = _post_json(
        base_url,
        "/v1/chat/completions",
        {"model": "mock-chat", "messages": [{"role": "user", "content": "hola"}]},
    )
    assert second_status == 200
    assert body["choices"][0]["message"]["content"] == "mock-ok"


@pytest.mark.parametrize("bad_mode", ["500", "timeout", "", "503PII", "CUT"])
def test_mock_llm_mode_rejects_unknown_modes(
    mock_server: tuple[str, ModuleType], bad_mode: str
) -> None:
    base_url, _ = mock_server
    status, _ = _post_json(base_url, "/_mode", {"mock-primary": bad_mode})
    assert status == 400
