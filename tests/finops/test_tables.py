"""Tests del esquema SQLAlchemy de FinOps (Fase 3 · T1 · Entrega 1 ROJO)."""

import re

import pytest
from sqlalchemy import CheckConstraint, Column, MetaData, Table, Text, UniqueConstraint
from sqlalchemy.dialects import postgresql

from llmgate.finops.adapters.tables import metadata

PG_DIALECT = postgresql.dialect()

ORIGIN_VALUES = {"real", "simulated"}
PROVENANCE_VALUES = {"eval_gate", "experiment", "test_session", "smoke"}
CALL_TYPE_VALUES = {"chat", "embedding", "other"}
PERIOD_VALUES = {"total", "1d", "7d", "30d"}
EVAL_KIND_VALUES = {"eval_gate", "experiment"}
VERDICT_VALUES = {"PASS", "FAIL", "INCONCLUSIVE"}
LLM_STATUS_VALUES = {
    "success",
    "provider_error",
    "budget_exceeded",
    "pii_blocked",
    "invalid_request",
    "client_closed",
    "provider_interrupted",
}
ERROR_CATEGORY_VALUES = {"unavailable", "timeout", "connection", "rate_limited", "other"}
PII_ACTION_VALUES = {"mask", "block", "reject"}

EXPECTED_SCHEMA: dict[str, dict[str, tuple[str, bool]]] = {
    "budgets": {
        "id": ("BIGINT", False),
        "origin": ("TEXT", False),
        "provenance": ("TEXT", True),
        "created_at": ("TIMESTAMP WITH TIME ZONE", False),
        "project": ("TEXT", False),
        "key_alias": ("TEXT", False),
        "max_budget_usd": ("NUMERIC(20, 12)", False),
        "period": ("TEXT", False),
    },
    "eval_runs": {
        "id": ("BIGINT", False),
        "origin": ("TEXT", False),
        "provenance": ("TEXT", True),
        "occurred_at": ("TIMESTAMP WITH TIME ZONE", False),
        "kind": ("TEXT", False),
        "run_number": ("BIGINT", False),
        "verdict": ("TEXT", False),
        "models": ("TEXT[]", False),
        "commit_sha": ("TEXT", False),
        "cases_passed": ("INTEGER", False),
        "cases_total": ("INTEGER", False),
        "cost_usd": ("NUMERIC(20, 12)", True),
        "report_sha256": ("TEXT", True),
        "experiment": ("JSONB", True),
    },
    "llm_events": {
        "id": ("BIGINT", False),
        "origin": ("TEXT", False),
        "provenance": ("TEXT", True),
        "request_id": ("UUID", False),
        "occurred_at": ("TIMESTAMP WITH TIME ZONE", False),
        "project": ("TEXT", False),
        "call_type": ("TEXT", False),
        "model_requested": ("TEXT", False),
        "model_served": ("TEXT", True),
        "status": ("TEXT", False),
        "input_tokens": ("INTEGER", True),
        "output_tokens": ("INTEGER", True),
        "cost_usd": ("NUMERIC(20, 12)", True),
        "latency_ms": ("INTEGER", True),
        "fallback_used": ("BOOLEAN", False),
        "error_category": ("TEXT", True),
    },
    "pii_events": {
        "id": ("BIGINT", False),
        "origin": ("TEXT", False),
        "provenance": ("TEXT", True),
        "request_id": ("UUID", False),
        "occurred_at": ("TIMESTAMP WITH TIME ZONE", False),
        "project": ("TEXT", False),
        "call_type": ("TEXT", False),
        "action": ("TEXT", False),
        "entity_counts": ("JSONB", False),
        "value_hashes": ("TEXT[]", False),
    },
}

FORBIDDEN_COLUMNS = {
    "message",
    "messages",
    "prompt",
    "response",
    "content",
    "error",
    "raw_error",
    "error_message",
    "header",
    "headers",
    "ip",
    "client_ip",
    "user",
    "end_user",
    "metadata",
    "api_key",
    "key",
    "token",
}

