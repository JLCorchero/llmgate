"""Escritor PostgreSQL transaccional e idempotente para `eval_runs` (Fase 3 · T9)."""

from collections.abc import Sequence

from sqlalchemy import Engine

from llmgate.readmodels.application.import_runs import ImportRunRow, ImportSummary


class PostgresEvalRunWriter:
    """Stub de Entrega 1 (ROJO): inserta un lote en `eval_runs` en una sola transacción."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save_batch(self, rows: Sequence[ImportRunRow]) -> ImportSummary:
        """Stub de Entrega 1 (ROJO)."""
        del rows
        return ImportSummary(inserted=0, already_imported=0)
