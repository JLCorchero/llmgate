"""Adaptador PostgreSQL para escritura idempotente de eventos FinOps (Fase 3 · T3a.1)."""

from dataclasses import asdict

from sqlalchemy import Engine, create_engine
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import URL
from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError

from llmgate.finops.adapters.tables import llm_events, pii_events
from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent
from llmgate.finops.ports import StoreRejected, StoreUnavailable


class PostgresEventStore:
    """Inserción idempotente (`ON CONFLICT (request_id) DO NOTHING`) sobre PostgreSQL."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, event: LlmEvent | PiiEvent) -> None:
        """Persiste un evento en una transacción propia sin encadenar errores de SQLAlchemy."""
        if isinstance(event, LlmEvent):
            table = llm_events
            values = asdict(event)
        elif isinstance(event, PiiEvent):
            table = pii_events
            values = {**asdict(event), "value_hashes": list(event.value_hashes)}
        else:
            raise StoreRejected("store_rejected")

        stmt = insert(table).values(**values).on_conflict_do_nothing(index_elements=["request_id"])
        try:
            with self._engine.begin() as connection:
                connection.execute(stmt)
        except (IntegrityError, DataError):
            raise StoreRejected("store_rejected") from None
        except SQLAlchemyError:
            raise StoreUnavailable("store_unavailable") from None


def build_engine(*, host: str, password: str, port: int = 5432) -> Engine:
    """Crea un `Engine` mínimo para el rol `llmgate_writer` con parámetros ocultos."""
    url = URL.create(
        drivername="postgresql+psycopg",
        username="llmgate_writer",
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
