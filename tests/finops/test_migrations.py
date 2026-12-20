"""Tests de migraciones Alembic en modo sin conexión y guarda de BD (T1 · ROJO)."""

import contextlib
import io
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql

from llmgate.finops.adapters.tables import metadata, validate_database_url

ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = ROOT / "alembic.ini"
EXPECTED_TABLES = ("budgets", "eval_runs", "llm_events", "pii_events")


def _render_offline_sql(action: str, revision: str) -> str:
    """Ejecuta Alembic en modo --sql capturando la salida sin red ni PostgreSQL."""
    assert ALEMBIC_INI.is_file(), f"Falta {ALEMBIC_INI}"
    buffer = io.StringIO()
    cfg = Config(str(ALEMBIC_INI), stdout=buffer)
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    with contextlib.redirect_stdout(buffer):
        if action == "upgrade":
            command.upgrade(cfg, revision, sql=True)
        else:
            command.downgrade(cfg, revision, sql=True)
    return buffer.getvalue()


def test_offline_upgrade_creates_tables_named_constraints_and_grants() -> None:
    sql = _render_offline_sql("upgrade", "head")

    for table in EXPECTED_TABLES:
        assert re.search(rf"CREATE\s+TABLE\s+{table}\b", sql, re.IGNORECASE), (
            f"El DDL de upgrade no crea la tabla {table}"
        )

    assert set(metadata.tables.keys()) == set(EXPECTED_TABLES), (
        "metadata debe declarar las cuatro tablas para comprobar sus restricciones en el DDL"
    )
    for table in metadata.tables.values():
        for constraint in table.constraints:
            if isinstance(constraint, (CheckConstraint, UniqueConstraint)):
                assert constraint.name, f"Restricción sin nombre en {table.name}"
                assert f"CONSTRAINT {constraint.name}" in sql, (
                    f"Falta CONSTRAINT {constraint.name} en el DDL de upgrade"
                )


