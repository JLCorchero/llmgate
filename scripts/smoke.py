"""Comprobaciones de extremo a extremo del smoke test (solo biblioteca estándar)."""

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any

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


def _reset_mock(mock_url: str) -> None:
    status, _, _ = _http_json(f"{mock_url}/_reset", method="POST")
    if status != 200:
        raise AssertionError(f"POST /_reset devolvió {status}")


def _get_mock_requests(mock_url: str) -> list[dict[str, Any]]:
    status, body, _ = _http_json(f"{mock_url}/_requests")
    if status != 200 or not isinstance(body, list):
        raise AssertionError(f"GET /_requests devolvió {status}: {body}")
    return body


def run_smoke(
    litellm_url: str,
    litellm_block_url: str,
    mock_url: str,
    master_key: str,
) -> None:
    """Ejecuta las 5 comprobaciones HTTP del smoke contra LiteLLM y mock-llm."""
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test de LLMGate contra LiteLLM + mock-llm.")
    parser.add_argument("--litellm-url", required=True)
    parser.add_argument("--litellm-block-url", required=True)
    parser.add_argument("--mock-url", required=True)
    parser.add_argument("--master-key", required=True)
    args = parser.parse_args()
    try:
        run_smoke(args.litellm_url, args.litellm_block_url, args.mock_url, args.master_key)
    except AssertionError as exc:
        print(f"SMOKE FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
