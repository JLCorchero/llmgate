"""Smoke de la API de solo lectura contra `llmgate-smoke` (Fase 3 · T10).

Reutiliza `tests/api/http_checks.py` con `httpx.Client`. Nunca imprime contraseñas ni claves.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import json
import os
import re
import subprocess
import sys
import time
from typing import Any

import httpx

from tests.api import http_checks

SEEDED_PARAM = "SEEDED_SMOKE_API_PARAM_99"
SECTION_EXPORT_KEYS = {
    "costs": "costs",
    "budgets": "budgets",
    "fallbacks": "fallbacks",
    "eval-runs": "eval_runs",
    "pii": "pii",
}
CONCURRENCY_ROUNDS = 3
OUTAGE_503_TIMEOUT_S = 5.0
RECOVERY_200_TIMEOUT_S = 30.0
POLL_INTERVAL_S = 0.25
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def _run_compose(
    project: str,
    env_file: str,
    *args: str,
    check: bool = True,
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["docker", "compose", "-p", project, "--env-file", env_file, *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=check,
        timeout=timeout,
    )


def _psql(project: str, env_file: str, database: str, sql: str) -> str:
    script = (
        f'PGPASSWORD="$POSTGRES_PASSWORD" psql -v ON_ERROR_STOP=1 -tAc "$1" '
        f'-U "$POSTGRES_USER" -d {database}'
    )
    proc = _run_compose(project, env_file, "exec", "-T", "postgres", "sh", "-c", script, "--", sql)
    return proc.stdout.strip()


def _wait_for_postgres_healthy(project: str, env_file: str, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        proc = _run_compose(
            project,
            env_file,
            "exec",
            "-T",
            "postgres",
            "sh",
            "-c",
            'pg_isready -U "$POSTGRES_USER" -d llmgate',
            check=False,
        )
        if proc.returncode == 0:
            return
        time.sleep(POLL_INTERVAL_S)
    raise AssertionError(f"postgres no volvió a estar sano en {timeout_s:.0f}s")


def _api_identity(project: str, env_file: str) -> tuple[str, str]:
    cid = _run_compose(project, env_file, "ps", "-q", "api").stdout.strip()
    if not cid:
        raise AssertionError("No se encontró el contenedor api del smoke")
    insp = subprocess.run(  # noqa: S603
        ["docker", "inspect", "--format", "{{.Id}} {{.State.StartedAt}}", cid],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=10.0,
    )
    parts = insp.stdout.strip().split(" ", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise AssertionError("No se pudo obtener la identidad del contenedor api")
    return parts[0], parts[1]


def _ensure_unknown_cost_row(client: httpx.Client, project: str, env_file: str) -> None:
    """Crea una fila simulada sin coste conocido si todavía no existe ninguna."""
    body = client.get("/api/v1/costs?limit=100").json()
    if any(row["unknown_cost_count"] == row["records"] for row in body["items"]):
        return
    sql = (
        "INSERT INTO llm_events ("
        "origin, provenance, request_id, occurred_at, project, call_type, "
        "model_requested, model_served, status, input_tokens, output_tokens, "
        "cost_usd, latency_ms, fallback_used, error_category"
        ") VALUES ("
        "'simulated', 'smoke', gen_random_uuid(), NOW(), 'unassigned', 'chat', "
        "'mock-unknown-cost', 'mock-unknown-cost', 'success', 1, 1, "
        "NULL, 10, false, NULL"
        ");"
    )
    _psql(project, env_file, "llmgate", sql)


def _fresh_export(project: str, env_file: str) -> dict[str, Any]:
    proc = _run_compose(
        project,
        env_file,
        "--profile",
        "tools",
        "run",
        "--rm",
        "--no-deps",
        "-T",
        "tools",
        "/app/scripts/export_panel.py",
        timeout=60.0,
    )
    return json.loads(proc.stdout)


def _strip_time_dependent(section: str, data: dict[str, Any]) -> dict[str, Any]:
    if section != "budgets":
        return data
    cleaned = dict(data)
    cleaned["items"] = [
        {k: v for k, v in item.items() if k != "window_start"} for item in data["items"]
    ]
    return cleaned


def _check_matches_export(client: httpx.Client, project: str, env_file: str) -> None:
    exported = _fresh_export(project, env_file)
    for path, export_key in SECTION_EXPORT_KEYS.items():
        response = client.get(f"/api/v1/{path}?limit=100")
        if response.status_code != 200:
            raise AssertionError(f"{path} devolvió {response.status_code}")
        api_data = _strip_time_dependent(path, response.json())
        exp_data = _strip_time_dependent(path, exported[export_key])
        if api_data != exp_data:
            raise AssertionError(f"La sección {path} no coincide con el export")


def _check_concurrent_sections(api_url: str) -> None:
    def _fetch(path: str) -> tuple[str, int]:
        with httpx.Client(base_url=api_url, timeout=10.0) as client:
            resp = client.get(f"/api/v1/{path}")
            return path, resp.status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for round_idx in range(CONCURRENCY_ROUNDS):
            futures = [pool.submit(_fetch, path) for path in http_checks.SECTION_PATHS]
            for future in futures:
                path, status = future.result()
                if status != 200:
                    raise AssertionError(f"Ronda {round_idx + 1}: {path} devolvió {status}")


def _check_reader_role(project: str, env_file: str) -> None:
    sql = (
        "SELECT DISTINCT usename FROM pg_stat_activity "
        "WHERE datname = 'llmgate' AND pid <> pg_backend_pid();"
    )
    out = _psql(project, env_file, "postgres", sql)
    roles = {line.strip() for line in out.splitlines() if line.strip()}
    if "llmgate_reader" not in roles:
        raise AssertionError(f"No se observó conexión con rol llmgate_reader: {sorted(roles)}")


def _assert_all_sections_503(api_url: str) -> None:
    with httpx.Client(base_url=api_url, timeout=OUTAGE_503_TIMEOUT_S) as client:
        http_checks.check_health(client)
        for path in http_checks.SECTION_PATHS:
            start = time.monotonic()
            resp = client.get(f"/api/v1/{path}")
            elapsed = time.monotonic() - start
            http_checks.assert_error_response(resp, 503, "unavailable")
            if elapsed >= OUTAGE_503_TIMEOUT_S:
                raise AssertionError(f"{path} tardó {elapsed:.2f}s en devolver 503 (>= 5 s)")


def _assert_all_sections_200(api_url: str) -> None:
    with httpx.Client(base_url=api_url, timeout=10.0) as client:
        for path in http_checks.SECTION_PATHS:
            resp = client.get(f"/api/v1/{path}")
            if resp.status_code != 200:
                raise AssertionError(f"{path} devolvió {resp.status_code} (esperado 200)")


def _check_restart_recovery(api_url: str, project: str, env_file: str) -> None:
    """Con el pool ya usado, reinicia PostgreSQL y comprueba que la primera petición da 200."""
    before = _api_identity(project, env_file)
    _run_compose(project, env_file, "restart", "postgres")
    _wait_for_postgres_healthy(project, env_file, RECOVERY_200_TIMEOUT_S)
    with httpx.Client(base_url=api_url, timeout=10.0) as client:
        first = client.get(f"/api/v1/{http_checks.SECTION_PATHS[0]}")
        if first.status_code != 200:
            raise AssertionError(
                f"La primera petición tras reiniciar postgres devolvió {first.status_code}"
            )
    if _api_identity(project, env_file) != before:
        raise AssertionError("El contenedor api se reinició durante el reinicio de postgres")


def _check_stop_and_start(api_url: str, project: str, env_file: str) -> None:
    """Con PostgreSQL parado, /health da 200 y cada sección da 503 en < 5 s."""
    before = _api_identity(project, env_file)
    stopped = False
    try:
        _run_compose(project, env_file, "stop", "postgres")
        stopped = True
        _assert_all_sections_503(api_url)
    finally:
        if stopped:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                _run_compose(project, env_file, "start", "postgres", check=False)
                _wait_for_postgres_healthy(project, env_file, RECOVERY_200_TIMEOUT_S)

    _assert_all_sections_200(api_url)
    if _api_identity(project, env_file) != before:
        raise AssertionError("El contenedor api se reinició durante la parada de postgres")


def _check_api_logs(project: str, env_file: str) -> None:
    logs = _run_compose(project, env_file, "logs", "--no-color", "api").stdout
    forbidden = [
        "/api/v1/",
        "/health",
        "limit=",
        "offset=",
        SEEDED_PARAM,
        "12345678Z",
        "ES9121000418450200051332",
    ]
    for env_name in ("LLMGATE_READER_PASSWORD", "LLMGATE_WRITER_PASSWORD", "POSTGRES_PASSWORD"):
        value = os.environ.get(env_name, "")
        if value:
            forbidden.append(value)

    for marker in forbidden:
        if marker in logs:
            raise AssertionError("Los logs de api contienen un valor prohibido")

    # `0.0.0.0` aparece en la línea de arranque de uvicorn; cualquier otra IP es inesperada.
    unexpected_ips = {ip for ip in _IPV4_RE.findall(logs) if ip != "0.0.0.0"}  # noqa: S104
    if unexpected_ips:
        raise AssertionError("Los logs de api contienen una dirección IP")


def run_api_smoke(project: str, env_file: str, api_url: str) -> None:
    with httpx.Client(base_url=api_url, timeout=10.0, follow_redirects=False) as client:
        health_resp = client.get("/health")
        if "server" in {k.lower() for k in health_resp.headers}:
            raise AssertionError("La respuesta de la API incluye la cabecera Server")
        http_checks.check_health(client)
        http_checks.check_invalid_parameters(client, seeded_value=SEEDED_PARAM)
        http_checks.check_not_found(client)
        http_checks.check_method_not_allowed(client)

        _ensure_unknown_cost_row(client, project, env_file)
        http_checks.check_real_and_simulated_not_summed(client)
        http_checks.check_unknown_cost_is_null(client)

        _check_matches_export(client, project, env_file)

    _check_concurrent_sections(api_url)
    _check_reader_role(project, env_file)
    _check_restart_recovery(api_url, project, env_file)
    _check_stop_and_start(api_url, project, env_file)
    _check_api_logs(project, env_file)
    print("SMOKE API OK")


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke de la API de solo lectura (T10).")
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--api-url", required=True)
    args = parser.parse_args()
    try:
        run_api_smoke(args.project, args.env_file, args.api_url)
    except AssertionError as exc:
        print(f"SMOKE API FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