def _normalize(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip()


def test_offline_upgrade_check_bodies_match_metadata() -> None:
    """`alembic check` no compara los CHECK: aquí se exige el mismo texto que en la metadata."""
    sql = _normalize(_render_offline_sql("upgrade", "head"))
    checks = [
        constraint
        for table in metadata.tables.values()
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    ]
    assert checks, "metadata no declara ningún CHECK"
    for constraint in checks:
        body = constraint.sqltext.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
        expected = _normalize(f"CONSTRAINT {constraint.name} CHECK ({body})")
        assert expected in sql, f"El CHECK {constraint.name} de la migración difiere"


def test_offline_upgrade_grants_are_exactly_the_approved_ones() -> None:
    """Conjunto exacto: cualquier GRANT de más (ALL, DELETE, ON ALL TABLES...) hace fallar."""
    sql = _render_offline_sql("upgrade", "head")
    grants = {
        _normalize(match).upper().replace(" ON TABLE ", " ON ")
        for match in re.findall(r"^\s*(GRANT\b[^;]*);", sql, re.IGNORECASE | re.MULTILINE)
    }
    expected = {"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA PUBLIC TO LLMGATE_WRITER"}
    for table in EXPECTED_TABLES:
        expected.add(f"GRANT SELECT, INSERT, UPDATE ON {table} TO llmgate_writer".upper())
        expected.add(f"GRANT SELECT ON {table} TO llmgate_reader".upper())
    assert grants == expected


def test_offline_downgrade_drops_all_tables() -> None:
    sql = _render_offline_sql("downgrade", "0001_initial:base")
    for table in EXPECTED_TABLES:
        assert re.search(rf"DROP\s+TABLE\s+{table}\b", sql, re.IGNORECASE), (
            f"El DDL de downgrade no borra la tabla {table}"
        )


def test_offline_upgrade_0002_adds_other_call_type_checks() -> None:
    sql = _normalize(_render_offline_sql("upgrade", "0001_initial:0002_call_type_other"))
    for table, constraint in (
        ("llm_events", "ck_llm_events_call_type"),
        ("pii_events", "ck_pii_events_call_type"),
    ):
        assert f"ALTER TABLE {table} DROP CONSTRAINT {constraint}" in sql
        assert (
            f"ALTER TABLE {table} ADD CONSTRAINT {constraint} "
            "CHECK (call_type IN ('chat', 'embedding', 'other'))"
        ) in sql


def test_offline_downgrade_0002_restores_previous_checks_without_deleting_data() -> None:
    sql = _normalize(_render_offline_sql("downgrade", "0002_call_type_other:0001_initial"))
    assert "DELETE " not in sql.upper()
    assert "TRUNCATE " not in sql.upper()
    assert "DROP TABLE" not in sql.upper()
    for table, constraint in (
        ("llm_events", "ck_llm_events_call_type"),
        ("pii_events", "ck_pii_events_call_type"),
    ):
        assert f"ALTER TABLE {table} DROP CONSTRAINT {constraint}" in sql
        assert (
            f"ALTER TABLE {table} ADD CONSTRAINT {constraint} "
            "CHECK (call_type IN ('chat', 'embedding'))"
        ) in sql


def test_offline_upgrade_0003_adds_experiment_column_and_check() -> None:
    sql = _normalize(
        _render_offline_sql("upgrade", "0002_call_type_other:0003_eval_runs_experiment")
    )
    assert "ALTER TABLE eval_runs ADD COLUMN experiment JSONB" in sql
    assert "CONSTRAINT ck_eval_runs_experiment CHECK" in sql
    assert "experiment IS NULL OR" in sql
    assert "kind = 'experiment'" in sql
    assert "jsonb_typeof(experiment) = 'object'" in sql


def test_offline_downgrade_0003_drops_check_and_experiment_column() -> None:
    sql = _normalize(
        _render_offline_sql("downgrade", "0003_eval_runs_experiment:0002_call_type_other")
    )
    assert "ALTER TABLE eval_runs DROP CONSTRAINT ck_eval_runs_experiment" in sql
    assert "ALTER TABLE eval_runs DROP COLUMN experiment" in sql
    assert "DROP TABLE" not in sql.upper()


def test_validate_database_url_accepts_and_normalizes_valid_urls() -> None:
    raw = "postgresql://owner:pw@postgres:5432/llmgate"
    expected = "postgresql+psycopg://owner:pw@postgres:5432/llmgate"
    assert validate_database_url(raw) == expected
    assert validate_database_url(expected) == expected


@pytest.mark.parametrize(
    ("bad_url", "reason"),
    [
        (None, "LLMGATE_DATABASE_URL"),
        ("", "LLMGATE_DATABASE_URL"),
        ("postgresql://u:s3cr3t-pw@postgres:5432/litellm", "llmgate"),
        ("postgresql://u:s3cr3t-pw@postgres:5432/postgres", "llmgate"),
        ("postgresql://u:s3cr3t-pw@postgres:5432/llmgate_x", "llmgate"),
        ("postgresql://u:s3cr3t-pw@postgres:5432/llmgate?dbname=litellm", "parámetros"),
        ("mysql://u:s3cr3t-pw@postgres:5432/llmgate", "PostgreSQL"),
        ("u:s3cr3t-pw@postgres/llmgate", "LLMGATE_DATABASE_URL"),
    ],
)
def test_validate_database_url_rejects_invalid_and_hides_password(
    bad_url: str | None, reason: str
) -> None:
    with pytest.raises(ValueError, match=reason) as exc_info:
        validate_database_url(bad_url)
    error = exc_info.value
    assert "s3cr3t-pw" not in str(error)
    assert error.__cause__ is None and (error.__context__ is None or error.__suppress_context__), (
        "una excepción encadenada podría mostrar la URL"
    )
