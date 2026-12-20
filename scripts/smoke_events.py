"""Comprobaciones de persistencia FinOps y privacidad en PostgreSQL (Fase 3 · T3a.2).

Se ejecuta dentro del contenedor `migrate`, montado en solo lectura (:ro).
Nunca imprime contraseñas ni URLs de conexión.
"""

import argparse
import os
import re
import sys
import time
from typing import Any

import psycopg
from psycopg import sql as pg_sql
from sqlalchemy.engine import make_url

RAW_DNI = "12345678Z"
RAW_IBAN = "ES9121000418450200051332"
IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
WAIT_TIMEOUT_S = 20.0
POLL_INTERVAL_S = 0.25

# Conjunto esperado de
# (project, call_type, model_requested, model_served, status, fallback_used, error_category)
# para los casos FinOps lanzados por `smoke.py`.
EXPECTED_ROWS: list[tuple[str, str, str, str | None, str, bool, str | None]] = [
    ("finrag", "chat", "mock-chat", "mock-chat", "success", False, None),
    ("finrag", "embedding", "mock-embed", "mock-embed", "success", False, None),
    ("finrag", "chat", "mock-chat", "mock-chat", "success", False, None),
    ("finrag", "chat", "mock-primary", "mock-primary", "provider_interrupted", False, "connection"),
    ("finrag", "chat", "mock-primary", "mock-secondary", "success", True, "unavailable"),
    # Caen los dos: hubo intento de fallback, así que `fallback_used` es verdadero.
    ("finrag", "chat", "mock-primary", None, "provider_error", True, "unavailable"),
    ("campaignpilot", "chat", "mock-chat", None, "budget_exceeded", False, None),
    ("finrag", "chat", "mock-chat", None, "pii_blocked", False, None),
    ("finrag", "chat", "mock-chat", "mock-chat", "success", False, None),
]


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise AssertionError(f"Falta la variable de entorno obligatoria: {name}")
    return value


def _conninfo(owner_url: str, *, database: str) -> str:
    return (
        make_url(owner_url)
        .set(drivername="postgresql", database=database)
        .render_as_string(hide_password=False)
    )


def _fetch_finops_rows(conn: psycopg.Connection[Any]) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
        cur.execute(
            """
            SELECT
                request_id,
                project,
                provenance,
                origin,
                call_type,
                model_requested,
                model_served,
                status,
                input_tokens,
                output_tokens,
                cost_usd,
                latency_ms,
                fallback_used,
                error_category
            FROM llm_events
            WHERE project IN ('finrag', 'campaignpilot')
              AND provenance = 'smoke'
            ORDER BY id
            """
        )
        return list(cur.fetchall())


def _wait_for_count(
    conn: psycopg.Connection[Any],
    expected_min: int,
    label: str,
) -> list[dict[str, Any]]:
    deadline = time.monotonic() + WAIT_TIMEOUT_S
    rows: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        rows = _fetch_finops_rows(conn)
        if len(rows) >= expected_min:
            return rows
        time.sleep(POLL_INTERVAL_S)
    raise AssertionError(
        f"{label}: esperadas al menos {expected_min} filas en llm_events, "
        f"encontradas {len(rows)} tras {WAIT_TIMEOUT_S:.0f}s"
    )


def _check_llm_and_pii_events(llmgate_conninfo: str) -> None:
    with psycopg.connect(llmgate_conninfo, autocommit=True) as conn:
        rows = _wait_for_count(conn, len(EXPECTED_ROWS), "FinOps llm_events")
        if len(rows) != len(EXPECTED_ROWS):
            summary = [
                (
                    r["project"],
                    r["call_type"],
                    r["model_requested"],
                    r["model_served"],
                    r["status"],
                    r["fallback_used"],
                    r["error_category"],
                )
                for r in rows
            ]
            raise AssertionError(
                f"Esperadas {len(EXPECTED_ROWS)} filas exactas en llm_events, "
                f"encontradas {len(rows)}: {summary}"
            )

        observed_tuples = [
            (
                r["project"],
                r["call_type"],
                r["model_requested"],
                r["model_served"],
                r["status"],
                r["fallback_used"],
                r["error_category"],
            )
            for r in rows
        ]
        # Verificar multiconjunto esperado (sin asumir orden de drenado estricto).
        expected_remaining = list(EXPECTED_ROWS)
        for item in observed_tuples:
            if item not in expected_remaining:
                raise AssertionError(
                    f"Fila inesperada en llm_events: {item!r}; pendientes: {expected_remaining!r}"
                )
            expected_remaining.remove(item)

        # Verificar tokens/coste/origen en las filas exitosas y coste cero en rechazos.
        for r in rows:
            if r["origin"] != "simulated":
                raise AssertionError(f"Se esperaba origin='simulated': {r}")
            if r["latency_ms"] is None and r["status"] != "budget_exceeded":
                raise AssertionError(f"latency_ms nula: {r}")
            if r["status"] == "provider_error" and r["cost_usd"] is not None:
                raise AssertionError(f"cost_usd debía ser nulo (desconocido): {r}")
            if r["status"] in ("success", "provider_interrupted"):
                if r["input_tokens"] is None or r["input_tokens"] < 1:
                    raise AssertionError(f"input_tokens inválido en success: {r}")
                if r["cost_usd"] is None or r["cost_usd"] <= 0:
                    raise AssertionError(f"cost_usd inválido en success: {r}")
            if r["status"] in ("budget_exceeded", "pii_blocked") and r["cost_usd"] != 0:
                raise AssertionError(f"cost_usd debía ser 0 en {r['status']}: {r}")

        llm_ids = {r["request_id"] for r in rows}

        # Verificar pii_events: al menos un mask (finrag) y un block (finrag), ligados a llm_events.
        with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
            cur.execute(
                """
                SELECT request_id, project, provenance, origin, action, entity_counts
                FROM pii_events
                WHERE project IN ('finrag', 'campaignpilot')
                  AND provenance = 'smoke'
                ORDER BY id
                """
            )
            pii_rows = list(cur.fetchall())

        if not pii_rows:
            raise AssertionError("No se encontraron filas en pii_events para finrag/campaignpilot")
        actions = {r["action"] for r in pii_rows}
        for required_action in ("mask", "block"):
            if required_action not in actions:
                raise AssertionError(
                    f"Falta acción PII '{required_action}' en pii_events: {actions}"
                )
        for pr in pii_rows:
            if pr["request_id"] not in llm_ids:
                raise AssertionError(
                    f"pii_events.request_id={pr['request_id']} no existe en llm_events"
                )


