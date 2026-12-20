"""Comprobaciones reales de PostgreSQL, Alembic y roles en el smoke test (Fase 3 · T1).

Se ejecuta dentro del contenedor `migrate`, montado en solo lectura (:ro).
Nunca imprime contraseñas ni URLs de conexión y usa solo datos inocuos.
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import psycopg
from psycopg import errors
from psycopg import sql as pg_sql
from sqlalchemy.engine import make_url

ALEMBIC_BIN = "/app/.venv/bin/alembic"
TABLES = ("budgets", "eval_runs", "llm_events", "pii_events")
SAMPLE_COMMIT = "a" * 40
SAMPLE_SHA256 = "b" * 64
NOW = datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC)


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise AssertionError(f"Falta la variable de entorno obligatoria: {name}")
    return value


def _build_conninfo(owner_url: str, *, user: str, password: str, database: str) -> str:
    parsed = make_url(owner_url)
    target = parsed.set(
        drivername="postgresql",
        username=user,
        password=password,
        database=database,
    )
    return target.render_as_string(hide_password=False)


def _run_alembic(args: list[str], db_url: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "LLMGATE_DATABASE_URL": db_url}
    return subprocess.run(  # noqa: S603
        [ALEMBIC_BIN, *args],
        cwd="/app",
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def _expect_error(
    conn: psycopg.Connection[Any],
    sql: str | pg_sql.Composed,
    params: tuple[Any, ...] | None,
    expected_exc: type[psycopg.Error],
    label: str,
) -> None:
    try:
        conn.execute(sql, params)
    except expected_exc:
        return
    except psycopg.Error as exc:
        raise AssertionError(
            f"{label}: esperado {expected_exc.__name__}, obtenido {type(exc).__name__}"
        ) from None
    raise AssertionError(f"{label}: la consulta debía fallar con {expected_exc.__name__}")


def _check_migrations(owner_url: str, owner_password: str) -> None:
    for cmd in (
        ["downgrade", "base"],
        ["upgrade", "head"],
        ["check"],
    ):
        proc = _run_alembic(cmd, owner_url)
        if proc.returncode != 0:
            raise AssertionError(
                f"alembic {' '.join(cmd)} falló ({proc.returncode}): "
                f"{proc.stderr.strip() or proc.stdout.strip()}"
            )

    litellm_url = make_url(owner_url).set(database="litellm").render_as_string(hide_password=False)
    refused = _run_alembic(["upgrade", "head"], litellm_url)
    combined = f"{refused.stdout}\n{refused.stderr}"
    if refused.returncode == 0:
        raise AssertionError("alembic upgrade head debía rechazar la base 'litellm'")
    if "debe apuntar exactamente a la base" not in combined:
        raise AssertionError(
            "alembic upgrade head contra 'litellm' falló sin el motivo esperado de la guarda"
        )
    if owner_password in combined:
        raise AssertionError("La salida de alembic filtró la contraseña de PostgreSQL")


def _insert_budget_sql(
    *,
    origin: str | None = "simulated",
    provenance: str | None = "smoke",
    key_alias: str | None = None,
    max_budget: Decimal = Decimal("1.500000000000"),
) -> tuple[str, tuple[Any, ...]]:
    return (
        """
        INSERT INTO budgets (
            origin, provenance, created_at, project, key_alias, max_budget_usd, period
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            origin,
            provenance,
            NOW,
            "smoke-project",
            key_alias or f"alias-{uuid.uuid4().hex[:8]}",
            max_budget,
            "30d",
        ),
    )


