"""Comprobaciones de fallback completo en el smoke (Fase 3 · T5).

Se ejecuta desde el anfitrión contra el entorno efímero `llmgate-smoke`.
Usa una clave virtual propia `llmgate--test_session` creada en `/key/generate`
y borrada al terminar (también si falla). Nunca imprime claves ni contraseñas.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "litellm" / "config.yaml"

FALLBACK_ALIAS = "llmgate--test_session"
FALLBACK_MODELS = ["mock-primary", "mock-secondary"]
# Tope amplio para que la reserva previa de coste máximo de LiteLLM no rechace el smoke.
FALLBACK_MAX_BUDGET_USD = 1.0
SMOKE_MAX_TOKENS = 16

RAW_DNI = "12345678Z"
MASKED_DNI = "<ES_DNI>"
RAW_IBAN = "ES9121000418450200051332"

HTTP_TIMEOUT_S = 15.0
EVENTS_WAIT_TIMEOUT_S = 30.0
EVENTS_POLL_INTERVAL_S = 0.25

# Márgenes de tiempo declarados para cooldown y pausas (CA6 y reinicios entre escenarios).
# COOLDOWN_RESET_MARGIN_S: margen extra tras `cooldown_time` para que LiteLLM expire la pausa.
COOLDOWN_RESET_MARGIN_S = 1.5
# COOLDOWN_BEFORE_MARGIN_S: holgura antes del límite de `cooldown_time` para tolerar latencia HTTP.
COOLDOWN_BEFORE_MARGIN_S = 0.75
# COOLDOWN_AFTER_INITIAL_MARGIN_S: espera breve tras el límite antes de empezar a sondear.
COOLDOWN_AFTER_INITIAL_MARGIN_S = 0.25
# COOLDOWN_POLL_INTERVAL_S: intervalo entre sondeos de recuperación tras cumplirse `cooldown_time`.
COOLDOWN_POLL_INTERVAL_S = 0.4
# COOLDOWN_RECOVERY_TIMEOUT_S: margen máximo adicional de sondeo tras `cooldown_time`.
COOLDOWN_RECOVERY_TIMEOUT_S = 6.0


def _load_fallback_config() -> dict[str, Any]:
    parsed = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    router = parsed.get("router_settings", {})
    primary = next(
        (m for m in parsed.get("model_list", []) if m.get("model_name") == "mock-primary"),
        None,
    )
    if not isinstance(primary, dict):
        raise AssertionError("No se encontró mock-primary en litellm/config.yaml")
    timeout = primary.get("litellm_params", {}).get("timeout")
    cooldown_time = router.get("cooldown_time")
    allowed_fails = router.get("allowed_fails")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool):
        raise AssertionError("timeout inválido en mock-primary")
    if not isinstance(cooldown_time, (int, float)) or isinstance(cooldown_time, bool):
        raise AssertionError("cooldown_time inválido en router_settings")
    if not isinstance(allowed_fails, int) or isinstance(allowed_fails, bool):
        raise AssertionError("allowed_fails inválido en router_settings")
    return {
        "timeout": float(timeout),
        "cooldown_time": float(cooldown_time),
        "allowed_fails": int(allowed_fails),
    }


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = HTTP_TIMEOUT_S,
) -> tuple[int, Any, str]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = raw
        return exc.code, parsed, raw


def _compose_cmd(project: str, env_file: str, *args: str) -> list[str]:
    return ["docker", "compose", "-p", project, "--env-file", env_file, *args]


def _psql(project: str, env_file: str, database: str, sql: str) -> subprocess.CompletedProcess[str]:
    script = (
        f'PGPASSWORD="$POSTGRES_PASSWORD" psql -v ON_ERROR_STOP=1 -tAc "$1" '
        f'-U "$POSTGRES_USER" -d {database}'
    )
    return subprocess.run(  # noqa: S603
        _compose_cmd(project, env_file, "exec", "-T", "postgres", "sh", "-c", script, "--", sql),
        capture_output=True,
        text=True,
        check=True,
        timeout=60.0,
    )


EVENT_ROWS_SQL = (
    "SELECT status, COALESCE(model_served, ''), fallback_used, COALESCE(error_category, '') "
    "FROM llm_events "
    "WHERE project = 'llmgate' AND provenance = 'test_session' "
    "ORDER BY id;"
)


def _fetch_event_rows(project: str, env_file: str) -> list[dict[str, str]]:
    proc = _psql(project, env_file, "llmgate", EVENT_ROWS_SQL)
    rows: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        status, model_served, fallback_used, error_category = line.split("|")
        rows.append(
            {
                "status": status,
                "model_served": model_served,
                "fallback_used": fallback_used,
                "error_category": error_category,
            }
        )
    return rows


def _generate_key(litellm_url: str, master_key: str) -> str:
    status, body, raw = _http_json(
        f"{litellm_url}/key/generate",
        method="POST",
        payload={
            "key_alias": FALLBACK_ALIAS,
            "models": FALLBACK_MODELS,
            "max_budget": FALLBACK_MAX_BUDGET_USD,
        },
        headers={"Authorization": f"Bearer {master_key}"},
    )
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("key"), str):
        raise AssertionError(f"/key/generate ({FALLBACK_ALIAS}) devolvió {status}: {raw}")
    return str(body["key"])


def _delete_key(litellm_url: str, master_key: str) -> None:
    with contextlib.suppress(OSError, urllib.error.URLError):
        _http_json(
            f"{litellm_url}/key/delete",
            method="POST",
            payload={"key_aliases": [FALLBACK_ALIAS]},
            headers={"Authorization": f"Bearer {master_key}"},
        )


def _reset_mock(mock_url: str) -> None:
    status, _, raw = _http_json(f"{mock_url}/_reset", method="POST")
    if status != 200:
        raise AssertionError(f"POST /_reset devolvió {status}: {raw}")


def _set_mock_mode(mock_url: str, modes: dict[str, str]) -> None:
    status, _, raw = _http_json(f"{mock_url}/_mode", method="POST", payload=modes)
    if status != 200:
        raise AssertionError(f"POST /_mode devolvió {status}: {raw}")


def _set_primary_listener(mock_url: str, state: str) -> None:
    status, _, raw = _http_json(f"{mock_url}/_listener", method="POST", payload={"primary": state})
    if status != 200:
        raise AssertionError(f"POST /_listener ({state}) devolvió {status}: {raw}")


def _get_mock_requests(mock_url: str) -> list[dict[str, Any]]:
    status, body, raw = _http_json(f"{mock_url}/_requests")
    if status != 200 or not isinstance(body, list):
        raise AssertionError(f"GET /_requests devolvió {status}: {raw}")
    return body


def _chat(
    url: str,
    headers: dict[str, str],
    *,
    content: str = "Consulta fallback",
    extra: dict[str, Any] | None = None,
) -> tuple[int, Any, str]:
    payload: dict[str, Any] = {
        "model": "mock-primary",
        "max_tokens": SMOKE_MAX_TOKENS,
        "messages": [{"role": "user", "content": content}],
    }
    if extra:
        payload.update(extra)
    return _http_json(f"{url}/v1/chat/completions", method="POST", payload=payload, headers=headers)


def _reset_and_verify_primary(
    litellm_url: str,
    mock_url: str,
    headers: dict[str, str],
    cooldown_time: float,
    label: str,
) -> None:
    """Restaura `mock-llm`, espera `cooldown_time` + margen y verifica que sirve el primario."""
    _reset_mock(mock_url)
    time.sleep(cooldown_time + COOLDOWN_RESET_MARGIN_S)
    status, body, raw = _chat(litellm_url, headers, content=f"Reinicio {label}")
    if status != 200 or not isinstance(body, dict) or body.get("model") != "mock-primary":
        raise AssertionError(
            f"Reinicio ({label}): esperado 200 mock-primary, recibido {status}: {raw}"
        )
    recorded = _get_mock_requests(mock_url)
    called = [str(item.get("model")) for item in recorded]
    if called != ["mock-primary"]:
        raise AssertionError(f"Reinicio ({label}): llamadas inesperadas: {called}")
    _reset_mock(mock_url)


def run_fallback_smoke(
    project: str,
    env_file: str,
    litellm_url: str,
    litellm_block_url: str,
    mock_url: str,
    master_key: str,
) -> None:
    """Ejecuta los escenarios CA1-CA6 de fallback completo (T5)."""
    cfg = _load_fallback_config()
    cooldown_time = cfg["cooldown_time"]
    allowed_fails = cfg["allowed_fails"]
    if allowed_fails != 2:
        raise AssertionError(f"Se esperaba allowed_fails=2, obtenido {allowed_fails}")

    key_created = False
    total_requests = 0

    try:
        api_key = _generate_key(litellm_url, master_key)
        key_created = True
        headers = {"Authorization": f"Bearer {api_key}"}

        # --- CA1 y CA2: 503, hang y puerto cerrado (2 peticiones por causa + reinicio) ---
        for cause in ("503", "hang", "closed"):
            _reset_and_verify_primary(
                litellm_url, mock_url, headers, cooldown_time, f"CA1/CA2-{cause}"
            )
            total_requests += 1

            if cause == "503":
                _set_mock_mode(mock_url, {"mock-primary": "503"})
                expected_calls = ["mock-primary", "mock-secondary"]
            elif cause == "hang":
                _set_mock_mode(mock_url, {"mock-primary": "hang"})
                expected_calls = ["mock-primary", "mock-secondary"]
            else:
                _set_primary_listener(mock_url, "closed")
                expected_calls = ["mock-secondary"]

            for attempt in (1, 2):
                prev_len = len(_get_mock_requests(mock_url))
                status, body, raw = _chat(
                    litellm_url,
                    headers,
                    content=f"CA1/CA2 {cause} #{attempt}",
                )
                total_requests += 1
                if (
                    status != 200
                    or not isinstance(body, dict)
                    or body.get("model") != "mock-secondary"
                ):
                    raise AssertionError(
                        f"CA1/CA2 ({cause} #{attempt}): esperado 200 mock-secondary, "
                        f"recibido {status}: {raw}"
                    )
                recorded = _get_mock_requests(mock_url)
                new_calls = [str(item.get("model")) for item in recorded[prev_len:]]
                if new_calls != expected_calls:
                    raise AssertionError(
                        f"CA1/CA2 ({cause} #{attempt}): esperadas llamadas {expected_calls}, "
                        f"observadas {new_calls}"
                    )

        print("SMOKE FALLBACK CA1/CA2 OK: 503, hang y puerto cerrado (2x cada causa)")

        # --- CA3: response_format, tools y tool_choice idénticos en secundario (json y tool) ---
        _reset_and_verify_primary(litellm_url, mock_url, headers, cooldown_time, "CA3")
        total_requests += 1

        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": "status_response",
                "schema": {
                    "type": "object",
                    "properties": {"ok": {"type": "boolean"}, "status": {"type": "string"}},
                    "required": ["ok", "status"],
                },
            },
        }
        tools = [
            {
                "type": "function",
                "function": {"name": "get_status", "parameters": {"type": "object"}},
            }
        ]
        tool_choice = {"type": "function", "function": {"name": "get_status"}}

        # Subcaso json
        _reset_mock(mock_url)
        _set_mock_mode(mock_url, {"mock-primary": "503", "mock-secondary": "json"})
        status, body, raw = _chat(
            litellm_url,
            headers,
            content="CA3 json",
            extra={
                "response_format": response_format,
                "tools": tools,
                "tool_choice": tool_choice,
            },
        )
        total_requests += 1
        if status != 200 or not isinstance(body, dict) or body.get("model") != "mock-secondary":
            raise AssertionError(
                f"CA3 (json): esperado 200 mock-secondary, recibido {status}: {raw}"
            )
        recorded = _get_mock_requests(mock_url)
        secondary_reqs = [item for item in recorded if item.get("model") == "mock-secondary"]
        if len(secondary_reqs) != 1:
            raise AssertionError(f"CA3 (json): llamadas a secundario={len(secondary_reqs)}")
        for field, expected_value in (
            ("response_format", response_format),
            ("tools", tools),
            ("tool_choice", tool_choice),
        ):
            if secondary_reqs[0].get(field) != expected_value:
                raise AssertionError(
                    f"CA3 (json): campo {field} alterado: {secondary_reqs[0].get(field)!r}"
                )
        json_content = body["choices"][0]["message"]["content"]
        parsed_json = json.loads(json_content)
        if not (
            isinstance(parsed_json, dict)
            and isinstance(parsed_json.get("ok"), bool)
            and isinstance(parsed_json.get("status"), str)
        ):
            raise AssertionError(f"CA3 (json): respuesta no cumple el esquema: {parsed_json!r}")

        # Subcaso tool
        prev_len = len(_get_mock_requests(mock_url))
        _set_mock_mode(mock_url, {"mock-primary": "503", "mock-secondary": "tool"})
        status, body, raw = _chat(
            litellm_url,
            headers,
            content="CA3 tool",
            extra={
                "response_format": response_format,
                "tools": tools,
                "tool_choice": tool_choice,
            },
        )
        total_requests += 1
        if status != 200 or not isinstance(body, dict) or body.get("model") != "mock-secondary":
            raise AssertionError(
                f"CA3 (tool): esperado 200 mock-secondary, recibido {status}: {raw}"
            )
        recorded = _get_mock_requests(mock_url)[prev_len:]
        secondary_reqs = [item for item in recorded if item.get("model") == "mock-secondary"]
        if len(secondary_reqs) != 1:
            raise AssertionError(f"CA3 (tool): llamadas a secundario={len(secondary_reqs)}")
        for field, expected_value in (
            ("response_format", response_format),
            ("tools", tools),
            ("tool_choice", tool_choice),
        ):
            if secondary_reqs[0].get(field) != expected_value:
                raise AssertionError(
                    f"CA3 (tool): campo {field} alterado: {secondary_reqs[0].get(field)!r}"
                )
        choice = body["choices"][0]
        if choice.get("finish_reason") != "tool_calls":
            raise AssertionError(f"CA3 (tool): finish_reason inesperado: {choice}")
        tool_calls = choice["message"].get("tool_calls")
        if not isinstance(tool_calls, list) or len(tool_calls) != 1:
            raise AssertionError(f"CA3 (tool): tool_calls inválido: {tool_calls!r}")
        if tool_calls[0]["function"]["name"] != "get_status":
            raise AssertionError(f"CA3 (tool): nombre inesperado: {tool_calls[0]!r}")
        tool_args = json.loads(tool_calls[0]["function"]["arguments"])
        if not isinstance(tool_args, dict) or tool_args != {"status": "ok"}:
            raise AssertionError(f"CA3 (tool): argumentos inesperados: {tool_args!r}")

        print("SMOKE FALLBACK CA3 OK: response_format, tools y tool_choice intactos (json y tool)")

        # --- CA4: PII enmascarada hacia el secundario y bloqueada en litellm-block ---
        _reset_and_verify_primary(litellm_url, mock_url, headers, cooldown_time, "CA4")
        total_requests += 1

        _set_mock_mode(mock_url, {"mock-primary": "503"})
        status, body, raw = _chat(litellm_url, headers, content=f"Mi DNI es {RAW_DNI}")
        total_requests += 1
        if status != 200 or not isinstance(body, dict) or body.get("model") != "mock-secondary":
            raise AssertionError(
                f"CA4 (mask): esperado 200 mock-secondary, recibido {status}: {raw}"
            )
        if RAW_DNI in raw:
            raise AssertionError("CA4 (mask): DNI filtrado en la respuesta")
        recorded = _get_mock_requests(mock_url)
        all_recorded_text = json.dumps(recorded, ensure_ascii=False)
        if RAW_DNI in all_recorded_text:
            raise AssertionError("CA4 (mask): DNI sin enmascarar en peticiones registradas")
        secondary_reqs = [item for item in recorded if item.get("model") == "mock-secondary"]
        if len(secondary_reqs) != 1 or MASKED_DNI not in json.dumps(
            secondary_reqs[0], ensure_ascii=False
        ):
            raise AssertionError(
                f"CA4 (mask): el secundario no recibió {MASKED_DNI}: {secondary_reqs!r}"
            )

        # Bloqueo en litellm-block con primario en 503
        prev_len = len(_get_mock_requests(mock_url))
        status, _, raw = _chat(litellm_block_url, headers, content=f"IBAN {RAW_IBAN}")
        total_requests += 1
        if status != 400 or "pii_blocked" not in raw:
            raise AssertionError(f"CA4 (block): esperado 400 pii_blocked, recibido {status}: {raw}")
        if RAW_IBAN in raw:
            raise AssertionError("CA4 (block): IBAN filtrado en la respuesta de error")
        new_calls = _get_mock_requests(mock_url)[prev_len:]
        if new_calls:
            raise AssertionError(f"CA4 (block): mock-llm recibió llamadas: {new_calls!r}")

        print("SMOKE FALLBACK CA4 OK: DNI enmascarado en fallback e IBAN bloqueado con 0 llamadas")

        # --- CA5: ambos caídos -> 503 con error.message no vacío y UNA sola fila provider_error ---
        _reset_and_verify_primary(litellm_url, mock_url, headers, cooldown_time, "CA5")
        total_requests += 1

        before_provider_errors = sum(
            1 for r in _fetch_event_rows(project, env_file) if r["status"] == "provider_error"
        )
        _set_mock_mode(mock_url, {"mock-primary": "503", "mock-secondary": "503"})
        status, body, raw = _chat(litellm_url, headers, content="CA5 ambos caidos")
        total_requests += 1
        if status != 503 or not isinstance(body, dict):
            raise AssertionError(f"CA5: esperado 503, recibido {status}: {raw}")
        err_msg = (
            body.get("error", {}).get("message") if isinstance(body.get("error"), dict) else ""
        )
        if not isinstance(err_msg, str) or not err_msg.strip():
            raise AssertionError(f"CA5: error.message vacío o ausente: {raw}")
        called = [str(item.get("model")) for item in _get_mock_requests(mock_url)]
        if called != ["mock-primary", "mock-secondary"]:
            raise AssertionError(f"CA5: llamadas inesperadas: {called}")

        deadline_ca5 = time.monotonic() + EVENTS_WAIT_TIMEOUT_S
        after_provider_errors = before_provider_errors
        while time.monotonic() < deadline_ca5:
            after_provider_errors = sum(
                1 for r in _fetch_event_rows(project, env_file) if r["status"] == "provider_error"
            )
            if after_provider_errors >= before_provider_errors + 1:
                break
            time.sleep(EVENTS_POLL_INTERVAL_S)
        if after_provider_errors != before_provider_errors + 1:
            raise AssertionError(
                f"CA5: esperado +1 fila provider_error, obtenido "
                f"{after_provider_errors - before_provider_errors}"
            )

        print("SMOKE FALLBACK CA5 OK: ambos caídos -> 503 y 1 fila provider_error")

        # --- CA6: allowed_fails=2, pausa al tercero y recuperación tras cooldown_time ---
        _reset_and_verify_primary(litellm_url, mock_url, headers, cooldown_time, "CA6")
        total_requests += 1

        _set_mock_mode(mock_url, {"mock-primary": "503"})
        for fail_idx in (1, 2, 3):
            prev_len = len(_get_mock_requests(mock_url))
            status, body, raw = _chat(litellm_url, headers, content=f"CA6 fallo #{fail_idx}")
            total_requests += 1
            if status != 200 or not isinstance(body, dict) or body.get("model") != "mock-secondary":
                raise AssertionError(
                    f"CA6 (fallo #{fail_idx}): esperado 200 mock-secondary, "
                    f"recibido {status}: {raw}"
                )
            new_calls = [str(item.get("model")) for item in _get_mock_requests(mock_url)[prev_len:]]
            if new_calls != ["mock-primary", "mock-secondary"]:
                raise AssertionError(
                    f"CA6 (fallo #{fail_idx}): esperadas llamadas [mock-primary, mock-secondary], "
                    f"observadas {new_calls}"
                )
        t_third = time.monotonic()

        # Primario ya sano, pero LiteLLM debe mantenerlo en pausa durante cooldown_time.
        _reset_mock(mock_url)

        wait_before = (t_third + cooldown_time - COOLDOWN_BEFORE_MARGIN_S) - time.monotonic()
        if wait_before > 0:
            time.sleep(wait_before)

        prev_len = len(_get_mock_requests(mock_url))
        status, body, raw = _chat(litellm_url, headers, content="CA6 en pausa")
        t_before_check = time.monotonic() - t_third
        total_requests += 1
        if status != 200 or not isinstance(body, dict) or body.get("model") != "mock-secondary":
            raise AssertionError(
                f"CA6 (en pausa a +{t_before_check:.2f}s): esperado 200 mock-secondary, "
                f"recibido {status}: {raw}"
            )
        new_calls = [str(item.get("model")) for item in _get_mock_requests(mock_url)[prev_len:]]
        if new_calls != ["mock-secondary"]:
            raise AssertionError(
                f"CA6 (en pausa a +{t_before_check:.2f}s): se llamó al primario: {new_calls}"
            )

        # Esperar al límite + margen inicial y sondear con tope la recuperación del primario.
        wait_after = (t_third + cooldown_time + COOLDOWN_AFTER_INITIAL_MARGIN_S) - time.monotonic()
        if wait_after > 0:
            time.sleep(wait_after)

        recovery_deadline = t_third + cooldown_time + COOLDOWN_RECOVERY_TIMEOUT_S
        t_recovered: float | None = None
        while time.monotonic() < recovery_deadline:
            prev_len = len(_get_mock_requests(mock_url))
            status, body, raw = _chat(litellm_url, headers, content="CA6 sondeo recuperacion")
            total_requests += 1
            new_calls = [str(item.get("model")) for item in _get_mock_requests(mock_url)[prev_len:]]
            if (
                status == 200
                and isinstance(body, dict)
                and body.get("model") == "mock-primary"
                and new_calls == ["mock-primary"]
            ):
                t_recovered = time.monotonic() - t_third
                break
            time.sleep(COOLDOWN_POLL_INTERVAL_S)

        if t_recovered is None:
            raise AssertionError(
                f"CA6: el primario no se recuperó en "
                f"{cooldown_time + COOLDOWN_RECOVERY_TIMEOUT_S:.2f}s"
            )

        print(
            f"SMOKE FALLBACK CA6 OK: pausa_antes={t_before_check:.2f}s "
            f"(limite={cooldown_time:.2f}s), recuperado={t_recovered:.2f}s"
        )

        # --- Comprobación final de filas en llm_events ---
        deadline_rows = time.monotonic() + EVENTS_WAIT_TIMEOUT_S
        rows: list[dict[str, str]] = []
        while time.monotonic() < deadline_rows:
            rows = _fetch_event_rows(project, env_file)
            if len(rows) >= total_requests:
                break
            time.sleep(EVENTS_POLL_INTERVAL_S)

        if len(rows) != total_requests:
            raise AssertionError(
                f"llm_events ({FALLBACK_ALIAS}): esperadas {total_requests} filas, "
                f"encontradas {len(rows)}"
            )
        bad_fallback_flags = [
            r
            for r in rows
            if r["status"] == "success"
            and (r["model_served"] == "mock-secondary") != (r["fallback_used"] == "t")
        ]
        if bad_fallback_flags:
            raise AssertionError(
                f"llm_events: fallback_used no coincide con el modelo servido: "
                f"{bad_fallback_flags!r}"
            )
        total_provider_errors = sum(1 for r in rows if r["status"] == "provider_error")
        if total_provider_errors != 1:
            raise AssertionError(
                f"llm_events: esperada 1 fila provider_error, encontradas {total_provider_errors}"
            )

        print(
            f"SMOKE FALLBACK EVENTS OK: {len(rows)}/{total_requests} filas en llm_events, "
            "fallback_used=true solo en secundario, provider_error=1"
        )
        print("SMOKE FALLBACK OK")
    finally:
        with contextlib.suppress(OSError, urllib.error.URLError, AssertionError):
            _reset_mock(mock_url)
        if key_created:
            _delete_key(litellm_url, master_key)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica fallback completo en el smoke (T5).")
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--litellm-url", required=True)
    parser.add_argument("--litellm-block-url", required=True)
    parser.add_argument("--mock-url", required=True)
    args = parser.parse_args()

    master_key = os.environ.get("LITELLM_MASTER_KEY", "").strip()
    if not master_key:
        print("SMOKE FALLBACK FAIL: falta LITELLM_MASTER_KEY", file=sys.stderr)
        return 1
    try:
        run_fallback_smoke(
            args.project,
            args.env_file,
            args.litellm_url,
            args.litellm_block_url,
            args.mock_url,
            master_key,
        )
    except AssertionError as exc:
        print(f"SMOKE FALLBACK FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
