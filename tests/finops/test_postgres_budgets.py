"""Tests del adaptador `PostgresBudgetRegistry` (Fase 3 · T4 · Entrega 1 ROJO)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DataError, IntegrityError, OperationalError

from llmgate.finops.adapters.postgres_budgets import PostgresBudgetRegistry
from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.finops.ports import StoreRejected, StoreUnavailable

PG_DIALECT = postgresql.dialect()
CREATED_AT = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
SEEDED_DNI = "12345678Z"


def _budget() -> ProjectBudget:
    return ProjectBudget(
        origin="simulated",
        provenance="test_session",
        project="campaignpilot",
        key_alias="campaignpilot--test_session",
        max_budget_usd=Decimal("0.05"),
        period="7d",
        models=("mock-primary", "mock-secondary"),
    )


class FakeConnection:
    def __init__(self, error: Exception | None = None) -> None:
        self.statements: list[object] = []
        self._error = error

    def execute(self, statement: object) -> None:
        self.statements.append(statement)
        if self._error is not None:
            raise self._error


class FakeBegin:
    def __init__(self, connection: FakeConnection) -> None:
        self._connection = connection

    def __enter__(self) -> FakeConnection:
        return self._connection

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        del exc_type, exc, tb


class FakeEngine:
    def __init__(self, error: Exception | None = None) -> None:
        self.connection = FakeConnection(error=error)
        self.transactions = 0

    def begin(self) -> FakeBegin:
        self.transactions += 1
        return FakeBegin(self.connection)


def test_register_compiles_upsert_on_key_alias_for_all_fields() -> None:
    engine = FakeEngine()
    registry = PostgresBudgetRegistry(engine)  # type: ignore[arg-type]
    budget = _budget()

    registry.register(budget, CREATED_AT)

    assert engine.transactions == 1
    assert len(engine.connection.statements) == 1
    compiled = engine.connection.statements[0].compile(dialect=PG_DIALECT)  # type: ignore[attr-defined]
    sql = str(compiled)
    assert "INSERT INTO budgets" in sql
    assert "ON CONFLICT (key_alias) DO UPDATE SET" in sql
    for col in ("origin", "provenance", "created_at", "project", "max_budget_usd", "period"):
        assert f"{col} = excluded.{col}" in sql

    assert compiled.params == {
        "origin": "simulated",
        "provenance": "test_session",
        "created_at": CREATED_AT,
        "project": "campaignpilot",
        "key_alias": "campaignpilot--test_session",
        "max_budget_usd": Decimal("0.05"),
        "period": "7d",
    }


@pytest.mark.parametrize(
    ("db_error", "expected"),
    [
        (IntegrityError("stmt", {"v": SEEDED_DNI}, Exception(SEEDED_DNI)), StoreRejected),
        (DataError("stmt", {"v": "texto libre"}, Exception("texto libre")), StoreRejected),
        (
            OperationalError("stmt", {"v": SEEDED_DNI}, Exception("connection refused")),
            StoreUnavailable,
        ),
    ],
)
def test_sqlalchemy_errors_are_translated_without_chaining_or_echo(
    db_error: Exception, expected: type[Exception]
) -> None:
    engine = FakeEngine(error=db_error)
    registry = PostgresBudgetRegistry(engine)  # type: ignore[arg-type]

    with pytest.raises(expected) as info:
        registry.register(_budget(), CREATED_AT)

    error = info.value
    assert error.__cause__ is None
    assert error.__context__ is None or error.__suppress_context__
    assert SEEDED_DNI not in str(error)
    assert "texto libre" not in str(error)