def _insert_eval_run_sql(
    *,
    origin: str | None = "simulated",
    provenance: str | None = "smoke",
    kind: str = "eval_gate",
    run_number: int = 1,
    cases_passed: int = 10,
    cases_total: int = 12,
    cost_usd: Decimal | None = Decimal("0.012345678901"),
    commit_sha: str = SAMPLE_COMMIT,
    report_sha256: str | None = SAMPLE_SHA256,
) -> tuple[str, tuple[Any, ...]]:
    return (
        """
        INSERT INTO eval_runs (
            origin, provenance, occurred_at, kind, run_number, verdict,
            models, commit_sha, cases_passed, cases_total, cost_usd, report_sha256
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            origin,
            provenance,
            NOW,
            kind,
            run_number,
            "PASS",
            ["mock-chat"],
            commit_sha,
            cases_passed,
            cases_total,
            cost_usd,
            report_sha256,
        ),
    )


def _insert_llm_event_sql(
    *,
    origin: str | None = "simulated",
    provenance: str | None = "smoke",
    request_id: uuid.UUID | None = None,
    input_tokens: int | None = 12,
    output_tokens: int | None = 8,
    cost_usd: Decimal | None = Decimal("0.000100000000"),
    latency_ms: int | None = 42,
    fallback_used: bool = False,
    error_category: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    return (
        """
        INSERT INTO llm_events (
            origin, provenance, request_id, occurred_at, project, call_type,
            model_requested, model_served, status, input_tokens, output_tokens,
            cost_usd, latency_ms, fallback_used, error_category
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            origin,
            provenance,
            request_id or uuid.uuid4(),
            NOW,
            "smoke-project",
            "chat",
            "mock-primary",
            "mock-primary",
            "success",
            input_tokens,
            output_tokens,
            cost_usd,
            latency_ms,
            fallback_used,
            error_category,
        ),
    )


def _insert_pii_event_sql(
    *,
    origin: str | None = "simulated",
    provenance: str | None = "smoke",
    request_id: uuid.UUID | None = None,
    entity_counts_json: str = '{"ES_DNI": 1}',
) -> tuple[str, tuple[Any, ...]]:
    return (
        """
        INSERT INTO pii_events (
            origin, provenance, request_id, occurred_at, project,
            call_type, action, entity_counts, value_hashes
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
        """,
        (
            origin,
            provenance,
            request_id or uuid.uuid4(),
            NOW,
            "smoke-project",
            "chat",
            "mask",
            entity_counts_json,
            ["hash-smoke-1"],
        ),
    )


