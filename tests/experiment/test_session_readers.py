"""Tests de los lectores PostgreSQL de la sesión de prueba (Fase 3 · T8d)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from llmgate.experiment.adapters.session_readers import (
    PostgresSessionEventReader,
    PostgresSessionPiiReader,
)
from llmgate.experiment.ports import EventReadError

PG_DIALECT = postgresql.dialect()
SINCE = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)


class _FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _FakeConnection:
    def __init__(self, rows: list[tuple[Any, ...]], error: Exception | None = None) -> None:
        self.statements: list[Any] = []
        self._rows = rows
        self._error = error

    def execute(self, statement: Any) -> _FakeResult:
        self.statements.append(statement)
        if self._error is not None:
            raise self._error
        return _FakeResult(self._rows)


class _FakeConnectContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    def __enter__(self) -> _FakeConnection:
        return self._conn

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        del exc_type, exc, tb


class _FakeEngine:
    def __init__(
        self, rows: list[tuple[Any, ...]] | None = None, error: Exception | None = None
    ) -> None:
        self.connection = _FakeConnection(rows or [], error=error)

    def connect(self) -> _FakeConnectContext:
        return _FakeConnectContext(self.connection)


def test_session_event_reader_filters_by_project_provenance_and_since() -> None:
    engine = _FakeEngine(
        rows=[
            (
                "finrag",
                "test_session",
                "simulated",
                "mock-chat",
                "mock-chat",
                "success",
                Decimal("0.001"),
                None,
            )
        ]
    )
    reader = PostgresSessionEventReader(engine)  # type: ignore[arg-type]

    events = reader.fetch_events("finrag", "test_session", SINCE)

    assert len(engine.connection.statements) == 1
    compiled = engine.connection.statements[0].compile(dialect=PG_DIALECT)
    sql = str(compiled)
    params = compiled.params

    assert "llm_events.project" in sql
    assert "llm_events.provenance" in sql
    assert "llm_events.occurred_at >=" in sql
    assert "finrag" in params.values()
    assert "test_session" in params.values()
    assert SINCE in params.values()

    assert "request_id" not in sql
    assert "latency_ms" not in sql
    assert len(events) == 1
    assert events[0].project == "finrag"
    assert events[0].provenance == "test_session"
    assert events[0].origin == "simulated"
    assert events[0].status == "success"
    assert events[0].cost_usd == Decimal("0.001")


def test_session_pii_reader_never_selects_value_hashes() -> None:
    engine = _FakeEngine(rows=[("mask", {"ES_DNI": 1})])
    reader = PostgresSessionPiiReader(engine)  # type: ignore[arg-type]

    events = reader.fetch_pii_events("finrag", "test_session", SINCE)

    assert len(engine.connection.statements) == 1
    compiled = engine.connection.statements[0].compile(dialect=PG_DIALECT)
    sql = str(compiled)
    params = compiled.params

    assert "pii_events.action" in sql
    assert "pii_events.entity_counts" in sql
    assert "value_hashes" not in sql
    assert "request_id" not in sql
    assert "pii_events.project" in sql
    assert "pii_events.provenance" in sql
    assert "pii_events.occurred_at >=" in sql
    assert "finrag" in params.values()
    assert "test_session" in params.values()
    assert SINCE in params.values()

    assert len(events) == 1
    assert events[0].action == "mask"
    assert events[0].entity_counts == {"ES_DNI": 1}


def test_session_readers_wrap_db_errors_without_leaking_details() -> None:
    engine = _FakeEngine(error=RuntimeError("secret password leaked"))
    event_reader = PostgresSessionEventReader(engine)  # type: ignore[arg-type]
    pii_reader = PostgresSessionPiiReader(engine)  # type: ignore[arg-type]

    with pytest.raises(EventReadError) as exc_info:
        event_reader.fetch_events("finrag", "test_session", SINCE)
    assert exc_info.value.code == "db_read_failed"
    assert "secret" not in str(exc_info.value)

    with pytest.raises(EventReadError) as pii_exc_info:
        pii_reader.fetch_pii_events("finrag", "test_session", SINCE)
    assert pii_exc_info.value.code == "db_read_failed"
    assert "secret" not in str(pii_exc_info.value)