EXPECTED_VALUE_CHECKS: list[tuple[str, str, set[str]]] = [
    ("budgets", "origin", ORIGIN_VALUES),
    ("budgets", "provenance", PROVENANCE_VALUES),
    ("budgets", "period", PERIOD_VALUES),
    ("eval_runs", "origin", ORIGIN_VALUES),
    ("eval_runs", "provenance", PROVENANCE_VALUES),
    ("eval_runs", "kind", EVAL_KIND_VALUES),
    ("eval_runs", "verdict", VERDICT_VALUES),
    ("llm_events", "origin", ORIGIN_VALUES),
    ("llm_events", "provenance", PROVENANCE_VALUES),
    ("llm_events", "call_type", CALL_TYPE_VALUES),
    ("llm_events", "status", LLM_STATUS_VALUES),
    ("llm_events", "error_category", ERROR_CATEGORY_VALUES),
    ("pii_events", "origin", ORIGIN_VALUES),
    ("pii_events", "provenance", PROVENANCE_VALUES),
    ("pii_events", "call_type", CALL_TYPE_VALUES),
    ("pii_events", "action", PII_ACTION_VALUES),
]


def _get_table(name: str) -> Table:
    assert name in metadata.tables, f"Falta la tabla '{name}' en metadata"
    return metadata.tables[name]


def _compile_check(constraint: CheckConstraint) -> str:
    return str(
        constraint.sqltext.compile(
            dialect=PG_DIALECT,
            compile_kwargs={"literal_binds": True},
        )
    )


def _assert_closed_schema(table: Table, expected: dict[str, tuple[str, bool]]) -> None:
    actual_names = set(table.columns.keys())
    expected_names = set(expected.keys())
    extra = sorted(actual_names - expected_names)
    missing = sorted(expected_names - actual_names)
    assert not extra, f"{table.name}: columnas extra no permitidas: {extra}"
    assert not missing, f"{table.name}: columnas faltantes: {missing}"
    for col_name, (expected_type, expected_nullable) in expected.items():
        col = table.columns[col_name]
        actual_type = col.type.compile(dialect=PG_DIALECT)
        assert actual_type == expected_type, (
            f"{table.name}.{col_name}: tipo esperado {expected_type}, obtenido {actual_type}"
        )
        assert bool(col.nullable) is expected_nullable, (
            f"{table.name}.{col_name}: nullable esperado {expected_nullable}, "
            f"obtenido {col.nullable}"
        )


def _table_checks(table: Table) -> list[str]:
    return [_compile_check(c) for c in table.constraints if isinstance(c, CheckConstraint)]


def _extract_in_values(table: Table, column_name: str) -> set[str]:
    """Extrae los literales de la restricción CHECK `col IN (...)` compilada para PostgreSQL."""
    pattern = re.compile(rf"\b{re.escape(column_name)}\s+IN\s*\(([^)]+)\)", re.IGNORECASE)
    for sql in _table_checks(table):
        match = pattern.search(sql)
        if match:
            return set(re.findall(r"'([^']+)'", match.group(1)))
    raise AssertionError(f"No se encontró CHECK IN para {table.name}.{column_name}")


def _unique_column_tuples(table: Table) -> set[tuple[str, ...]]:
    uniques: set[tuple[str, ...]] = set()
    for constraint in table.constraints:
        if isinstance(constraint, UniqueConstraint):
            uniques.add(tuple(col.name for col in constraint.columns))
    for index in table.indexes:
        if index.unique:
            uniques.add(tuple(col.name for col in index.columns))
    return uniques


def test_expected_tables_exact_set() -> None:
    assert set(metadata.tables.keys()) == set(EXPECTED_SCHEMA.keys())


@pytest.mark.parametrize("table_name", sorted(EXPECTED_SCHEMA.keys()))
def test_closed_column_schema_matches_exact_spec(table_name: str) -> None:
    table = _get_table(table_name)
    _assert_closed_schema(table, EXPECTED_SCHEMA[table_name])


def test_closed_column_check_detects_extra_column() -> None:
    copy_meta = MetaData()
    extra_table = Table(
        "budgets",
        copy_meta,
        Column("id", Text, nullable=False),
        Column("raw_message", Text, nullable=True),
    )
    with pytest.raises(AssertionError, match="columnas extra"):
        _assert_closed_schema(extra_table, {"id": ("TEXT", False)})


def test_closed_column_check_detects_type_and_nullability_mismatch() -> None:
    copy_meta = MetaData()
    bad_table = Table("budgets", copy_meta, Column("origin", Text, nullable=True))
    with pytest.raises(AssertionError, match="nullable esperado False"):
        _assert_closed_schema(bad_table, {"origin": ("TEXT", False)})

    with pytest.raises(AssertionError, match="tipo esperado BIGINT"):
        _assert_closed_schema(bad_table, {"origin": ("BIGINT", True)})


@pytest.mark.parametrize("table_name", sorted(EXPECTED_SCHEMA.keys()))
def test_id_is_bigint_identity_primary_key(table_name: str) -> None:
    table = _get_table(table_name)
    id_col = table.columns["id"]
    assert id_col.type.compile(dialect=PG_DIALECT) == "BIGINT"
    assert id_col.primary_key is True
    assert id_col.nullable is False
    assert id_col.identity is not None, f"{table_name}.id debe ser identity"


