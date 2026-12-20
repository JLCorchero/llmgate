"""Tests de modos de fallback y doble puerto en `mock-llm` (Fase 3 · T5 · Entrega 1 ROJO)."""

import importlib.util
import json
import socket
import threading
import time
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
    spec = importlib.util.spec_from_file_location("mock_llm_server_fallback", SERVER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def dual_server() -> Iterator[tuple[str, str, Any]]:
    """Arranca los dos puertos en 127.0.0.1 con puertos libres y los cierra al terminar."""
    module = _load_server_module()
    dual = module.build_dual_servers(0, 0, host="127.0.0.1")
    dual.start()
    main_url = f"http://127.0.0.1:{dual.main_port}"
    primary_url = f"http://127.0.0.1:{dual.primary_port}"
    try:
        yield main_url, primary_url, dual
    finally:
        _try_reset(main_url)
        dual.close()


def _try_reset(base_url: str) -> None:
    try:
        _request(base_url, "/_reset", method="POST", timeout=1.0)
    except OSError:
        return


def _request(
    base_url: str,
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 2.0,
) -> tuple[int, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = raw
        return exc.code, parsed


def _wait_until_recorded(
    base_url: str,
    model: str,
    *,
    timeout: float = 2.0,
) -> list[dict[str, Any]]:
    """Sondea `/_requests` sin pausas fijas largas hasta ver una petición de `model`."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, recorded = _request(base_url, "/_requests", timeout=1.0)
        if (
            status == 200
            and isinstance(recorded, list)
            and any(item.get("model") == model for item in recorded)
        ):
            return recorded
        time.sleep(0.02)
    return []


def _parse_json_or_fail(raw: str, label: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        pytest.fail(f"{label} no es JSON válido: {raw!r} ({exc})")


def _assert_connection_refused(host: str, port: int) -> None:
    try:
        sock = socket.create_connection((host, port), timeout=1.0)
    except ConnectionRefusedError:
        return
    except OSError as exc:
        pytest.fail(f"Se esperaba ConnectionRefusedError en {host}:{port}, se obtuvo {exc!r}")
    else:
        sock.close()
        pytest.fail(f"El puerto {host}:{port} sigue aceptando conexiones")


def test_mock_llm_dual_servers_share_requests_and_modes(
    dual_server: tuple[str, str, Any],
) -> None:
    main_url, primary_url, dual = dual_server
    assert dual.main_port != dual.primary_port

    assert _request(main_url, "/_reset", method="POST")[0] == 200
    assert _request(primary_url, "/health")[0] == 200
    assert _request(main_url, "/health")[0] == 200

    status, _ = _request(
        primary_url,
        "/v1/chat/completions",
        method="POST",
        payload={"model": "mock-primary", "messages": [{"role": "user", "content": "uno"}]},
    )
    assert status == 200

    list_status, recorded = _request(main_url, "/_requests")
    assert list_status == 200
    assert [item["model"] for item in recorded] == ["mock-primary"]

    mode_status, _ = _request(main_url, "/_mode", method="POST", payload={"mock-primary": "503"})
    assert mode_status == 200
    err_status, _ = _request(
        primary_url,
        "/v1/chat/completions",
        method="POST",
        payload={"model": "mock-primary", "messages": [{"role": "user", "content": "dos"}]},
    )
    assert err_status == 503


def test_mock_llm_mode_json_returns_valid_json_content(
    dual_server: tuple[str, str, Any],
) -> None:
    main_url, _, _ = dual_server
    status, _ = _request(main_url, "/_mode", method="POST", payload={"mock-secondary": "json"})
    assert status == 200

    chat_status, body = _request(
        main_url,
        "/v1/chat/completions",
        method="POST",
        payload={"model": "mock-secondary", "messages": [{"role": "user", "content": "esquema"}]},
    )
    assert chat_status == 200
    assert body["model"] == "mock-secondary"
    choice = body["choices"][0]
    assert choice["finish_reason"] == "stop"
    content = choice["message"]["content"]
    assert isinstance(content, str)
    parsed = _parse_json_or_fail(content, "choices[0].message.content")
    assert isinstance(parsed, dict)
    assert parsed


def test_mock_llm_mode_tool_returns_first_tool_call(
    dual_server: tuple[str, str, Any],
) -> None:
    main_url, _, _ = dual_server
    status, _ = _request(main_url, "/_mode", method="POST", payload={"mock-secondary": "tool"})
    assert status == 200

    tools = [
        {
            "type": "function",
            "function": {"name": "get_status", "parameters": {"type": "object"}},
        },
        {
            "type": "function",
            "function": {"name": "second_tool", "parameters": {"type": "object"}},
        },
    ]
    chat_status, body = _request(
        main_url,
        "/v1/chat/completions",
        method="POST",
        payload={
            "model": "mock-secondary",
            "messages": [{"role": "user", "content": "llama herramienta"}],
            "tools": tools,
            "tool_choice": {"type": "function", "function": {"name": "get_status"}},
        },
    )
    assert chat_status == 200
    choice = body["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    tool_calls = choice["message"].get("tool_calls")
    assert isinstance(tool_calls, list) and len(tool_calls) == 1
    call = tool_calls[0]
    assert call["type"] == "function"
    assert call["function"]["name"] == "get_status"
    args = _parse_json_or_fail(call["function"]["arguments"], "tool_calls[0].function.arguments")
    assert isinstance(args, dict)


@pytest.mark.parametrize("mode", ["json", "tool"])
def test_mock_llm_new_modes_are_isolated_per_model(
    dual_server: tuple[str, str, Any],
    mode: str,
) -> None:
    main_url, _, _ = dual_server
    status, _ = _request(main_url, "/_mode", method="POST", payload={"mock-secondary": mode})
    assert status == 200

    other_status, other_body = _request(
        main_url,
        "/v1/chat/completions",
        method="POST",
        payload={"model": "mock-primary", "messages": [{"role": "user", "content": "normal"}]},
    )
    assert other_status == 200
    choice = other_body["choices"][0]
    assert choice["finish_reason"] == "stop"
    assert choice["message"]["content"] == "mock-ok"
    assert not choice["message"].get("tool_calls")


def test_mock_llm_mode_hang_records_serves_others_and_releases_on_reset(
    dual_server: tuple[str, str, Any],
) -> None:
    main_url, primary_url, _ = dual_server
    # Un /_reset anterior no debe dejar liberadas las esperas futuras.
    assert _request(main_url, "/_reset", method="POST")[0] == 200
    status, _ = _request(main_url, "/_mode", method="POST", payload={"mock-primary": "hang"})
    assert status == 200

    result: list[tuple[str, Any]] = []

    def _call_hang() -> None:
        try:
            resp = _request(
                primary_url,
                "/v1/chat/completions",
                method="POST",
                payload={
                    "model": "mock-primary",
                    "messages": [{"role": "user", "content": "espera"}],
                },
                timeout=5.0,
            )
            result.append(("ok", resp))
        except Exception as exc:  # pragma: no cover - solo captura fallos inesperados
            result.append(("err", exc))

    started = time.monotonic()
    thread = threading.Thread(target=_call_hang, daemon=True)
    thread.start()

    try:
        recorded = _wait_until_recorded(main_url, "mock-primary", timeout=2.0)
        assert [item["model"] for item in recorded] == ["mock-primary"]
        assert thread.is_alive(), "La petición en modo hang terminó demasiado pronto"

        # Otra petición a otro modelo se atiende sin quedar bloqueada por el hang.
        other_status, other_body = _request(
            main_url,
            "/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-secondary",
                "messages": [{"role": "user", "content": "libre"}],
            },
            timeout=2.0,
        )
        assert other_status == 200
        assert other_body["choices"][0]["message"]["content"] == "mock-ok"
        assert thread.is_alive(), "La petición hang no debe depender de otra petición"

        reset_status, _ = _request(main_url, "/_reset", method="POST", timeout=2.0)
        assert reset_status == 200
    finally:
        _try_reset(main_url)
        thread.join(timeout=2.0)

    elapsed = time.monotonic() - started
    assert not thread.is_alive(), "/_reset debe liberar la espera hang sin esperar 10 s"
    assert elapsed < 3.0, f"La liberación de hang tardó demasiado: {elapsed:.2f}s"
    assert result and result[0][0] == "ok"

    # Tras /_reset, el modo hang queda limpio.
    after_status, after_body = _request(
        primary_url,
        "/v1/chat/completions",
        method="POST",
        payload={"model": "mock-primary", "messages": [{"role": "user", "content": "sano"}]},
        timeout=2.0,
    )
    assert after_status == 200
    assert after_body["choices"][0]["message"]["content"] == "mock-ok"


def test_mock_llm_listener_closes_and_reopens_same_primary_port(
    dual_server: tuple[str, str, Any],
) -> None:
    main_url, primary_url, dual = dual_server
    assert _request(primary_url, "/health")[0] == 200

    # Cerrar dos veces es idempotente y rechaza la conexión en el puerto primario.
    assert _request(main_url, "/_listener", method="POST", payload={"primary": "closed"})[0] == 200
    assert _request(main_url, "/_listener", method="POST", payload={"primary": "closed"})[0] == 200
    _assert_connection_refused("127.0.0.1", dual.primary_port)

    # El puerto general sigue respondiendo mientras el primario está cerrado.
    assert _request(main_url, "/health")[0] == 200

    # Reabrir dos veces es idempotente y recupera el mismo puerto.
    assert _request(main_url, "/_listener", method="POST", payload={"primary": "open"})[0] == 200
    assert _request(main_url, "/_listener", method="POST", payload={"primary": "open"})[0] == 200
    assert _request(primary_url, "/health")[0] == 200


def test_mock_llm_reset_reopens_closed_primary_port(
    dual_server: tuple[str, str, Any],
) -> None:
    main_url, primary_url, dual = dual_server
    assert _request(main_url, "/_listener", method="POST", payload={"primary": "closed"})[0] == 200
    _assert_connection_refused("127.0.0.1", dual.primary_port)

    assert _request(main_url, "/_reset", method="POST")[0] == 200
    assert _request(primary_url, "/health")[0] == 200


@pytest.mark.parametrize(
    "payload",
    [
        {"primary": "stop"},
        {"primary": ""},
        {"primary": "CLOSED"},
        {"primary": "OPEN"},
        {"primary": True},
        {"primary": 1},
        {},
        {"other": "closed"},
    ],
)
def test_mock_llm_listener_rejects_invalid_values(
    dual_server: tuple[str, str, Any],
    payload: dict[str, Any],
) -> None:
    main_url, primary_url, _ = dual_server
    status, _ = _request(main_url, "/_listener", method="POST", payload=payload)
    assert status == 400
    assert _request(primary_url, "/health")[0] == 200
