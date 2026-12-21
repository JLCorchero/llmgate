"""Tests de `PostgresExperimentEventReader` con engine falso y SQL compilado (Fase 3 · T8b)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.dialects import postgresql

from llmgate.experiment.adapters.event_reader import PostgresExperimentEventReader

PG_DIALECT = postgresql.dialect()
SINCE = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)


class _FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def __iter__(self):
        return iter(self._rows)


class _FakeConnection:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.statements: list[Any] = []
        self._rows = rows

    def execute(self, statement: Any) -> _FakeResult:
        self.statements.append(statement)
        return _FakeResult(self._rows)


class _FakeConnectContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    def __enter__(self) -> _FakeConnection:
        return self._conn

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        del exc_type, exc, tb


class _FakeEngine:
    def __init__(self, rows: list[tuple[Any, ...]] | None = None) -> None:
        self.connection = _FakeConnection(rows or [])

    def connect(self) -> _FakeConnectContext:
        return _FakeConnectContext(self.connection)

    def begin(self) -> _FakeConnectContext:
        return _FakeConnectContext(self.connection)


def test_event_reader_filters_by_project_provenance_since_and_minimal_columns() -> None:
    engine = _FakeEngine(
        rows=[
            ("ministral-14b-2512", "ministral-14b-2512", Decimal("0.001"), None),
        ]
    )
    reader = PostgresExperimentEventReader(engine)  # type: ignore[arg-type]

    events = reader.fetch_events(SINCE)

    assert len(engine.connection.statements) == 1
    compiled = engine.connection.statements[0].compile(dialect=PG_DIALECT)
    sql = str(compiled)
    params = compiled.params

    # Solo columnas necesarias, sin SELECT *.
    assert "model_requested" in sql
    assert "model_served" in sql
    assert "cost_usd" in sql
    assert "error_category" in sql
    assert "request_id" not in sql
    assert "latency_ms" not in sql

    # Filtros por proyecto, procedencia y fecha.
    assert "llm_events.project" in sql
    assert "llm_events.provenance" in sql
    assert "llm_events.occurred_at >=" in sql
    assert "llmgate" in params.values()
    assert "experiment" in params.values()
    assert SINCE in params.values()

    assert len(events) == 1
    assert events[0].model_requested == "ministral-14b-2512"
    assert events[0].model_served == "ministral-14b-2512"
    assert events[0].cost_usd == Decimal("0.001")
    assert events[0].error_category is None


def test_event_reader_handles_internal_error_category_without_breaking() -> None:
    engine = _FakeEngine(
        rows=[
            ("ministral-14b-2512", None, Decimal("0"), "pii_blocked"),
        ]
    )
    reader = PostgresExperimentEventReader(engine)  # type: ignore[arg-type]

    events = reader.fetch_events(SINCE)

    assert len(events) == 1
    # Una categoría interna que no está en `ErrorCategory` de las vistas no rompe la lectura.
    assert events[0].error_category in {None, "other"}
