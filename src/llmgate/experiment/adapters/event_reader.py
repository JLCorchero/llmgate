"""Lector PostgreSQL de eventos del experimento en `llm_events`."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import cast

from sqlalchemy import Engine, and_, select

from llmgate.experiment.ports import (
    EXPERIMENT_PROJECT,
    EXPERIMENT_PROVENANCE,
    EventReadError,
    ExperimentEvent,
)
from llmgate.finops.adapters.tables import llm_events
from llmgate.readmodels.domain.views import ErrorCategory

_KNOWN_ERROR_CATEGORIES: frozenset[str] = frozenset(
    {"unavailable", "timeout", "connection", "rate_limited", "other"}
)


def _normalize_error_category(raw: object) -> ErrorCategory | None:
    if raw is None:
        return None
    if isinstance(raw, str) and raw in _KNOWN_ERROR_CATEGORIES:
        return cast(ErrorCategory, raw)
    return "other"


class PostgresExperimentEventReader:
    """Lee eventos `project='llmgate' AND provenance='experiment'` desde `since`."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def fetch_events(self, since: datetime) -> list[ExperimentEvent]:
        """Consulta las columnas mínimas de `llm_events` para conciliar la ejecución."""
        stmt = select(
            llm_events.c.model_requested,
            llm_events.c.model_served,
            llm_events.c.cost_usd,
            llm_events.c.error_category,
        ).where(
            and_(
                llm_events.c.project == EXPERIMENT_PROJECT,
                llm_events.c.provenance == EXPERIMENT_PROVENANCE,
                llm_events.c.occurred_at >= since,
            )
        )
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(stmt).all()
        except Exception:
            raise EventReadError("db_read_failed") from None

        events: list[ExperimentEvent] = []
        for model_requested, model_served, cost_usd, error_category in rows:
            cost: Decimal | None = None
            if cost_usd is not None:
                cost = cost_usd if isinstance(cost_usd, Decimal) else Decimal(str(cost_usd))
            events.append(
                ExperimentEvent(
                    model_requested=str(model_requested),
                    model_served=str(model_served) if model_served is not None else None,
                    cost_usd=cost,
                    error_category=_normalize_error_category(error_category),
                )
            )
        return events