def _check_constraints(owner_conninfo: str) -> None:
    with psycopg.connect(owner_conninfo, autocommit=True) as conn:
        # Inserciones válidas en las cuatro tablas.
        budget_alias = "smoke-budget-1"
        sql, params = _insert_budget_sql(key_alias=budget_alias)
        conn.execute(sql, params)

        # Tres eval_runs con el mismo report_sha256 y distinto run_number.
        for run_num in (1, 2, 3):
            sql, params = _insert_eval_run_sql(run_number=run_num, report_sha256=SAMPLE_SHA256)
            conn.execute(sql, params)

        # Par (kind, run_number) repetido -> UniqueViolation.
        sql, params = _insert_eval_run_sql(run_number=1, report_sha256="c" * 64)
        _expect_error(conn, sql, params, errors.UniqueViolation, "eval_runs duplicado")

        llm_req_id = uuid.uuid4()
        sql, params = _insert_llm_event_sql(request_id=llm_req_id)
        conn.execute(sql, params)

        pii_req_id = uuid.uuid4()
        sql, params = _insert_pii_event_sql(request_id=pii_req_id)
        conn.execute(sql, params)

        # Unicidad en budgets, llm_events y pii_events.
        sql, params = _insert_budget_sql(key_alias=budget_alias)
        _expect_error(conn, sql, params, errors.UniqueViolation, "budgets.key_alias duplicado")
        sql, params = _insert_llm_event_sql(request_id=llm_req_id)
        _expect_error(conn, sql, params, errors.UniqueViolation, "llm_events.request_id duplicado")
        sql, params = _insert_pii_event_sql(request_id=pii_req_id)
        _expect_error(conn, sql, params, errors.UniqueViolation, "pii_events.request_id duplicado")

        # origin nulo e inválido en las cuatro tablas.
        builders = {
            "budgets": lambda orig: _insert_budget_sql(origin=orig),
            "eval_runs": lambda orig: _insert_eval_run_sql(origin=orig, run_number=99),
            "llm_events": lambda orig: _insert_llm_event_sql(origin=orig),
            "pii_events": lambda orig: _insert_pii_event_sql(origin=orig),
        }
        for table_name, builder in builders.items():
            sql, params = builder(None)
            _expect_error(conn, sql, params, errors.NotNullViolation, f"{table_name}.origin NULL")
            sql, params = builder("invalid")
            _expect_error(conn, sql, params, errors.CheckViolation, f"{table_name}.origin inválido")

        # Importes, contadores y reglas de dominio negativos o inválidos.
        sql, params = _insert_budget_sql(max_budget=Decimal("-1"))
        _expect_error(conn, sql, params, errors.CheckViolation, "budgets.max_budget_usd negativo")
        sql, params = _insert_eval_run_sql(run_number=50, cost_usd=Decimal("-0.01"))
        _expect_error(conn, sql, params, errors.CheckViolation, "eval_runs.cost_usd negativo")
        sql, params = _insert_eval_run_sql(run_number=51, cases_passed=5, cases_total=4)
        _expect_error(conn, sql, params, errors.CheckViolation, "eval_runs passed > total")
        sql, params = _insert_eval_run_sql(run_number=52, commit_sha="not-a-sha")
        _expect_error(conn, sql, params, errors.CheckViolation, "eval_runs commit_sha inválido")
        sql, params = _insert_eval_run_sql(run_number=53, report_sha256="BAD")
        _expect_error(conn, sql, params, errors.CheckViolation, "eval_runs report_sha256 inválido")
        sql, params = _insert_llm_event_sql(cost_usd=Decimal("-0.001"))
        _expect_error(conn, sql, params, errors.CheckViolation, "llm_events.cost_usd negativo")
        sql, params = _insert_llm_event_sql(input_tokens=-1)
        _expect_error(conn, sql, params, errors.CheckViolation, "llm_events.input_tokens negativo")
        sql, params = _insert_llm_event_sql(output_tokens=-1)
        _expect_error(conn, sql, params, errors.CheckViolation, "llm_events.output_tokens negativo")
        sql, params = _insert_llm_event_sql(latency_ms=-1)
        _expect_error(conn, sql, params, errors.CheckViolation, "llm_events.latency_ms negativo")
        sql, params = _insert_llm_event_sql(fallback_used=True, error_category=None)
        _expect_error(conn, sql, params, errors.CheckViolation, "llm_events fallback sin categoría")
        sql, params = _insert_pii_event_sql(entity_counts_json="[]")
        _expect_error(
            conn, sql, params, errors.CheckViolation, "pii_events entity_counts no objeto"
        )


