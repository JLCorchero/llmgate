"""Comprobaciones de caídas y recuperación de PostgreSQL en el smoke (Fase 3 · T3b).

Se ejecuta desde el anfitrión contra el entorno efímero `llmgate-smoke`.
Nunca imprime contraseñas, claves ni URLs de conexión.
"""

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any

KEY_ALIAS = "llmgate--smoke"
COUNT_EVENTS_SQL = (
    "SELECT count(*), count(DISTINCT request_id) FROM llm_events "
    "WHERE project = 'llmgate' AND provenance = 'smoke';"
)
OUTAGE_503_TIMEOUT_S = 30.0
RECOVERY_200_TIMEOUT_S = 60.0
FLUSH_TIMEOUT_S = 25.0
POLL_INTERVAL_S = 0.25
REFUSED_LOG_TEXT = 'database "llmgate" is not currently accepting connections'
HTTP_TIMEOUT_S = 10.0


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
        exc.read()
        return exc.code, None


def _compose_cmd(project: str, env_file: str, *args: str) -> list[str]:
    return ["docker", "compose", "-p", project, "--env-file", env_file, *args]


def _run_compose(
    project: str,
    env_file: str,
    *args: str,
    check: bool = True,
    timeout: float = 30.0,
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
    # La contraseña y el usuario se leen dentro del contenedor; nunca van en la orden.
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


def _litellm_identity(project: str, env_file: str) -> tuple[str, str]:
    ps = _run_compose(project, env_file, "ps", "-q", "litellm")
    cid = ps.stdout.strip()
    if not cid:
        raise AssertionError("No se encontró el contenedor litellm del smoke")
    insp = subprocess.run(  # noqa: S603
        ["docker", "inspect", "--format", "{{.Id}} {{.State.StartedAt}}", cid],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=10.0,
    )
    parts = insp.stdout.strip().split(" ", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise AssertionError("No se pudo obtener la identidad del contenedor litellm")
    return parts[0], parts[1]


def _assert_same_identity(
    project: str, env_file: str, expected: tuple[str, str], label: str
) -> None:
    current = _litellm_identity(project, env_file)
    if current != expected:
        raise AssertionError(
            f"{label}: el proxy litellm se reinició (antes={expected}, ahora={current})"
        )


def _generate_key(litellm_url: str, master_key: str) -> str:
    status, body = _http_json(
        f"{litellm_url}/key/generate",
        method="POST",
        payload={
            "key_alias": KEY_ALIAS,
            "models": ["mock-chat"],
            "max_budget": 10.0,
        },
        headers={"Authorization": f"Bearer {master_key}"},
    )
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("key"), str):
        raise AssertionError(f"/key/generate ({KEY_ALIAS}) devolvió {status}")
    return str(body["key"])


def _delete_key(litellm_url: str, master_key: str, key: str) -> None:
    with contextlib.suppress(OSError, urllib.error.URLError):
        _http_json(
            f"{litellm_url}/key/delete",
            method="POST",
            payload={"keys": [key]},
            headers={"Authorization": f"Bearer {master_key}"},
        )


def _chat(litellm_url: str, api_key: str, prompt: str, *, timeout: float = HTTP_TIMEOUT_S) -> int:
    status, _ = _http_json(
        f"{litellm_url}/v1/chat/completions",
        method="POST",
        payload={
            "model": "mock-chat",
            "messages": [{"role": "user", "content": prompt}],
        },
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=timeout,
    )
    return status


def _count_events(project: str, env_file: str) -> tuple[int, int]:
    proc = _psql(project, env_file, "llmgate", COUNT_EVENTS_SQL)
    raw = proc.stdout.strip()
    total_s, distinct_s = raw.split("|", 1)
    return int(total_s), int(distinct_s)


def _wait_for_events(project: str, env_file: str, expected: int, label: str) -> None:
    deadline = time.monotonic() + FLUSH_TIMEOUT_S
    last: tuple[int, int] | None = None
    while time.monotonic() < deadline:
        proc = _psql(project, env_file, "llmgate", COUNT_EVENTS_SQL, check=False)
        if proc.returncode == 0:
            raw = proc.stdout.strip()
            if "|" in raw:
                total_s, distinct_s = raw.split("|", 1)
                total, distinct = int(total_s), int(distinct_s)
                last = (total, distinct)
                if total > expected:
                    raise AssertionError(
                        f"{label}: esperadas {expected} filas, encontradas {total} "
                        f"(distintas={distinct})"
                    )
                if total == expected and distinct == expected:
                    return
                if total == expected and distinct != expected:
                    raise AssertionError(
                        f"{label}: filas duplicadas (total={total}, distintas={distinct})"
                    )
        time.sleep(POLL_INTERVAL_S)
    raise AssertionError(
        f"{label}: esperadas {expected} filas en llm_events, "
        f"último={last} tras {FLUSH_TIMEOUT_S:.0f}s"
    )


def _block_llmgate_db(project: str, env_file: str) -> None:
    _psql(
        project,
        env_file,
        "postgres",
        "ALTER DATABASE llmgate WITH ALLOW_CONNECTIONS false;",
    )
    _psql(
        project,
        env_file,
        "postgres",
        (
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = 'llmgate' AND pid <> pg_backend_pid();"
        ),
    )
    probe = _psql(project, env_file, "llmgate", "SELECT 1;", check=False)
    if probe.returncode == 0:
        raise AssertionError("CA1: la base llmgate sigue aceptando conexiones")


def _refused_connections(project: str, env_file: str) -> int:
    """Conexiones a `llmgate` rechazadas por PostgreSQL, según sus propios logs."""
    proc = _run_compose(project, env_file, "logs", "--no-color", "postgres")
    return proc.stdout.count(REFUSED_LOG_TEXT)


def _wait_for_refused_write(project: str, env_file: str, baseline: int) -> None:
    """Espera a que el registro intente escribir con la base cerrada.

    Sin esto la base podría restaurarse antes del primer intento y no se probaría el reintento.
    """
    deadline = time.monotonic() + FLUSH_TIMEOUT_S
    while time.monotonic() < deadline:
        if _refused_connections(project, env_file) > baseline:
            return
        time.sleep(POLL_INTERVAL_S)
    raise AssertionError("CA1: el registro no intentó escribir durante la caída de llmgate")


def _restore_llmgate_db(project: str, env_file: str) -> None:
    _psql(
        project,
        env_file,
        "postgres",
        "ALTER DATABASE llmgate WITH ALLOW_CONNECTIONS true;",
    )


def run_outage_smoke(project: str, env_file: str, litellm_url: str, master_key: str) -> None:
    """Ejecuta CA1, CA2, CA3 y CA4 sin reiniciar el proxy."""
    before = _litellm_identity(project, env_file)
    api_key = _generate_key(litellm_url, master_key)
    llmgate_blocked = False
    postgres_stopped = False
    expected_rows = 0

    try:
        # CA1: caída solo de la base llmgate.
        _block_llmgate_db(project, env_file)
        llmgate_blocked = True
        refused_before = _refused_connections(project, env_file)
        for idx in (1, 2):
            status = _chat(litellm_url, api_key, f"Prueba llmgate caida {idx}")
            if status != 200:
                raise AssertionError(f"CA1 (petición {idx}): esperado 200, recibido {status}")
            expected_rows += 1
        _wait_for_refused_write(project, env_file, refused_before)
        _restore_llmgate_db(project, env_file)
        llmgate_blocked = False
        _wait_for_events(project, env_file, expected_rows, "CA1")
        _assert_same_identity(project, env_file, before, "CA1")
        print(f"SMOKE OUTAGE CA1 OK: {expected_rows} filas persistidas tras restaurar llmgate")

        # CA2 / CA3: caída de PostgreSQL entero con caché caliente.
        warm_status = _chat(litellm_url, api_key, "Calentamiento de cache")
        if warm_status != 200:
            raise AssertionError(f"CA2 (calentamiento): esperado 200, recibido {warm_status}")
        expected_rows += 1

        _run_compose(project, env_file, "stop", "postgres")
        postgres_stopped = True
        stop_at = time.monotonic()
        deadline_503 = stop_at + OUTAGE_503_TIMEOUT_S
        ok_during_outage = 0
        seconds_to_503: float | None = None

        while time.monotonic() < deadline_503:
            remaining = max(0.5, min(HTTP_TIMEOUT_S, deadline_503 - time.monotonic()))
            status = _chat(litellm_url, api_key, "Sonda base caida", timeout=remaining)
            if status == 200:
                ok_during_outage += 1
                expected_rows += 1
                time.sleep(POLL_INTERVAL_S)
                continue
            if status == 503:
                seconds_to_503 = time.monotonic() - stop_at
                break
            raise AssertionError(
                f"CA2/CA3: código inesperado con PostgreSQL parado: {status} (solo 200 o 503)"
            )

        if seconds_to_503 is None:
            raise AssertionError(
                f"CA2/CA3: no se recibió 503 en {OUTAGE_503_TIMEOUT_S:.0f}s tras parar PostgreSQL"
            )
        print(
            f"SMOKE OUTAGE CA2/CA3: primer 503 en {seconds_to_503:.2f}s "
            f"({ok_during_outage} respuestas 200 con PostgreSQL parado)"
        )

        # Otra petición mientras sigue parado también debe dar 503.
        still_down = _chat(litellm_url, api_key, "Segunda sonda base caida")
        if still_down != 503:
            raise AssertionError(f"CA3: esperado 503 con PostgreSQL parado, recibido {still_down}")

        # CA4: recuperación sin reiniciar el proxy.
        _run_compose(project, env_file, "start", "postgres")
        postgres_stopped = False
        start_at = time.monotonic()
        deadline_200 = start_at + RECOVERY_200_TIMEOUT_S
        seconds_to_200: float | None = None

        while time.monotonic() < deadline_200:
            remaining = max(0.5, min(HTTP_TIMEOUT_S, deadline_200 - time.monotonic()))
            status = _chat(litellm_url, api_key, "Sonda recuperacion", timeout=remaining)
            if status == 200:
                seconds_to_200 = time.monotonic() - start_at
                expected_rows += 1
                break
            if status == 503:
                time.sleep(POLL_INTERVAL_S)
                continue
            raise AssertionError(
                f"CA4: código inesperado durante recuperación: {status} (solo 503 o 200)"
            )

        if seconds_to_200 is None:
            raise AssertionError(
                f"CA4: no se recuperó el 200 en {RECOVERY_200_TIMEOUT_S:.0f}s "
                "tras arrancar PostgreSQL"
            )
        print(f"SMOKE OUTAGE CA4: recuperación (200) en {seconds_to_200:.2f}s")

        _wait_for_events(project, env_file, expected_rows, "CA4")
        total, distinct = _count_events(project, env_file)
        if (total, distinct) != (expected_rows, expected_rows):
            raise AssertionError(
                f"CA4: esperadas ({expected_rows}, {expected_rows}), "
                f"encontradas ({total}, {distinct})"
            )
        _assert_same_identity(project, env_file, before, "CA4")
        print(f"SMOKE OUTAGE OK: {total} filas únicas, 0 filas por los 503, proxy sin reiniciar")
    finally:
        if postgres_stopped:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                _run_compose(project, env_file, "start", "postgres", check=False)
        if llmgate_blocked:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                _restore_llmgate_db(project, env_file)
        _delete_key(litellm_url, master_key, api_key)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica caídas de PostgreSQL en el smoke.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--litellm-url", required=True)
    args = parser.parse_args()

    master_key = os.environ.get("LITELLM_MASTER_KEY", "").strip()
    if not master_key:
        print("SMOKE OUTAGE FAIL: falta LITELLM_MASTER_KEY", file=sys.stderr)
        return 1
    try:
        run_outage_smoke(args.project, args.env_file, args.litellm_url, master_key)
    except AssertionError as exc:
        print(f"SMOKE OUTAGE FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
