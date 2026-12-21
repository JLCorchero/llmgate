"""Lector PostgreSQL de solo lectura con rol `llmgate_reader` (Fase 3 · T9)."""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Connection, Engine, create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.exc import SQLAlchemyError

from llmgate.finops.adapters.tables import budgets, eval_runs, llm_events, pii_events
from llmgate.readmodels.domain.records import BudgetRecord, EvalRunRecord, LlmRecord, PiiRecord
from llmgate.readmodels.domain.views import ExperimentResult
from llmgate.readmodels.ports import ReadStoreUnavailable

_LLM_COLUMNS = (
    llm_events.c.origin,
    llm_events.c.provenance,
    llm_events.c.occurred_at,
    llm_events.c.project,
    llm_events.c.model_requested,
    llm_events.c.model_served,
    llm_events.c.status,
    llm_events.c.input_tokens,
    llm_events.c.output_tokens,
    llm_events.c.cost_usd,
    llm_events.c.latency_ms,
    llm_events.c.fallback_used,
    llm_events.c.error_category,
)
_BUDGET_COLUMNS = (
    budgets.c.origin,
    budgets.c.provenance,
    budgets.c.project,
    budgets.c.created_at,
    budgets.c.max_budget_usd,
    budgets.c.period,
)
_EVAL_RUN_COLUMNS = (
    eval_runs.c.origin,
    eval_runs.c.provenance,
    eval_runs.c.occurred_at,
    eval_runs.c.kind,
    eval_runs.c.run_number,
    eval_runs.c.verdict,
    eval_runs.c.models,
    eval_runs.c.commit_sha,
    eval_runs.c.cases_passed,
    eval_runs.c.cases_total,
    eval_runs.c.cost_usd,
    eval_runs.c.experiment,
)
_PII_COLUMNS = (
    pii_events.c.origin,
    pii_events.c.provenance,
    pii_events.c.occurred_at,
    pii_events.c.project,
    pii_events.c.action,
    pii_events.c.entity_counts,
)


def build_reader_engine(
    *, host: str, password: str, port: int = 5432, pool_size: int = 1
) -> Engine:
    """Crea un `Engine` mínimo para el rol `llmgate_reader` con parámetros ocultos."""
    url = URL.create(
        drivername="postgresql+psycopg",
        username="llmgate_reader",
        password=password,
        host=host,
        port=port,
        database="llmgate",
    )
    return create_engine(
        url,
        pool_size=pool_size,
        max_overflow=0,
        pool_timeout=3,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
        hide_parameters=True,
    )


class PostgresReadStore:
    """Implementa `ReadStore` leyendo solo la lista blanca explícita de columnas."""

    def __init__(self, engine: Engine, *, _connection: Connection | None = None) -> None:
        self._engine = engine
        self._connection = _connection

    @contextmanager
    def snapshot(self) -> Iterator["PostgresReadStore"]:
        """Abre una transacción `REPEATABLE READ` de solo lectura sobre una única conexión."""
        try:
            with self._engine.connect() as raw_conn:
                ro_conn = raw_conn.execution_options(
                    isolation_level="REPEATABLE READ",
                    postgresql_readonly=True,
                )
                with ro_conn.begin():
                    yield PostgresReadStore(self._engine, _connection=ro_conn)
        except SQLAlchemyError:
            raise ReadStoreUnavailable("database_unavailable") from None

    def _fetch_all(self, statement: Any) -> list[Mapping[str, Any]]:
        if self._connection is None:
            with self.snapshot() as store:
                return store._fetch_all(statement)
        try:
            return list(self._connection.execute(statement).mappings().all())
        except SQLAlchemyError:
            raise ReadStoreUnavailable("database_unavailable") from None

    def llm_events(self) -> Sequence[LlmRecord]:
        """Lee `llm_events` sin `id`, `request_id` ni `call_type`."""
        rows = self._fetch_all(select(*_LLM_COLUMNS))
        return [
            LlmRecord(
                origin=row["origin"],
                provenance=row["provenance"],
                occurred_at=row["occurred_at"],
                project=row["project"],
                model_requested=row["model_requested"],
                model_served=row["model_served"],
                status=row["status"],
                input_tokens=row["input_tokens"],
                output_tokens=row["output_tokens"],
                cost_usd=row["cost_usd"],
                latency_ms=row["latency_ms"],
                fallback_used=row["fallback_used"],
                error_category=row["error_category"],
            )
            for row in rows
        ]

    def budgets(self) -> Sequence[BudgetRecord]:
        """Lee `budgets` sin `id` ni `key_alias`."""
        rows = self._fetch_all(select(*_BUDGET_COLUMNS))
        return [
            BudgetRecord(
                origin=row["origin"],
                provenance=row["provenance"],
                project=row["project"],
                created_at=row["created_at"],
                max_budget_usd=row["max_budget_usd"],
                period=row["period"],
            )
            for row in rows
        ]

    def eval_runs(self) -> Sequence[EvalRunRecord]:
        """Lee `eval_runs` sin `id` ni `report_sha256` y valida `experiment`."""
        rows = self._fetch_all(select(*_EVAL_RUN_COLUMNS))
        records: list[EvalRunRecord] = []
        for row in rows:
            raw_exp = row["experiment"]
            experiment: ExperimentResult | None = None
            if raw_exp is not None:
                try:
                    experiment = ExperimentResult.model_validate(raw_exp)
                except ValidationError:
                    raise ReadStoreUnavailable("database_unavailable") from None
            records.append(
                EvalRunRecord(
                    origin=row["origin"],
                    provenance=row["provenance"],
                    occurred_at=row["occurred_at"],
                    kind=row["kind"],
                    run_number=row["run_number"],
                    verdict=row["verdict"],
                    models=tuple(row["models"]),
                    commit_sha=row["commit_sha"],
                    cases_passed=row["cases_passed"],
                    cases_total=row["cases_total"],
                    cost_usd=row["cost_usd"],
                    experiment=experiment,
                )
            )
        return records

    def pii_events(self) -> Sequence[PiiRecord]:
        """Lee `pii_events` sin `id`, `request_id`, `call_type` ni `value_hashes`."""
        rows = self._fetch_all(select(*_PII_COLUMNS))
        return [
            PiiRecord(
                origin=row["origin"],
                provenance=row["provenance"],
                occurred_at=row["occurred_at"],
                project=row["project"],
                action=row["action"],
                entity_counts=dict(row["entity_counts"]),
            )
            for row in rows
        ]
