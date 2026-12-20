"""Lector PostgreSQL de eventos del experimento en `llm_events` (stub Entrega 1)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Engine

from llmgate.experiment.ports import ExperimentEvent


class PostgresExperimentEventReader:
    """Lee eventos `project='llmgate' AND provenance='experiment'` desde `since`."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def fetch_events(self, since: datetime) -> list[ExperimentEvent]:
        """Stub: devuelve lista vacía."""
        del since
        return []