def test_origin_and_fallback_used_have_no_defaults() -> None:
    for table_name in EXPECTED_SCHEMA:
        origin = _get_table(table_name).columns["origin"]
        assert origin.nullable is False
        assert origin.default is None, f"{table_name}.origin no debe tener default en Python"
        assert origin.server_default is None, (
            f"{table_name}.origin no debe tener server_default en PostgreSQL"
        )

    fallback_used = _get_table("llm_events").columns["fallback_used"]
    assert fallback_used.nullable is False
    assert fallback_used.default is None
    assert fallback_used.server_default is None


@pytest.mark.parametrize("table_name", sorted(EXPECTED_SCHEMA.keys()))
def test_all_check_and_unique_constraints_have_explicit_names(table_name: str) -> None:
    table = _get_table(table_name)
    named = [c for c in table.constraints if isinstance(c, (CheckConstraint, UniqueConstraint))]
    assert named, f"{table_name} debe declarar restricciones CHECK/UNIQUE"
    unnamed = [c for c in named if not c.name]
    assert not unnamed, f"{table_name}: restricciones sin nombre explícito: {unnamed}"


@pytest.mark.parametrize(("table_name", "column_name", "expected_values"), EXPECTED_VALUE_CHECKS)
def test_closed_value_lists_match_compiled_pg_checks(
    table_name: str, column_name: str, expected_values: set[str]
) -> None:
    table = _get_table(table_name)
    assert _extract_in_values(table, column_name) == expected_values


def test_domain_check_constraints_compiled_for_pg() -> None:
    budgets_checks = "\n".join(_table_checks(_get_table("budgets")))
    assert re.search(r"\bmax_budget_usd\s*>\s*0\b", budgets_checks)

    eval_checks = "\n".join(_table_checks(_get_table("eval_runs")))
    assert re.search(r"\brun_number\s*>\s*0\b", eval_checks)
    assert "^[0-9a-f]{40}$" in eval_checks
    assert "^[0-9a-f]{64}$" in eval_checks
    assert re.search(r"\bcases_passed\s*>=\s*0\b", eval_checks)
    assert re.search(r"\bcases_passed\s*<=\s*cases_total\b", eval_checks)
    assert re.search(r"\bcost_usd\s*>=\s*0\b", eval_checks)
    assert re.search(
        r"experiment IS NULL OR\s*\(\s*kind\s*=\s*'experiment'\s*AND\s*"
        r"jsonb_typeof\s*\(\s*experiment\s*\)\s*=\s*'object'\s*\)",
        eval_checks,
        re.IGNORECASE,
    )

    llm_checks = "\n".join(_table_checks(_get_table("llm_events")))
    for col in ("input_tokens", "output_tokens", "cost_usd", "latency_ms"):
        assert re.search(rf"\b{col}\s*>=\s*0\b", llm_checks), f"falta CHECK {col} >= 0"
    assert re.search(r"NOT fallback_used OR error_category IS NOT NULL", llm_checks)

    pii_checks = "\n".join(_table_checks(_get_table("pii_events")))
    assert re.search(
        r"jsonb_typeof\s*\(\s*entity_counts\s*\)\s*=\s*'object'",
        pii_checks,
        re.IGNORECASE,
    )


def test_unique_constraints_exact_and_report_sha256_not_unique() -> None:
    assert _unique_column_tuples(_get_table("budgets")) == {("key_alias",)}
    eval_uniques = _unique_column_tuples(_get_table("eval_runs"))
    assert eval_uniques == {("kind", "run_number")}
    assert ("report_sha256",) not in eval_uniques
    assert _unique_column_tuples(_get_table("llm_events")) == {("request_id",)}
    assert _unique_column_tuples(_get_table("pii_events")) == {("request_id",)}


def test_no_forbidden_columns_anywhere() -> None:
    for table_name in EXPECTED_SCHEMA:
        table = _get_table(table_name)
        found = sorted(set(table.columns.keys()) & FORBIDDEN_COLUMNS)
        assert not found, f"{table_name}: columnas prohibidas por privacidad: {found}"


def test_missing_experiment_is_stored_as_sql_null_not_json_null() -> None:
    # Con el `null` de JSON, el CHECK rechazaría todas las filas del Eval Gate.
    column = _get_table("eval_runs").c.experiment
    bind = column.type.bind_processor(postgresql.dialect())
    assert bind is not None
    assert bind(None) is None
