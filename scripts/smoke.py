"""Comprobaciones de extremo a extremo del smoke test (solo biblioteca estándar)."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from llmgate.gate.adapters.litellm_client import ProxyLlmClient
from llmgate.gate.domain.outcome import GuardrailRejection, LlmRequest, Response

ROOT = Path(__file__).resolve().parents[1]

RAW_DNI = "12345678Z"
MASKED_DNI = "<ES_DNI>"
RAW_IBAN = "ES9121000418450200051332"


def _http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, Any, str]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = raw
        return exc.code, parsed, raw


def _http_stream(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> tuple[int, str]:
    """POST con stream: devuelve (estado, cuerpo SSE crudo) sin parsear el cuerpo como JSON."""
    req_headers = dict(headers or {})
    req_headers.setdefault("Content-Type", "application/json")
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def _sse_data_events(raw: str, label: str) -> list[dict[str, Any] | str]:
    """Valida el framing `data: <json>\\n\\n` y devuelve cada payload (o "[DONE]")."""
    if not raw.endswith("\n\n"):
        raise AssertionError(f"{label}: cuerpo SSE sin terminar en línea vacía: {raw!r}")
    events: list[dict[str, Any] | str] = []
    for block in raw[: -len("\n\n")].split("\n\n"):
        if not block.startswith("data: ") or "\n" in block:
            raise AssertionError(f"{label}: evento SSE mal formado: {block!r}")
        content = block[len("data: ") :]
        if content == "[DONE]":
            events.append(content)
            continue
        try:
            events.append(json.loads(content))
        except json.JSONDecodeError as exc:
            raise AssertionError(f"{label}: evento SSE con JSON inválido: {content!r}") from exc
    return events


def _reset_mock(mock_url: str) -> None:
    status, _, _ = _http_json(f"{mock_url}/_reset", method="POST")
    if status != 200:
        raise AssertionError(f"POST /_reset devolvió {status}")


def _get_mock_requests(mock_url: str) -> list[dict[str, Any]]:
    status, body, _ = _http_json(f"{mock_url}/_requests")
    if status != 200 or not isinstance(body, list):
        raise AssertionError(f"GET /_requests devolvió {status}: {body}")
    return body


def _generate_virtual_key(
    litellm_url: str,
    master_key: str,
    *,
    key_alias: str,
    models: list[str],
    max_budget: float | None = None,
) -> str:
    payload: dict[str, Any] = {"key_alias": key_alias, "models": models}
    if max_budget is not None:
        payload["max_budget"] = max_budget
    status, body, raw = _http_json(
        f"{litellm_url}/key/generate",
        method="POST",
        payload=payload,
        headers={"Authorization": f"Bearer {master_key}"},
    )
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("key"), str):
        raise AssertionError(f"/key/generate ({key_alias}) devolvió {status}: {raw}")
    return str(body["key"])


def _delete_virtual_key(litellm_url: str, master_key: str, key: str) -> None:
    _http_json(
        f"{litellm_url}/key/delete",
        method="POST",
        payload={"keys": [key]},
        headers={"Authorization": f"Bearer {master_key}"},
    )


def _run_finops_cases(
    litellm_url: str,
    litellm_block_url: str,
    mock_url: str,
    master_key: str,
) -> None:
    """Lanza los 9 casos FinOps con claves `finrag--smoke` y `campaignpilot--smoke`."""
    finrag_key = _generate_virtual_key(
        litellm_url,
        master_key,
        key_alias="finrag--smoke",
        models=["mock-chat", "mock-embed", "mock-primary", "mock-secondary"],
    )
    campaign_key = _generate_virtual_key(
        litellm_url,
        master_key,
        key_alias="campaignpilot--smoke",
        models=["mock-chat"],
        max_budget=0.0000001,
    )
    finrag_headers = {"Authorization": f"Bearer {finrag_key}"}
    campaign_headers = {"Authorization": f"Bearer {campaign_key}"}

    try:
        # 1. Éxito (chat)
        _reset_mock(mock_url)
        status, _, raw = _http_json(
            f"{litellm_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-chat",
                "messages": [{"role": "user", "content": "Consulta finops ok"}],
            },
            headers=finrag_headers,
        )
        if status != 200:
            raise AssertionError(f"FinOps 1 (éxito): esperado 200, recibido {status}: {raw}")

        # 2. Embeddings
        _reset_mock(mock_url)
        status, _, raw = _http_json(
            f"{litellm_url}/v1/embeddings",
            method="POST",
            payload={"model": "mock-embed", "input": "Embedding finops"},
            headers=finrag_headers,
        )
        if status != 200:
            raise AssertionError(f"FinOps 2 (embeddings): esperado 200, recibido {status}: {raw}")

        # 3. Stream completo
        _reset_mock(mock_url)
        status, raw = _http_stream(
            f"{litellm_url}/v1/chat/completions",
            payload={
                "model": "mock-chat",
                "stream": True,
                "messages": [{"role": "user", "content": "Stream completo"}],
            },
            headers=finrag_headers,
        )
        if status != 200:
            raise AssertionError(f"FinOps 3 (stream): esperado 200, recibido {status}: {raw}")
        events = _sse_data_events(raw, "FinOps 3")
        if not events or events[-1] != "[DONE]":
            raise AssertionError("FinOps 3 (stream): falta [DONE]")

        # 4. Stream cortado por el proveedor
        _reset_mock(mock_url)
        mode_status, _, mode_raw = _http_json(
            f"{mock_url}/_mode", method="POST", payload={"mock-primary": "cut"}
        )
        if mode_status != 200:
            raise AssertionError(f"FinOps 4: /_mode cut devolvió {mode_status}: {mode_raw}")
        status, raw = _http_stream(
            f"{litellm_url}/v1/chat/completions",
            payload={
                "model": "mock-primary",
                "stream": True,
                "messages": [{"role": "user", "content": "Stream cortado"}],
            },
            headers=finrag_headers,
        )
        if status != 200:
            raise AssertionError(
                f"FinOps 4 (stream cortado): esperado 200, recibido {status}: {raw}"
            )

        # 5. Fallback (primario 503 con PII en el error -> secundario 200)
        _reset_mock(mock_url)
        mode_status, _, mode_raw = _http_json(
            f"{mock_url}/_mode", method="POST", payload={"mock-primary": "503pii"}
        )
        if mode_status != 200:
            raise AssertionError(f"FinOps 5: /_mode 503 devolvió {mode_status}: {mode_raw}")
        status, body, raw = _http_json(
            f"{litellm_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-primary",
                "messages": [{"role": "user", "content": "Consulta fallback"}],
            },
            headers=finrag_headers,
        )
        if status != 200 or not isinstance(body, dict) or body.get("model") != "mock-secondary":
            raise AssertionError(
                f"FinOps 5 (fallback): esperado 200 mock-secondary, recibido {status}: {body}"
            )

        # 6. Error del proveedor con 503pii (ambos caen para producir 503 sin fallback exitoso)
        _reset_mock(mock_url)
        mode_status, _, mode_raw = _http_json(
            f"{mock_url}/_mode",
            method="POST",
            payload={"mock-primary": "503pii", "mock-secondary": "503pii"},
        )
        if mode_status != 200:
            raise AssertionError(f"FinOps 6: /_mode 503pii devolvió {mode_status}: {mode_raw}")
        status, _, _ = _http_json(
            f"{litellm_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-primary",
                "messages": [{"role": "user", "content": "Error proveedor"}],
            },
            headers=finrag_headers,
        )
        if status != 503:
            raise AssertionError(f"FinOps 6 (503pii): esperado 503, recibido {status}")

        # 7. Presupuesto agotado (422)
        _reset_mock(mock_url)
        status, _, raw = _http_json(
            f"{litellm_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-chat",
                "max_tokens": 400,
                "messages": [{"role": "user", "content": "Presupuesto agotado"}],
            },
            headers=campaign_headers,
        )
        if status != 422:
            raise AssertionError(f"FinOps 7 (presupuesto): esperado 422, recibido {status}: {raw}")

        # 8. PII bloqueada en litellm-block
        _reset_mock(mock_url)
        status, _, raw = _http_json(
            f"{litellm_block_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-chat",
                "messages": [{"role": "user", "content": f"IBAN {RAW_IBAN}"}],
            },
            headers=finrag_headers,
        )
        if status != 400 or "pii_blocked" not in raw:
            raise AssertionError(
                f"FinOps 8 (pii_blocked): esperado 400 pii_blocked, recibido {status}: {raw}"
            )

        # 9. PII enmascarada en mensaje, metadatos y user
        _reset_mock(mock_url)
        status, _, raw = _http_json(
            f"{litellm_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-chat",
                "user": f"usuario {RAW_DNI}",
                "messages": [{"role": "user", "content": f"Mi DNI es {RAW_DNI}"}],
                "metadata": {"nota": f"ref {RAW_DNI}"},
            },
            headers=finrag_headers,
        )
        if status != 200:
            raise AssertionError(f"FinOps 9 (pii_mask): esperado 200, recibido {status}: {raw}")
        recorded = _get_mock_requests(mock_url)
        if len(recorded) != 1:
            raise AssertionError(f"FinOps 9: mock-llm recibió {len(recorded)} peticiones")
        sent_text = json.dumps(recorded[0], ensure_ascii=False)
        if RAW_DNI in sent_text:
            raise AssertionError("FinOps 9: DNI sin enmascarar enviado a mock-llm")

        _reset_mock(mock_url)
    finally:
        _delete_virtual_key(litellm_url, master_key, finrag_key)
        _delete_virtual_key(litellm_url, master_key, campaign_key)


def _trigger_shutdown_request(litellm_url: str, master_key: str) -> None:
    """Envía una única petición con `finrag--smoke` justo antes de parar `litellm`."""
    shutdown_key = _generate_virtual_key(
        litellm_url,
        master_key,
        key_alias="finrag--smoke",
        models=["mock-chat"],
    )
    status, _, raw = _http_json(
        f"{litellm_url}/v1/chat/completions",
        method="POST",
        payload={
            "model": "mock-chat",
            "messages": [{"role": "user", "content": "Cierre ordenado"}],
        },
        headers={"Authorization": f"Bearer {shutdown_key}"},
    )
    if status != 200:
        raise AssertionError(f"Shutdown: esperado 200, recibido {status}: {raw}")


def _check_fallback(litellm_url: str, mock_url: str, auth_headers: dict[str, str]) -> None:
    """Paso 10b: con el primario en 503 responde el secundario; al recuperarse, el primario."""

    def served_models() -> tuple[str, list[str]]:
        status, body, raw = _http_json(
            f"{litellm_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-primary",
                "messages": [{"role": "user", "content": "Consulta de estado"}],
            },
            headers=auth_headers,
        )
        if status != 200 or not isinstance(body, dict):
            raise AssertionError(f"Paso 10b: esperado 200, recibido {status}: {raw}")
        called = [str(item.get("model")) for item in _get_mock_requests(mock_url)]
        return str(body.get("model")), called

    _reset_mock(mock_url)
    status, _, raw = _http_json(f"{mock_url}/_mode", method="POST", payload={"mock-primary": "503"})
    if status != 200:
        raise AssertionError(f"Paso 10b: POST /_mode devolvió {status}: {raw}")
    result = served_models()
    if result != ("mock-secondary", ["mock-primary", "mock-secondary"]):
        raise AssertionError(f"Paso 10b: fallback inesperado: {result}")

    _reset_mock(mock_url)
    result = served_models()
    if result != ("mock-primary", ["mock-primary"]):
        raise AssertionError(f"Paso 10b: el primario no vuelve a responder: {result}")


def run_smoke(
    litellm_url: str,
    litellm_block_url: str,
    mock_url: str,
    master_key: str,
) -> None:
    """Ejecuta las comprobaciones HTTP del smoke contra LiteLLM y mock-llm."""
    auth_headers = {"Authorization": f"Bearer {master_key}"}

    # 1. Chat sin parámetro `guardrails` con DNI -> 200 y enmascarado en mock-llm.
    _reset_mock(mock_url)
    status, body, raw = _http_json(
        f"{litellm_url}/v1/chat/completions",
        method="POST",
        payload={
            "model": "mock-chat",
            "messages": [{"role": "user", "content": f"Mi DNI es {RAW_DNI}"}],
        },
        headers=auth_headers,
    )
    if status != 200:
        raise AssertionError(f"Paso 1: esperado 200, recibido {status}: {raw}")
    recorded = _get_mock_requests(mock_url)
    if len(recorded) != 1:
        raise AssertionError(f"Paso 1: mock-llm recibió {len(recorded)} peticiones (esperado 1)")
    sent_text = json.dumps(recorded[0], ensure_ascii=False)
    if MASKED_DNI not in sent_text or RAW_DNI in sent_text:
        raise AssertionError(f"Paso 1: PII sin enmascarar en mock-llm: {sent_text}")

    # 2. response_format + tools + tool_choice intactos y contrato OpenAI en respuesta.
    _reset_mock(mock_url)
    response_format = {
        "type": "json_schema",
        "json_schema": {"name": "out", "schema": {"type": "object"}},
    }
    tools = [
        {
            "type": "function",
            "function": {"name": "get_status", "parameters": {"type": "object"}},
        }
    ]
    tool_choice = {"type": "function", "function": {"name": "get_status"}}
    status, body, raw = _http_json(
        f"{litellm_url}/v1/chat/completions",
        method="POST",
        payload={
            "model": "mock-chat",
            "messages": [{"role": "user", "content": "Consulta estado"}],
            "response_format": response_format,
            "tools": tools,
            "tool_choice": tool_choice,
        },
        headers=auth_headers,
    )
    if status != 200:
        raise AssertionError(f"Paso 2: esperado 200, recibido {status}: {raw}")
    recorded = _get_mock_requests(mock_url)
    if len(recorded) != 1:
        raise AssertionError(f"Paso 2: mock-llm recibió {len(recorded)} peticiones")
    for key, expected in (
        ("response_format", response_format),
        ("tools", tools),
        ("tool_choice", tool_choice),
    ):
        if recorded[0].get(key) != expected:
            raise AssertionError(f"Paso 2: {key} alterado en mock-llm: {recorded[0].get(key)}")
    if not (
        isinstance(body, dict)
        and isinstance(body.get("id"), str)
        and body.get("object") == "chat.completion"
        and isinstance(body.get("choices"), list)
        and isinstance(body.get("usage"), dict)
    ):
        raise AssertionError(f"Paso 2: contrato OpenAI inválido en respuesta: {body}")

    # 3. Parte `file` + DNI en otra parte -> 4xx con pii_unsupported_call_type, sin DNI y 0 reqs.
    _reset_mock(mock_url)
    status, _, raw = _http_json(
        f"{litellm_url}/v1/chat/completions",
        method="POST",
        payload={
            "model": "mock-chat",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": f"Mi DNI es {RAW_DNI}"},
                        {"type": "file", "file": {"file_data": "data:application/pdf;base64,QUJD"}},
                    ],
                }
            ],
        },
        headers=auth_headers,
    )
    if not (400 <= status < 500):
        raise AssertionError(f"Paso 3: esperado 4xx, recibido {status}: {raw}")
    if "pii_unsupported_call_type" not in raw:
        raise AssertionError(f"Paso 3: falta pii_unsupported_call_type en cuerpo: {raw}")
    if RAW_DNI in raw:
        raise AssertionError(f"Paso 3: DNI filtrado en respuesta de error: {raw}")
    recorded = _get_mock_requests(mock_url)
    if len(recorded) != 0:
        raise AssertionError(f"Paso 3: mock-llm recibió {len(recorded)} peticiones (esperado 0)")

    # 4. Embeddings con DNI -> mock-llm recibe <ES_DNI>.
    _reset_mock(mock_url)
    status, _, raw = _http_json(
        f"{litellm_url}/v1/embeddings",
        method="POST",
        payload={"model": "mock-embed", "input": f"Titular {RAW_DNI}"},
        headers=auth_headers,
    )
    if status != 200:
        raise AssertionError(f"Paso 4: esperado 200, recibido {status}: {raw}")
    recorded = _get_mock_requests(mock_url)
    if len(recorded) != 1:
        raise AssertionError(f"Paso 4: mock-llm recibió {len(recorded)} peticiones")
    emb_text = json.dumps(recorded[0], ensure_ascii=False)
    if MASKED_DNI not in emb_text or RAW_DNI in emb_text:
        raise AssertionError(f"Paso 4: PII sin enmascarar en embeddings: {emb_text}")

    # 5. Chat con IBAN contra litellm-block -> 4xx con pii_blocked, sin IBAN y 0 reqs.
    _reset_mock(mock_url)
    status, _, raw = _http_json(
        f"{litellm_block_url}/v1/chat/completions",
        method="POST",
        payload={
            "model": "mock-chat",
            "messages": [{"role": "user", "content": f"IBAN {RAW_IBAN}"}],
        },
        headers=auth_headers,
    )
    if not (400 <= status < 500):
        raise AssertionError(f"Paso 5 (block): esperado 4xx, recibido {status}: {raw}")
    if "pii_blocked" not in raw:
        raise AssertionError(f"Paso 5 (block): falta pii_blocked en cuerpo: {raw}")
    if RAW_IBAN in raw:
        raise AssertionError(f"Paso 5 (block): IBAN filtrado en respuesta de error: {raw}")
    recorded = _get_mock_requests(mock_url)
    if len(recorded) != 0:
        raise AssertionError(
            f"Paso 5 (block): mock-llm recibió {len(recorded)} peticiones (esperado 0)"
        )

    # 5b. DNI partido en dos partes de un mensaje -> 4xx pii_blocked, sin trozos y 0 reqs.
    _reset_mock(mock_url)
    halves = (RAW_DNI[:5], RAW_DNI[5:])
    status, _, raw = _http_json(
        f"{litellm_url}/v1/chat/completions",
        method="POST",
        payload={
            "model": "mock-chat",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": f"Mi DNI es {halves[0]}"},
                        {"type": "text", "text": halves[1]},
                    ],
                }
            ],
        },
        headers=auth_headers,
    )
    if not (400 <= status < 500):
        raise AssertionError(f"Paso 5b: esperado 4xx, recibido {status}: {raw}")
    if "pii_blocked" not in raw:
        raise AssertionError(f"Paso 5b: falta pii_blocked en cuerpo: {raw}")
    if any(half in raw for half in halves):
        raise AssertionError(f"Paso 5b: trozo de DNI filtrado en respuesta de error: {raw}")
    recorded = _get_mock_requests(mock_url)
    if len(recorded) != 0:
        raise AssertionError(f"Paso 5b: mock-llm recibió {len(recorded)} peticiones (esperado 0)")

    # 6. stream: true sin stream_options y con DNI -> 200, SSE con [DONE] y contenido;
    #    mock-llm recibe <ES_DNI> y stream=true (regresión de _litellm_stream_usage_injected).
    _reset_mock(mock_url)
    status, raw = _http_stream(
        f"{litellm_url}/v1/chat/completions",
        payload={
            "model": "mock-chat",
            "stream": True,
            "messages": [{"role": "user", "content": f"Mi DNI es {RAW_DNI}"}],
        },
        headers=auth_headers,
    )
    if status != 200:
        raise AssertionError(f"Paso 6: esperado 200, recibido {status}: {raw}")
    events = _sse_data_events(raw, "Paso 6")
    if not events or events[-1] != "[DONE]":
        raise AssertionError(f"Paso 6: el cuerpo SSE no termina en [DONE]: {raw}")
    chunks = [event for event in events[:-1] if isinstance(event, dict)]
    streamed = "".join(
        str(choice.get("delta", {}).get("content") or "")
        for chunk in chunks
        for choice in chunk.get("choices", [])
    )
    if not streamed:
        raise AssertionError(f"Paso 6: el stream no lleva contenido: {raw}")
    recorded = _get_mock_requests(mock_url)
    if len(recorded) != 1:
        raise AssertionError(f"Paso 6: mock-llm recibió {len(recorded)} peticiones (esperado 1)")
    if recorded[0].get("stream") is not True:
        raise AssertionError(f"Paso 6: stream no llegó a mock-llm como true: {recorded[0]}")
    sent_text = json.dumps(recorded[0], ensure_ascii=False)
    if MASKED_DNI not in sent_text or RAW_DNI in sent_text:
        raise AssertionError(f"Paso 6: PII sin enmascarar en mock-llm (stream): {sent_text}")

    # 7. stream: true con stream_options.include_usage y sin PII -> 200 y [DONE].
    _reset_mock(mock_url)
    status, raw = _http_stream(
        f"{litellm_url}/v1/chat/completions",
        payload={
            "model": "mock-chat",
            "stream": True,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": "Consulta de estado"}],
        },
        headers=auth_headers,
    )
    if status != 200:
        raise AssertionError(f"Paso 7: esperado 200, recibido {status}: {raw}")
    events = _sse_data_events(raw, "Paso 7")
    if not events or events[-1] != "[DONE]":
        raise AssertionError(f"Paso 7: el cuerpo SSE no termina en [DONE]: {raw}")

    # 8. ProxyLlmClient contra el proxy real (mock-chat -> Response; litellm-block -> pii_blocked).
    _reset_mock(mock_url)
    client = ProxyLlmClient(litellm_url, api_key=master_key, timeout_s=20.0)
    ok_outcome = client.complete(
        LlmRequest(
            model="mock-chat",
            messages=[{"role": "user", "content": "Consulta de estado"}],
            max_tokens=32,
        )
    )
    if not isinstance(ok_outcome, Response):
        raise AssertionError(f"Paso 8: esperado Response, recibido {ok_outcome!r}")

    block_client = ProxyLlmClient(litellm_block_url, api_key=master_key, timeout_s=20.0)
    blocked_outcome = block_client.complete(
        LlmRequest(
            model="mock-chat",
            messages=[{"role": "user", "content": f"IBAN {RAW_IBAN}"}],
            max_tokens=32,
        )
    )
    if blocked_outcome != GuardrailRejection("pii_blocked"):
        raise AssertionError(
            "Paso 8 (block): esperado GuardrailRejection('pii_blocked'), "
            f"recibido {blocked_outcome!r}"
        )

    canary_key_script = str(ROOT / "scripts" / "canary_key.py")
    eval_gate_script = str(ROOT / "scripts" / "eval_gate.py")
    key_env = {**os.environ, "LITELLM_MASTER_KEY": master_key}

    with tempfile.TemporaryDirectory(prefix="llmgate-smoke-") as tmp_dir:
        tmp_path = Path(tmp_dir)

        # 9. Barrera 1 de presupuesto: reserva previa de LiteLLM -> 422 y 0 reqs en mock-llm.
        budget_key_file = tmp_path / "budget.key"
        gen_budget = subprocess.run(  # noqa: S603
            [
                sys.executable,
                canary_key_script,
                "generate",
                "--proxy-url",
                litellm_url,
                "--models",
                "mock-chat",
                "--max-budget",
                "0.0000001",
                "--out",
                str(budget_key_file),
            ],
            env=key_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if gen_budget.returncode != 0:
            raise AssertionError(
                f"Paso 9: canary_key generate falló ({gen_budget.returncode}): {gen_budget.stderr}"
            )
        try:
            budget_key = budget_key_file.read_text(encoding="utf-8").strip()
            _reset_mock(mock_url)
            status, _, raw = _http_json(
                f"{litellm_url}/v1/chat/completions",
                method="POST",
                payload={
                    "model": "mock-chat",
                    "max_tokens": 400,
                    "messages": [{"role": "user", "content": "Consulta de presupuesto"}],
                },
                headers={"Authorization": f"Bearer {budget_key}"},
            )
            if status != 422:
                raise AssertionError(f"Paso 9: esperado 422, recibido {status}: {raw}")
            recorded = _get_mock_requests(mock_url)
            if len(recorded) != 0:
                raise AssertionError(
                    f"Paso 9: mock-llm recibió {len(recorded)} peticiones (esperado 0)"
                )
        finally:
            subprocess.run(  # noqa: S603
                [
                    sys.executable,
                    canary_key_script,
                    "delete",
                    "--proxy-url",
                    litellm_url,
                    "--key-file",
                    str(budget_key_file),
                ],
                env=key_env,
                capture_output=True,
                text=True,
                check=False,
            )

        # 10. Gate de punta a punta a 0 € con canary-chat sobre mock-llm.
        canary_key_file = tmp_path / "canary.key"
        gen_canary = subprocess.run(  # noqa: S603
            [
                sys.executable,
                canary_key_script,
                "generate",
                "--proxy-url",
                litellm_url,
                "--models",
                "canary-chat",
                "--max-budget",
                "0.10",
                "--out",
                str(canary_key_file),
            ],
            env=key_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if gen_canary.returncode != 0:
            raise AssertionError(
                f"Paso 10: canary_key generate falló ({gen_canary.returncode}): {gen_canary.stderr}"
            )
        try:
            canary_key = canary_key_file.read_text(encoding="utf-8").strip()
            _reset_mock(mock_url)
            out_json = tmp_path / "eval_gate.json"
            out_md = tmp_path / "comment.md"
            out_html = tmp_path / "report.html"
            gate_env = {**os.environ, "LLMGATE_CANARY_KEY": canary_key}
            gate_proc = subprocess.run(  # noqa: S603
                [
                    sys.executable,
                    eval_gate_script,
                    "--proxy-url",
                    litellm_url,
                    "--base-ref",
                    "HEAD",
                    "--baseline",
                    str(tmp_path / "nonexistent_baseline.json"),
                    "--out",
                    str(out_json),
                    "--comment-md",
                    str(out_md),
                    "--html",
                    str(out_html),
                ],
                env=gate_env,
                capture_output=True,
                text=True,
                check=False,
            )
            if gate_proc.returncode not in (0, 1, 2):
                raise AssertionError(
                    f"Paso 10: eval_gate.py devolvió {gate_proc.returncode}: "
                    f"stdout={gate_proc.stdout!r} stderr={gate_proc.stderr!r}"
                )
            try:
                report = json.loads(out_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise AssertionError(f"Paso 10: JSON de eval_gate inválido: {exc}") from exc
            if not isinstance(report, dict) or report.get("canary") is None:
                raise AssertionError(f"Paso 10: report.canary es None: {report}")

            recorded = _get_mock_requests(mock_url)
            if not (1 <= len(recorded) <= 12):
                raise AssertionError(
                    f"Paso 10: mock-llm recibió {len(recorded)} peticiones (esperado 1..12)"
                )

            artifacts_and_output = [
                ("stdout", gate_proc.stdout),
                ("stderr", gate_proc.stderr),
                ("eval_gate.json", out_json.read_text(encoding="utf-8")),
                ("comment.md", out_md.read_text(encoding="utf-8")),
                ("report.html", out_html.read_text(encoding="utf-8")),
            ]
            for label, content in artifacts_and_output:
                if canary_key in content or master_key in content:
                    raise AssertionError(f"Paso 10: secreto filtrado en {label}")
        finally:
            subprocess.run(  # noqa: S603
                [
                    sys.executable,
                    canary_key_script,
                    "delete",
                    "--proxy-url",
                    litellm_url,
                    "--key-file",
                    str(canary_key_file),
                ],
                env=key_env,
                capture_output=True,
                text=True,
                check=False,
            )

    _check_fallback(litellm_url, mock_url, auth_headers)
    _run_finops_cases(litellm_url, litellm_block_url, mock_url, master_key)


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test de LLMGate contra LiteLLM + mock-llm.")
    parser.add_argument("--litellm-url", required=True)
    parser.add_argument("--litellm-block-url", required=True)
    parser.add_argument("--mock-url", required=True)
    parser.add_argument("--master-key", default="")
    parser.add_argument("--shutdown-only", action="store_true")
    args = parser.parse_args()
    master_key = args.master_key or os.environ.get("LITELLM_MASTER_KEY", "")
    if not master_key:
        print("SMOKE FAIL: falta LITELLM_MASTER_KEY", file=sys.stderr)
        return 1
    try:
        if args.shutdown_only:
            _trigger_shutdown_request(args.litellm_url, master_key)
        else:
            run_smoke(args.litellm_url, args.litellm_block_url, args.mock_url, master_key)
    except AssertionError as exc:
        print(f"SMOKE FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