def _check_permissions(
    owner_url: str,
    writer_pw: str,
    reader_pw: str,
) -> None:
    reader_conninfo = _build_conninfo(
        owner_url, user="llmgate_reader", password=reader_pw, database="llmgate"
    )
    writer_conninfo = _build_conninfo(
        owner_url, user="llmgate_writer", password=writer_pw, database="llmgate"
    )

    # Permisos del lector: solo SELECT en las cuatro tablas; ni escritura ni DDL ni temp.
    with psycopg.connect(reader_conninfo, autocommit=True) as conn:
        for table in TABLES:
            table_id = pg_sql.Identifier(table)
            conn.execute(pg_sql.SQL("SELECT count(*) FROM {}").format(table_id)).fetchone()

        sql, params = _insert_budget_sql(key_alias="reader-denied")
        _expect_error(conn, sql, params, errors.InsufficientPrivilege, "reader INSERT budgets")
        sql, params = _insert_eval_run_sql(run_number=200)
        _expect_error(conn, sql, params, errors.InsufficientPrivilege, "reader INSERT eval_runs")
        sql, params = _insert_llm_event_sql()
        _expect_error(conn, sql, params, errors.InsufficientPrivilege, "reader INSERT llm_events")
        sql, params = _insert_pii_event_sql()
        _expect_error(conn, sql, params, errors.InsufficientPrivilege, "reader INSERT pii_events")

        for table in TABLES:
            table_id = pg_sql.Identifier(table)
            _expect_error(
                conn,
                pg_sql.SQL("UPDATE {} SET origin = 'real'").format(table_id),
                None,
                errors.InsufficientPrivilege,
                f"reader UPDATE {table}",
            )
            _expect_error(
                conn,
                pg_sql.SQL("DELETE FROM {}").format(table_id),
                None,
                errors.InsufficientPrivilege,
                f"reader DELETE {table}",
            )

        _expect_error(
            conn,
            "CREATE TABLE smoke_reader_ddl (x integer)",
            None,
            errors.InsufficientPrivilege,
            "reader CREATE TABLE",
        )
        _expect_error(
            conn,
            "CREATE TEMP TABLE smoke_reader_tmp (x integer)",
            None,
            errors.InsufficientPrivilege,
            "reader CREATE TEMP TABLE",
        )

    # Permisos del escritor: SELECT, INSERT y UPDATE; sin DELETE, DDL ni temp.
    with psycopg.connect(writer_conninfo, autocommit=True) as conn:
        sql, params = _insert_budget_sql(key_alias="writer-ok")
        conn.execute(sql, params)
        conn.execute(
            "UPDATE budgets SET period = '7d' WHERE key_alias = %s",
            ("writer-ok",),
        )
        conn.execute("SELECT count(*) FROM budgets").fetchone()

        sql, params = _insert_eval_run_sql(run_number=300)
        conn.execute(sql, params)
        conn.execute(
            "UPDATE eval_runs SET verdict = 'FAIL' WHERE kind = 'eval_gate' AND run_number = 300"
        )
        conn.execute("SELECT count(*) FROM eval_runs").fetchone()

        writer_llm_id = uuid.uuid4()
        sql, params = _insert_llm_event_sql(request_id=writer_llm_id)
        conn.execute(sql, params)
        conn.execute(
            "UPDATE llm_events SET latency_ms = 55 WHERE request_id = %s",
            (writer_llm_id,),
        )
        conn.execute("SELECT count(*) FROM llm_events").fetchone()

        writer_pii_id = uuid.uuid4()
        sql, params = _insert_pii_event_sql(request_id=writer_pii_id)
        conn.execute(sql, params)
        conn.execute(
            "UPDATE pii_events SET action = 'block' WHERE request_id = %s",
            (writer_pii_id,),
        )
        conn.execute("SELECT count(*) FROM pii_events").fetchone()

        for table in TABLES:
            table_id = pg_sql.Identifier(table)
            _expect_error(
                conn,
                pg_sql.SQL("DELETE FROM {}").format(table_id),
                None,
                errors.InsufficientPrivilege,
                f"writer DELETE {table}",
            )

        _expect_error(
            conn,
            "CREATE TABLE smoke_writer_ddl (x integer)",
            None,
            errors.InsufficientPrivilege,
            "writer CREATE TABLE",
        )
        _expect_error(
            conn,
            "CREATE TEMP TABLE smoke_writer_tmp (x integer)",
            None,
            errors.InsufficientPrivilege,
            "writer CREATE TEMP TABLE",
        )

    # Ningún rol de llmgate puede conectarse a la base litellm.
    for role, password in (("llmgate_writer", writer_pw), ("llmgate_reader", reader_pw)):
        conninfo = _build_conninfo(owner_url, user=role, password=password, database="litellm")
        try:
            with psycopg.connect(conninfo):
                raise AssertionError(f"{role} no debe poder conectarse a 'litellm'")
        except psycopg.OperationalError as exc:
            if exc.sqlstate != "42501" and "permission denied" not in str(exc).lower():
                raise AssertionError(
                    f"{role} -> litellm falló por motivo inesperado: {type(exc).__name__}"
                ) from None


