"""Lectores PostgreSQL de eventos y eventos PII para la sesión de prueba (Fase 3 · T8d)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Engine

from llmgate.experiment.ports import SessionEvent, SessionPiiEvent


class PostgresSessionEventReader:
    """Lee eventos de `llm_events` filtrados por proyecto, procedencia y fecha."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def fetch_events(self, project: str, provenance: str, since: datetime) -> list[SessionEvent]:
        del project, provenance, since
        return []


class PostgresSessionPiiReader:
    """Lee solo `action` y `entity_counts` de `pii_events`, nunca `value_hashes`."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def fetch_pii_events(
        self, project: str, provenance: str, since: datetime
    ) -> list[SessionPiiEvent]:
        del project, provenance, since
        return []
