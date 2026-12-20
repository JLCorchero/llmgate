"""Adaptador PostgreSQL para escritura idempotente de eventos FinOps (Fase 3 · T3a.1).

Stub mínimo para Entrega 1 (ROJO): no inserta ni configura el engine todavía.
"""

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL

from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent


class PostgresEventStore:
    """Stub de almacén PostgreSQL."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, event: LlmEvent | PiiEvent) -> None:
        """Stub de inserción idempotente."""
        del event


def build_engine(*, host: str, password: str, port: int = 5432) -> Engine:
    """Stub de construcción de engine SQLAlchemy."""
    url = URL.create(
        drivername="postgresql+psycopg",
        username="stub_user",
        password=password,
        host=host,
        port=port,
        database="stub_db",
    )
    return create_engine(url, pool_size=5, max_overflow=10, hide_parameters=False)