def _scan_database_for_secrets(
    conninfo: str, db_label: str, forbidden: tuple[str, ...], *, control: str, reject_ips: bool
) -> None:
    """Recorre todas las tablas. `control` debe aparecer: demuestra que la búsqueda funciona."""
    control_found = False
    with psycopg.connect(conninfo, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_type = 'BASE TABLE'
              AND table_schema NOT IN ('pg_catalog', 'information_schema')
            ORDER BY table_schema, table_name
            """
        )
        tables = list(cur.fetchall())

        for schema, table in tables:
            query = pg_sql.SQL("SELECT row_to_json(t)::text FROM {}.{} t").format(
                pg_sql.Identifier(schema),
                pg_sql.Identifier(table),
            )
            cur.execute(query)
            for (row_text,) in cur:
                if not row_text:
                    continue
                control_found = control_found or control in row_text
                if reject_ips and IPV4_RE.search(row_text):
                    raise AssertionError(f"Dirección IP encontrada en {db_label}.{schema}.{table}")
                for needle in forbidden:
                    if needle in row_text:
                        raise AssertionError(
                            f"Dato prohibido encontrado en {db_label}.{schema}.{table}"
                        )

    if not control_found:
        raise AssertionError(f"La búsqueda en {db_label} no encontró el texto de control")


def _check_privacy_and_spend_logs(llmgate_conninfo: str, litellm_conninfo: str) -> None:
    _scan_database_for_secrets(
        llmgate_conninfo,
        "llmgate",
        (RAW_DNI, RAW_IBAN, "uthorization", "Bearer", "user-agent", "User-Agent"),
        control="finrag",
        reject_ips=True,
    )
    _scan_database_for_secrets(
        litellm_conninfo,
        "litellm",
        (RAW_DNI, RAW_IBAN),
        control="finrag--smoke",
        reject_ips=False,
    )

    with psycopg.connect(litellm_conninfo, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'LiteLLM_SpendLogs'
            )
            """
        )
        exists = bool(cur.fetchone()[0])
        if exists:
            cur.execute('SELECT count(*) FROM "LiteLLM_SpendLogs"')
            count = int(cur.fetchone()[0])
            if count != 0:
                raise AssertionError(f"LiteLLM_SpendLogs no está vacía ({count} filas)")


def _check_shutdown_row(llmgate_conninfo: str) -> None:
    """Con los proxies ya parados no hay nada que esperar: la fila está o se perdió."""
    expected = len(EXPECTED_ROWS) + 1
    with psycopg.connect(llmgate_conninfo, autocommit=True) as conn:
        rows = _fetch_finops_rows(conn)
    if len(rows) != expected:
        raise AssertionError(f"Cierre: esperadas {expected} filas, obtenidas {len(rows)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica eventos FinOps y privacidad en BD.")
    parser.add_argument("--check-shutdown", action="store_true")
    args = parser.parse_args()

    owner_url = _require_env("LLMGATE_DATABASE_URL")
    llmgate_conninfo = _conninfo(owner_url, database="llmgate")
    litellm_conninfo = _conninfo(owner_url, database="litellm")

    try:
        if args.check_shutdown:
            _check_shutdown_row(llmgate_conninfo)
            # LiteLLM escribe en su base con retraso: se busca cuando ya ha volcado todo.
            _check_privacy_and_spend_logs(llmgate_conninfo, litellm_conninfo)
        else:
            _check_llm_and_pii_events(llmgate_conninfo)
    except AssertionError as exc:
        print(f"SMOKE EVENTS FAIL: {exc}", file=sys.stderr)
        return 1

    print("SMOKE EVENTS OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