def _check_timeouts_and_connection_limit(
    owner_url: str,
    writer_pw: str,
    reader_pw: str,
    litellm_url: str,
    master_key: str,
) -> None:
    writer_conninfo = _build_conninfo(
        owner_url, user="llmgate_writer", password=writer_pw, database="llmgate"
    )
    reader_conninfo = _build_conninfo(
        owner_url, user="llmgate_reader", password=reader_pw, database="llmgate"
    )

    with psycopg.connect(writer_conninfo, autocommit=True) as conn:
        _expect_error(
            conn,
            "SELECT pg_sleep(3)",
            None,
            errors.QueryCanceled,
            "writer statement_timeout (2s)",
        )
    with psycopg.connect(reader_conninfo, autocommit=True) as conn:
        _expect_error(
            conn,
            "SELECT pg_sleep(6)",
            None,
            errors.QueryCanceled,
            "reader statement_timeout (5s)",
        )

    # Agotar las 5 conexiones de llmgate_writer, verificar que la 6.ª falla
    # y que LiteLLM sigue respondiendo 200 mientras permanecen abiertas.
    conns: list[psycopg.Connection[Any]] = []
    try:
        for _ in range(5):
            conns.append(psycopg.connect(writer_conninfo, autocommit=True))
        try:
            extra = psycopg.connect(writer_conninfo, autocommit=True)
            extra.close()
            raise AssertionError("La 6.ª conexión de llmgate_writer debía fallar")
        except (errors.TooManyConnections, psycopg.OperationalError) as exc:
            if (
                not isinstance(exc, errors.TooManyConnections)
                and exc.sqlstate != "53300"
                and "too many connections" not in str(exc).lower()
            ):
                raise AssertionError(
                    f"La 6.ª conexión falló por motivo inesperado: {type(exc).__name__}"
                ) from None

        payload = json.dumps(
            {
                "model": "mock-chat",
                "messages": [{"role": "user", "content": "Consulta de estado"}],
            }
        ).encode("utf-8")
        req = urllib.request.Request(  # noqa: S310
            f"{litellm_url}/v1/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {master_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
                if resp.status != 200:
                    raise AssertionError(
                        f"Proxy devolvió {resp.status} con conexiones de writer agotadas"
                    )
        except urllib.error.HTTPError as exc:
            raise AssertionError(
                f"Proxy devolvió HTTP {exc.code} con conexiones de writer agotadas"
            ) from None
    finally:
        for conn in conns:
            conn.close()


def main() -> int:
    owner_url = _require_env("LLMGATE_DATABASE_URL")
    writer_pw = _require_env("LLMGATE_WRITER_PASSWORD")
    reader_pw = _require_env("LLMGATE_READER_PASSWORD")
    master_key = _require_env("LITELLM_MASTER_KEY")
    litellm_url = os.environ.get("LITELLM_INTERNAL_URL", "http://litellm:4000").rstrip("/")

    parsed_owner = make_url(owner_url)
    owner_password = parsed_owner.password or ""
    owner_conninfo = parsed_owner.set(drivername="postgresql").render_as_string(hide_password=False)

    try:
        _check_migrations(owner_url, owner_password)
        _check_constraints(owner_conninfo)
        _check_permissions(owner_url, writer_pw, reader_pw)
        _check_timeouts_and_connection_limit(
            owner_url, writer_pw, reader_pw, litellm_url, master_key
        )
    except AssertionError as exc:
        print(f"SMOKE DB FAIL: {exc}", file=sys.stderr)
        return 1

    print("SMOKE DB OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
