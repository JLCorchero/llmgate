"""Adaptador PostgreSQL con engine falso y SQL compilado (Fase 3 · T3a.1 · ROJO)."""

from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DataError, IntegrityError, OperationalError

from llmgate.finops.adapters import postgres_store
from llmgate.finops.adapters.postgres_store import PostgresEventStore, build_engine
from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent
from llmgate.finops.ports import StoreRejected, StoreUnavailable

PG_DIALECT = postgresql.dialect()
REQUEST_ID = UUID("3f2a9c1e-7b4d-4e8a-9c2f-1a2b3c4d5e6f")
OCCURRED = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def _llm_event() -> LlmEvent:
    return LlmEvent(
        origin="simulated",
        provenance="smoke",
        request_id=REQUEST_ID,
        occurred_at=OCCURRED,
        project="finrag",
        call_type="chat",
        model_requested="mock-primary",
        model_served="mock-primary",
        status="success",
        input_tokens=10,
        output_tokens=5,
        cost_usd=Decimal("0.001"),
        latency_ms=100,
        fallback_used=False,
        error_category=None,
    )


def _pii_event() -> PiiEvent:
    return PiiEvent(
        origin="simulated",
        provenance="smoke",
        request_id=REQUEST_ID,
        occurred_at=OCCURRED,
        project="finrag",
        call_type="other",
        action="reject",
        entity_counts={"ES_DNI": 1},
        value_hashes=("a" * 64,),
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


def test_build_engine_uses_writer_role_limits_and_hides_parameters() -> None:
    engine = build_engine(host="postgres", password="dummy-value", port=5433)  # noqa: S106
    try:
        assert engine.url.drivername == "postgresql+psycopg"
        assert engine.url.username == "llmgate_writer"
        assert engine.url.database == "llmgate"
        assert engine.url.host == "postgres"
        assert engine.url.port == 5433
        assert engine.pool.size() == 1
        assert engine.pool._max_overflow == 0
        assert engine.hide_parameters is True
    finally:
        engine.dispose()


def test_build_engine_limits_connection_time_and_hides_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_create_engine(url: object, **kwargs: object) -> object:
        captured.update(kwargs, url=url)
        return object()

    monkeypatch.setattr(postgres_store, "create_engine", fake_create_engine)
    build_engine(host="postgres", password="dummy-value")  # noqa: S106

    assert captured.get("connect_args") == {"connect_timeout": 2}
    assert "dummy-value" not in repr(captured)


def test_saved_values_match_the_event() -> None:
    engine = FakeEngine()
    store = PostgresEventStore(engine)  # type: ignore[arg-type]
    store.save(_llm_event())
    store.save(_pii_event())

    assert len(engine.connection.statements) == 2
    llm, pii = (
        statement.compile(dialect=PG_DIALECT).params  # type: ignore[attr-defined]
        for statement in engine.connection.statements
    )
    assert llm == asdict(_llm_event())
    assert pii == {**asdict(_pii_event()), "value_hashes": ["a" * 64]}


def test_save_llm_event_compiles_on_conflict_do_nothing_in_one_transaction() -> None:
    engine = FakeEngine()
    store = PostgresEventStore(engine)  # type: ignore[arg-type]
    store.save(_llm_event())

    assert engine.transactions == 1
    assert len(engine.connection.statements) == 1
    sql = str(engine.connection.statements[0].compile(dialect=PG_DIALECT))  # type: ignore[attr-defined]
    assert "INSERT INTO llm_events" in sql
    assert "ON CONFLICT (request_id) DO NOTHING" in sql


def test_save_pii_event_compiles_on_conflict_do_nothing_in_one_transaction() -> None:
    engine = FakeEngine()
    store = PostgresEventStore(engine)  # type: ignore[arg-type]
    store.save(_pii_event())

    assert engine.transactions == 1
    assert len(engine.connection.statements) == 1
    sql = str(engine.connection.statements[0].compile(dialect=PG_DIALECT))  # type: ignore[attr-defined]
    assert "INSERT INTO pii_events" in sql
    assert "ON CONFLICT (request_id) DO NOTHING" in sql


@pytest.mark.parametrize(
    ("db_error", "expected"),
    [
        (IntegrityError("stmt", {"v": "12345678Z"}, Exception("12345678Z")), StoreRejected),
        (DataError("stmt", {"v": "hola soy texto libre"}, Exception("hola")), StoreRejected),
        (
            OperationalError("stmt", {"v": "12345678Z"}, Exception("connection refused")),
            StoreUnavailable,
        ),
    ],
)
def test_sqlalchemy_errors_are_translated_without_chaining_or_echo(
    db_error: Exception, expected: type[Exception]
) -> None:
    engine = FakeEngine(error=db_error)
    store = PostgresEventStore(engine)  # type: ignore[arg-type]

    with pytest.raises(expected) as info:
        store.save(_llm_event())

    error = info.value
    assert error.__cause__ is None
    assert error.__context__ is None or error.__suppress_context__
    assert "12345678Z" not in str(error)
    assert "hola soy texto libre" not in str(error)
