"""Lectores PostgreSQL de eventos y eventos PII para la sesión de prueba (Fase 3 · T8d)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Engine, and_, select

from llmgate.experiment.adapters.event_reader import _normalize_error_category
from llmgate.experiment.ports import EventReadError, SessionEvent, SessionPiiEvent
from llmgate.finops.adapters.tables import llm_events, pii_events


def _to_decimal_or_none(raw: object) -> Decimal | None:
    if raw is None:
        return None
    return raw if isinstance(raw, Decimal) else Decimal(str(raw))


class PostgresSessionEventReader:
    """Lee eventos de `llm_events` filtrados por proyecto, procedencia y fecha."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def fetch_events(self, project: str, provenance: str, since: datetime) -> list[SessionEvent]:
        """Consulta las columnas mínimas de `llm_events` sin `request_id` ni `latency_ms`."""
        stmt = select(
            llm_events.c.project,
            llm_events.c.provenance,
            llm_events.c.origin,
            llm_events.c.model_requested,
            llm_events.c.model_served,
            llm_events.c.status,
            llm_events.c.cost_usd,
            llm_events.c.error_category,
        ).where(
            and_(
                llm_events.c.project == project,
                llm_events.c.provenance == provenance,
                llm_events.c.occurred_at >= since,
            )
        )
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(stmt).all()
        except Exception:
            raise EventReadError("db_read_failed") from None

        return [
            SessionEvent(
                project=str(row_project),
                provenance=str(row_prov) if row_prov is not None else None,
                origin=str(row_origin),
                model_requested=str(model_requested),
                model_served=str(model_served) if model_served is not None else None,
                status=str(status),
                cost_usd=_to_decimal_or_none(cost_usd),
                error_category=_normalize_error_category(error_category),
            )
            for (
                row_project,
                row_prov,
                row_origin,
                model_requested,
                model_served,
                status,
                cost_usd,
                error_category,
            ) in rows
        ]


class PostgresSessionPiiReader:
    """Lee solo `action` y `entity_counts` de `pii_events`, nunca `value_hashes`."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def fetch_pii_events(
        self, project: str, provenance: str, since: datetime
    ) -> list[SessionPiiEvent]:
        """Consulta únicamente `action` y `entity_counts` para el proyecto y procedencia."""
        stmt = select(
            pii_events.c.action,
            pii_events.c.entity_counts,
        ).where(
            and_(
                pii_events.c.project == project,
                pii_events.c.provenance == provenance,
                pii_events.c.occurred_at >= since,
            )
        )
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(stmt).all()
        except Exception:
            raise EventReadError("db_read_failed") from None

        events: list[SessionPiiEvent] = []
        for action, entity_counts in rows:
            counts = (
                {str(k): int(v) for k, v in entity_counts.items()}
                if isinstance(entity_counts, dict)
                else {}
            )
            events.append(SessionPiiEvent(action=str(action), entity_counts=counts))
        return events
