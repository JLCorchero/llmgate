"""Comprobaciones de presupuesto por proyecto en el smoke (Fase 3 · T4).

Se ejecuta desde el anfitrión contra el entorno efímero `llmgate-smoke`.
Crea las claves mediante `scripts/project_key.py` dentro del servicio `litellm`,
verifica CA2, CA3, CA5 y el rechazo de alias activos repetidos, y limpia al salir.
Nunca imprime claves, contraseñas ni URLs de conexión.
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
import urllib.parse
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "litellm" / "config.yaml"
COST_TOLERANCE_USD = Decimal("1e-9")
CAMPAIGN_BUDGET_CALLS = Decimal("10")
WAIT_TIMEOUT_S = 30.0
POLL_INTERVAL_S = 0.25
HTTP_TIMEOUT_S = 15.0

CAMPAIGN_PROJECT = "campaignpilot"
CAMPAIGN_PROVENANCE = "test_session"
CAMPAIGN_ALIAS = f"{CAMPAIGN_PROJECT}--{CAMPAIGN_PROVENANCE}"

FINRAG_PROJECT = "finrag"
FINRAG_PROVENANCE = "test_session"
FINRAG_ALIAS = f"{FINRAG_PROJECT}--{FINRAG_PROVENANCE}"

MODELS = ("mock-primary", "mock-secondary")


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = HTTP_TIMEOUT_S,
) -> tuple[int, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = None
        return exc.code, parsed


def _compose_cmd(project: str, env_file: str, *args: str) -> list[str]:
    return ["docker", "compose", "-p", project, "--env-file", env_file, *args]


def _run_compose(
    project: str,
    env_file: str,
    *args: str,
    check: bool = True,
    timeout: float = 60.0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        _compose_cmd(project, env_file, *args),
        capture_output=True,
        text=True,
        check=check,
        timeout=timeout,
    )


def _psql(
    project: str,
    env_file: str,
    database: str,
    sql: str,
    *,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    script = (
        f'PGPASSWORD="$POSTGRES_PASSWORD" psql -v ON_ERROR_STOP=1 -tAc "$1" '
        f'-U "$POSTGRES_USER" -d {database}'
    )
    return _run_compose(
        project,
        env_file,
        "exec",
        "-T",
        "postgres",
        "sh",
        "-c",
        script,
        "--",
        sql,
        check=check,
    )


def _run_project_key(
    project: str,
    env_file: str,
    *,
    target_project: str,
    provenance: str,
    max_budget: Decimal,
    period: str,
    models: tuple[str, ...],
) -> subprocess.CompletedProcess[str]:
    """Ejecuta `scripts/project_key.py` en el servicio `litellm` del smoke."""
    return _run_compose(
        project,
        env_file,
        "run",
        "--rm",
        "--no-deps",
        "-T",
        "-v",
        f"{ROOT / 'scripts' / 'project_key.py'}:/app/scripts/project_key.py:ro",
        "--entrypoint",
        "/app/.venv/bin/python3",
        "litellm",
        "/app/scripts/project_key.py",
        "--project",
        target_project,
        "--provenance",
        provenance,
        "--max-budget",
        str(max_budget),
        "--period",
        period,
        "--models",
        *models,
        "--proxy-url",
        "http://litellm:4000",
        "--proxy-config",
        "/app/config.yaml",
        "--db-host",
        "postgres",
        check=False,
    )


def _create_key(
    project: str,
    env_file: str,
    *,
    target_project: str,
    provenance: str,
    max_budget: Decimal,
    period: str,
    models: tuple[str, ...],
) -> str:
    proc = _run_project_key(
        project,
        env_file,
        target_project=target_project,
        provenance=provenance,
        max_budget=max_budget,
        period=period,
        models=models,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"project_key.py ({target_project}--{provenance}) falló con rc={proc.returncode}: "
            f"{proc.stderr.strip()}"
        )
    key = proc.stdout.strip()
    if not key:
        raise AssertionError(
            f"project_key.py ({target_project}--{provenance}) devolvió stdout vacío"
        )
    return key


def _delete_alias(litellm_url: str, master_key: str, alias: str) -> None:
    with contextlib.suppress(OSError, urllib.error.URLError):
        _http_json(
            f"{litellm_url}/key/delete",
            method="POST",
            payload={"key_aliases": [alias]},
            headers={"Authorization": f"Bearer {master_key}"},
        )


def _reset_mock(mock_url: str) -> None:
    status, _ = _http_json(f"{mock_url}/_reset", method="POST")
    if status != 200:
        raise AssertionError(f"POST /_reset devolvió {status}")


def _set_mock_mode(mock_url: str, modes: dict[str, str]) -> None:
    status, _ = _http_json(f"{mock_url}/_mode", method="POST", payload=modes)
    if status != 200:
        raise AssertionError(f"POST /_mode devolvió {status}")


def _get_mock_requests(mock_url: str) -> list[dict[str, Any]]:
    status, body = _http_json(f"{mock_url}/_requests")
    if status != 200 or not isinstance(body, list):
        raise AssertionError(f"GET /_requests devolvió {status}")
    return body


def _single_call_cost_usd() -> Decimal:
    """Calcula el coste de 1 token de entrada + 1 de salida para `mock-primary`."""
    parsed = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    for entry in parsed.get("model_list", []):
        if isinstance(entry, dict) and entry.get("model_name") == "mock-primary":
            info = entry.get("model_info", {})
            input_cost = Decimal(str(info["input_cost_per_token"]))
            output_cost = Decimal(str(info["output_cost_per_token"]))
            return input_cost + output_cost
    raise AssertionError("No se encontró mock-primary en litellm/config.yaml")


BUDGET_ROW_SQL: dict[str, str] = {
    CAMPAIGN_ALIAS: (
        "SELECT origin, provenance, project, key_alias, max_budget_usd, period "
        "FROM budgets WHERE key_alias = 'campaignpilot--test_session';"
    ),
    FINRAG_ALIAS: (
        "SELECT origin, provenance, project, key_alias, max_budget_usd, period "
        "FROM budgets WHERE key_alias = 'finrag--test_session';"
    ),
}

EVENT_ROWS_SQL: dict[tuple[str, str], str] = {
    (CAMPAIGN_PROJECT, CAMPAIGN_PROVENANCE): (
        "SELECT status, COALESCE(model_served, ''), fallback_used, "
        "COALESCE(cost_usd::text, '') "
        "FROM llm_events WHERE project = 'campaignpilot' AND provenance = 'test_session';"
    ),
    (FINRAG_PROJECT, FINRAG_PROVENANCE): (
        "SELECT status, COALESCE(model_served, ''), fallback_used, "
        "COALESCE(cost_usd::text, '') "
        "FROM llm_events WHERE project = 'finrag' AND provenance = 'test_session';"
    ),
}


def _fetch_budget_row(project: str, env_file: str, alias: str) -> tuple[str, ...]:
    sql = BUDGET_ROW_SQL[alias]
    proc = _psql(project, env_file, "llmgate", sql)
    raw = proc.stdout.strip()
    if not raw or "|" not in raw:
        raise AssertionError(f"No se encontró fila en budgets para {alias}")
    return tuple(raw.split("|"))


def _assert_budget_row(
    row: tuple[str, ...],
    *,
    expected_project: str,
    expected_provenance: str,
    expected_alias: str,
    expected_budget: Decimal,
    expected_period: str,
) -> None:
    origin, provenance, proj, alias, max_budget_s, period = row
    if (
        origin != "simulated"
        or provenance != expected_provenance
        or proj != expected_project
        or alias != expected_alias
        or Decimal(max_budget_s) != expected_budget
        or period != expected_period
    ):
        raise AssertionError(f"Fila de budgets inesperada para {expected_alias}: {row!r}")


def _fetch_key_spend(litellm_url: str, master_key: str, alias: str) -> Decimal:
    query = urllib.parse.urlencode({"key_alias": alias, "return_full_object": "true"})
    status, body = _http_json(
        f"{litellm_url}/key/list?{query}",
        headers={"Authorization": f"Bearer {master_key}"},
    )
    if status != 200 or not isinstance(body, dict):
        raise AssertionError(f"GET /key/list ({alias}) devolvió {status}")
    for item in body.get("keys", []):
        if isinstance(item, dict) and item.get("key_alias") == alias:
            spend = item.get("spend")
            if spend is None:
                raise AssertionError(f"La clave {alias} no devolvió campo spend")
            return Decimal(str(spend))
    raise AssertionError(f"Alias {alias} no encontrado en /key/list")


def _fetch_event_rows(
    project: str, env_file: str, *, target_project: str, provenance: str
) -> list[dict[str, str]]:
    sql = EVENT_ROWS_SQL[(target_project, provenance)]
    proc = _psql(project, env_file, "llmgate", sql)
    rows: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        status, model_served, fallback_used, cost_s = line.split("|")
        rows.append(
            {
                "status": status,
                "model_served": model_served,
                "fallback_used": fallback_used,
                "cost_usd": cost_s,
            }
        )
    return rows


def run_budget_smoke(
    project: str,
    env_file: str,
    litellm_url: str,
    mock_url: str,
    master_key: str,
) -> None:
    """Ejecuta las comprobaciones de presupuesto por proyecto (T4)."""
    call_cost = _single_call_cost_usd()
    # LiteLLM reserva antes el coste máximo (entrada contada + `max_tokens`), no el real. Con
    # `max_tokens: 1` la reserva son unos pocos costes reales: caben algunas peticiones y corta.
    campaign_budget = (call_cost * CAMPAIGN_BUDGET_CALLS).normalize()
    finrag_budget = Decimal("1.00")

    campaign_key: str | None = None
    finrag_key: str | None = None
    try:
        campaign_key = _create_key(
            project,
            env_file,
            target_project=CAMPAIGN_PROJECT,
            provenance=CAMPAIGN_PROVENANCE,
            max_budget=campaign_budget,
            period="1d",
            models=MODELS,
        )
        finrag_key = _create_key(
            project,
            env_file,
            target_project=FINRAG_PROJECT,
            provenance=FINRAG_PROVENANCE,
            max_budget=finrag_budget,
            period="7d",
            models=MODELS,
        )

        # Verificar filas de budgets creadas.
        campaign_row = _fetch_budget_row(project, env_file, CAMPAIGN_ALIAS)
        _assert_budget_row(
            campaign_row,
            expected_project=CAMPAIGN_PROJECT,
            expected_provenance=CAMPAIGN_PROVENANCE,
            expected_alias=CAMPAIGN_ALIAS,
            expected_budget=campaign_budget,
            expected_period="1d",
        )
        finrag_row = _fetch_budget_row(project, env_file, FINRAG_ALIAS)
        _assert_budget_row(
            finrag_row,
            expected_project=FINRAG_PROJECT,
            expected_provenance=FINRAG_PROVENANCE,
            expected_alias=FINRAG_ALIAS,
            expected_budget=finrag_budget,
            expected_period="7d",
        )

        # Alias activo repetido: sale con 1 y no cambia su fila en budgets.
        dup_proc = _run_project_key(
            project,
            env_file,
            target_project=FINRAG_PROJECT,
            provenance=FINRAG_PROVENANCE,
            max_budget=Decimal("2.00"),
            period="30d",
            models=MODELS,
        )
        if dup_proc.returncode != 1:
            raise AssertionError(
                f"Alias repetido: esperado rc=1, recibido rc={dup_proc.returncode}"
            )
        if _fetch_budget_row(project, env_file, FINRAG_ALIAS) != finrag_row:
            raise AssertionError("Alias repetido modificó la fila de budgets")
        print("SMOKE BUDGET ALIAS OK: alias activo repetido rechazado sin alterar budgets")

        # CA2: campaña agota su tope y corta con 422 exacto sin llamar a mock-llm.
        campaign_headers = {"Authorization": f"Bearer {campaign_key}"}
        finrag_headers = {"Authorization": f"Bearer {finrag_key}"}

        _reset_mock(mock_url)
        accepted = 0
        rejections = 0
        deadline = time.monotonic() + WAIT_TIMEOUT_S
        first_422 = False

        while time.monotonic() < deadline:
            status, _ = _http_json(
                f"{litellm_url}/v1/chat/completions",
                method="POST",
                payload={
                    "model": "mock-primary",
                    "messages": [{"role": "user", "content": "Prueba presupuesto"}],
                    "max_tokens": 1,
                },
                headers=campaign_headers,
            )
            if status == 200:
                accepted += 1
                time.sleep(POLL_INTERVAL_S)
                continue
            if status == 422:
                rejections += 1
                first_422 = True
                break
            raise AssertionError(f"CA2: esperado 200 o 422, recibido {status}")

        if not first_422:
            raise AssertionError(
                f"CA2: no se recibió 422 en {WAIT_TIMEOUT_S:.0f}s (aceptadas={accepted})"
            )
        if accepted < 1:
            raise AssertionError("CA2: el presupuesto no permitió ni una petición antes de cortar")

        # Rechazo limpio: 0 llamadas a mock-primary ni mock-secondary.
        _reset_mock(mock_url)
        status, _ = _http_json(
            f"{litellm_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-primary",
                "messages": [{"role": "user", "content": "Rechazo sin proveedor"}],
                "max_tokens": 1,
            },
            headers=campaign_headers,
        )
        if status != 422:
            raise AssertionError(f"CA2 (rechazo limpio): esperado 422, recibido {status}")
        rejections += 1
        called = _get_mock_requests(mock_url)
        if called:
            models_called = [str(item.get("model")) for item in called]
            raise AssertionError(f"CA2: el rechazo llegó a mock-llm: {models_called}")

        # La segunda clave (finrag) sigue respondiendo 200.
        status, _ = _http_json(
            f"{litellm_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-primary",
                "messages": [{"role": "user", "content": "Consulta finrag primaria"}],
            },
            headers=finrag_headers,
        )
        if status != 200:
            raise AssertionError(f"CA2 (finrag): esperado 200, recibido {status}")
        print(
            f"SMOKE BUDGET CA2 OK: aceptadas={accepted}, rechazos_422={rejections}, "
            "mock_llm_en_rechazo=0, finrag=200"
        )

        # CA5: incluir al menos una petición servida por el secundario (fallback).
        _reset_mock(mock_url)
        _set_mock_mode(mock_url, {"mock-primary": "503"})
        status, body = _http_json(
            f"{litellm_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "mock-primary",
                "messages": [{"role": "user", "content": "Consulta finrag fallback"}],
            },
            headers=finrag_headers,
        )
        _reset_mock(mock_url)
        if status != 200 or not isinstance(body, dict) or body.get("model") != "mock-secondary":
            raise AssertionError(f"CA5 (fallback): esperado 200 mock-secondary, recibido {status}")

        # CA3: una fila budget_exceeded por rechazo, con fallback_used falso.
        deadline_ca3 = time.monotonic() + WAIT_TIMEOUT_S
        ca3_rows: list[dict[str, str]] = []
        while time.monotonic() < deadline_ca3:
            ca3_rows = _fetch_event_rows(
                project,
                env_file,
                target_project=CAMPAIGN_PROJECT,
                provenance=CAMPAIGN_PROVENANCE,
            )
            exceeded = [r for r in ca3_rows if r["status"] == "budget_exceeded"]
            if len(exceeded) >= rejections:
                break
            time.sleep(POLL_INTERVAL_S)
        exceeded = [r for r in ca3_rows if r["status"] == "budget_exceeded"]
        if len(exceeded) != rejections:
            raise AssertionError(
                f"CA3: esperadas {rejections} filas budget_exceeded, encontradas {len(exceeded)}"
            )
        if any(r["fallback_used"] != "f" for r in exceeded):
            raise AssertionError(f"CA3: budget_exceeded con fallback_used != false: {exceeded!r}")
        print(f"SMOKE BUDGET CA3 OK: {len(exceeded)} filas budget_exceeded con fallback_used=false")

        # CA5: comparar suma Decimal de cost_usd en llm_events frente a spend en LiteLLM.
        deadline_ca5 = time.monotonic() + WAIT_TIMEOUT_S
        last_events_cost = Decimal("0")
        last_litellm_spend = Decimal("0")
        matched = False
        has_secondary = False

        while time.monotonic() < deadline_ca5:
            finrag_events = _fetch_event_rows(
                project,
                env_file,
                target_project=FINRAG_PROJECT,
                provenance=FINRAG_PROVENANCE,
            )
            has_secondary = any(r["model_served"] == "mock-secondary" for r in finrag_events)
            last_events_cost = sum(
                (Decimal(r["cost_usd"]) for r in finrag_events if r["cost_usd"]),
                Decimal("0"),
            )
            last_litellm_spend = _fetch_key_spend(litellm_url, master_key, FINRAG_ALIAS)
            if (
                has_secondary
                and last_events_cost > 0
                and last_litellm_spend > 0
                and abs(last_events_cost - last_litellm_spend) <= COST_TOLERANCE_USD
            ):
                matched = True
                break
            time.sleep(POLL_INTERVAL_S)

        if not matched:
            raise AssertionError(
                f"CA5: desajuste tras {WAIT_TIMEOUT_S:.0f}s "
                f"(llm_events={last_events_cost}, litellm_spend={last_litellm_spend}, "
                f"secondary={has_secondary}, tolerancia={COST_TOLERANCE_USD})"
            )
        print(
            f"SMOKE BUDGET CA5 OK: llm_events={last_events_cost} USD, "
            f"litellm_spend={last_litellm_spend} USD (tolerancia={COST_TOLERANCE_USD})"
        )
        print("SMOKE BUDGET OK")
    finally:
        with contextlib.suppress(OSError, urllib.error.URLError, AssertionError):
            _reset_mock(mock_url)
        if campaign_key is not None:
            _delete_alias(litellm_url, master_key, CAMPAIGN_ALIAS)
        if finrag_key is not None:
            _delete_alias(litellm_url, master_key, FINRAG_ALIAS)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica presupuestos por proyecto en el smoke.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--litellm-url", required=True)
    parser.add_argument("--mock-url", required=True)
    args = parser.parse_args()

    master_key = os.environ.get("LITELLM_MASTER_KEY", "").strip()
    if not master_key:
        print("SMOKE BUDGET FAIL: falta LITELLM_MASTER_KEY", file=sys.stderr)
        return 1
    try:
        run_budget_smoke(
            args.project,
            args.env_file,
            args.litellm_url,
            args.mock_url,
            master_key,
        )
    except AssertionError as exc:
        print(f"SMOKE BUDGET FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
