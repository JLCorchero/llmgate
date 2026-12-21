"""Tests del lector PostgreSQL `PostgresReadStore` (Fase 3 · T9 · ROJO).

La base falsa guarda filas completas, también con valores que no deben salir, y devuelve solo las
columnas que pide cada consulta, como haría PostgreSQL.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.exc import OperationalError

from llmgate.readmodels.adapters.export_json import serialize_export
from llmgate.readmodels.adapters.postgres_read import PostgresReadStore, build_reader_engine
from llmgate.readmodels.application.export import build_export
from llmgate.readmodels.ports import ReadStoreUnavailable

NOW = datetime(2026, 12, 20, 19, 0, tzinfo=UTC)
COMMON = {"id": 987654321, "origin": "real", "provenance": "test_session"}
SEEDED_ID = UUID("33333333-4444-5555-6666-777777777777")
SEEDED = ("987654321", "ALIAS-SEMBRADO", "HASH-SEMBRADO", "SHA-SEMBRADO", str(SEEDED_ID))

ROWS: dict[str, dict[str, Any]] = {
    "llm_events": {
        **COMMON,
        "request_id": SEEDED_ID,
        "occurred_at": NOW,
        "project": "finrag",
        "call_type": "chat",
        "model_requested": "modelo-a",
        "model_served": "modelo-b",
        "status": "success",
        "input_tokens": 10,
        "output_tokens": 5,
        "cost_usd": Decimal("0.001"),
        "latency_ms": 120,
        "fallback_used": True,
        "error_category": "unavailable",
    },
    "budgets": {
        **COMMON,
        "created_at": NOW,
        "project": "finrag",
        "key_alias": "ALIAS-SEMBRADO",
        "max_budget_usd": Decimal("0.05"),
        "period": "total",
    },
    "eval_runs": {
        **COMMON,
        "provenance": "experiment",
        "occurred_at": NOW,
        "kind": "experiment",
        "run_number": 7,
        "verdict": "FAIL",
        "models": ["modelo-a", "modelo-b"],
        "commit_sha": "a" * 40,
        "cases_passed": 34,
        "cases_total": 40,
        "cost_usd": Decimal("0.5"),
        "report_sha256": "SHA-SEMBRADO",
        "experiment": None,
    },
    "pii_events": {
        **COMMON,
        "request_id": SEEDED_ID,
        "occurred_at": NOW,
        "project": "finrag",
        "call_type": "chat",
        "action": "mask",
        "entity_counts": {"ES_DNI": 1},
        "value_hashes": ["HASH-SEMBRADO"],
    },
}
NOT_READ = {
    "llm_events": {"id", "request_id", "call_type"},
    "budgets": {"id", "key_alias"},
    "eval_runs": {"id", "report_sha256"},
    "pii_events": {"id", "request_id", "call_type", "value_hashes"},
}


def _model_result(model: str) -> dict[str, Any]:
    return {
        "model": model,
        "cases_passed": 34,
        "cases_total": 40,
        "case_rate_low": 0.7,
        "case_rate_high": 0.93,
        "responses_correct": 104,
        "responses_total": 120,
        "attempts": 120,
        "relaunched": 0,
        "known_cost_usd": "0.25",
        "unknown_costs": [],
        "cost_per_case_usd": "0.006",
        "cost_per_solved_case_usd": "0.007",
    }


EXPERIMENT = {
    "origin": "real",
    "occurred_at": "2026-12-20T19:00:00Z",
    "commit_sha": "a" * 40,
    "verdict": "FAIL",
    "small": _model_result("modelo-a"),
    "reference": _model_result("modelo-b"),
    "savings_ratio": 0.0,
}


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def mappings(self) -> "_FakeResult":
        return self

    def all(self) -> list[dict[str, Any]]:
        return self._rows


class _FakeEngine:
    """Motor y conexión a la vez. `fail_on` es `connect` o `execute`."""

    def __init__(
        self, *, experiment: object = None, fail_on: str = "", error: Exception | None = None
    ) -> None:
        self.rows = {name: dict(row) for name, row in ROWS.items()}
        self.rows["eval_runs"]["experiment"] = experiment
        self.selected: dict[str, set[str]] = {}
        self.options: list[dict[str, object]] = []
        self.connections = 0
        self._fail_on = fail_on
        self._error = error

    def _step(self, name: str) -> None:
        if self._error is not None and self._fail_on == name:
            raise self._error

    def connect(self) -> "_FakeEngine":
        self._step("connect")
        self.connections += 1
        return self

    def begin(self) -> "_FakeEngine":
        return self

    def __enter__(self) -> "_FakeEngine":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execution_options(self, **options: object) -> "_FakeEngine":
        self.options.append(options)
        return self

    def execute(self, statement: Any) -> _FakeResult:
        self._step("execute")
        (table,) = statement.get_final_froms()
        columns = [column.name for column in statement.selected_columns]
        self.selected[table.name] = set(columns)
        return _FakeResult([{name: self.rows[table.name][name] for name in columns}])


def _store(engine: _FakeEngine) -> PostgresReadStore:
    return PostgresReadStore(engine)  # type: ignore[arg-type]


def test_build_reader_engine_uses_reader_role_and_limits() -> None:
    engine = build_reader_engine(host="postgres", password="dummy-reader-value", port=5432)  # noqa: S106
    try:
        assert engine.url.drivername == "postgresql+psycopg"
        assert engine.url.username == "llmgate_reader"
        assert engine.url.database == "llmgate"
        assert engine.pool.size() == 1
        assert engine.pool._max_overflow == 0
        assert engine.hide_parameters is True
    finally:
        engine.dispose()


def test_reader_engine_pool_fits_the_role_limit_and_fails_fast() -> None:
    # El rol admite 5 conexiones: la API usa 4 y deja una para el export.
    engine = build_reader_engine(host="postgres", password="dummy-reader-value", pool_size=4)  # noqa: S106
    try:
        assert (engine.pool.size(), engine.pool._max_overflow) == (4, 0)
        assert 0 < engine.pool._timeout <= 5
        assert engine.pool._pre_ping is True
    finally:
        engine.dispose()


def test_reads_exactly_the_allowed_columns_in_one_read_only_snapshot() -> None:
    engine = _FakeEngine()
    with _store(engine).snapshot() as store:
        build_export(store, now=NOW)

    # Una columna nueva en la tabla no entra sola: la lista es cerrada.
    assert engine.selected == {name: set(row) - NOT_READ[name] for name, row in ROWS.items()}
    assert engine.connections == 1
    assert {"isolation_level": "REPEATABLE READ", "postgresql_readonly": True} in engine.options


def test_rows_become_records_with_their_values() -> None:
    with _store(_FakeEngine(experiment=EXPERIMENT)).snapshot() as store:
        (event,) = store.llm_events()
        (budget,) = store.budgets()
        (run,) = store.eval_runs()
        (pii,) = store.pii_events()

    assert (event.model_requested, event.model_served) == ("modelo-a", "modelo-b")
    assert (event.cost_usd, event.fallback_used) == (Decimal("0.001"), True)
    assert (budget.max_budget_usd, budget.period) == (Decimal("0.05"), "total")
    assert run.models == ("modelo-a", "modelo-b")
    assert run.experiment is not None
    assert run.experiment.small.known_cost_usd == Decimal("0.25")
    assert pii.entity_counts == {"ES_DNI": 1}


def test_seeded_private_values_never_reach_the_export() -> None:
    with _store(_FakeEngine(experiment=EXPERIMENT)).snapshot() as store:
        text = serialize_export(build_export(store, now=NOW))

    assert "modelo-b" in text
    assert "ES_DNI" in text
    assert [value for value in SEEDED if value in text] == []


def test_stored_experiment_outside_the_contract_is_not_published() -> None:
    engine = _FakeEngine(experiment={**EXPERIMENT, "texto": "VALOR-SEMBRADO"})
    with pytest.raises(ReadStoreUnavailable) as exc, _store(engine).snapshot() as store:
        store.eval_runs()
    assert "VALOR-SEMBRADO" not in str(exc.value)
    assert exc.value.__cause__ is None
    assert exc.value.__suppress_context__


@pytest.mark.parametrize("step", ["connect", "execute"])
def test_database_errors_become_unavailable_without_the_original(step: str) -> None:
    seeded = "detalle interno 12345678Z"
    error = OperationalError("SELECT 1", {"v": seeded}, Exception(seeded))
    engine = _FakeEngine(fail_on=step, error=error)

    with pytest.raises(ReadStoreUnavailable) as exc, _store(engine).snapshot() as store:
        store.llm_events()

    assert seeded not in str(exc.value)
    assert exc.value.__cause__ is None
    assert exc.value.__suppress_context__
