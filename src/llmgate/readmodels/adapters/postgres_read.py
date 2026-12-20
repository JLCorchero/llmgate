"""Lector PostgreSQL de solo lectura con rol `llmgate_reader` (Fase 3 · T9)."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL

from llmgate.readmodels.domain.records import BudgetRecord, EvalRunRecord, LlmRecord, PiiRecord


def build_reader_engine(*, host: str, password: str, port: int = 5432) -> Engine:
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
        pool_size=1,
        max_overflow=0,
        connect_args={"connect_timeout": 2},
        hide_parameters=True,
    )


class PostgresReadStore:
    """Stub de Entrega 1 (ROJO): implementa `ReadStore` con columnas explícitas."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def snapshot(self) -> Iterator["PostgresReadStore"]:
        """Stub de Entrega 1 (ROJO): abre una transacción `REPEATABLE READ` de solo lectura."""
        yield self

    def llm_events(self) -> Sequence[LlmRecord]:
        """Stub de Entrega 1 (ROJO)."""
        return []

    def budgets(self) -> Sequence[BudgetRecord]:
        """Stub de Entrega 1 (ROJO)."""
        return []

    def eval_runs(self) -> Sequence[EvalRunRecord]:
        """Stub de Entrega 1 (ROJO)."""
        return []

    def pii_events(self) -> Sequence[PiiRecord]:
        """Stub de Entrega 1 (ROJO)."""
        return []
