"""Fuentes de datos del servidor MCP (Fase 4 · T2, ADR-005): PostgreSQL lector o export."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

from llmgate.readmodels.application.export import build_export
from llmgate.readmodels.domain.views import PanelExport
from llmgate.readmodels.ports import ReadStore

MAX_EXPORT_BYTES = 5 * 1024 * 1024


class InvalidExport(Exception):
    """Export ilegible, demasiado grande o fuera del contrato. Nunca lleva la ruta."""


def load_export_file(path: Path, *, max_bytes: int = MAX_EXPORT_BYTES) -> PanelExport:
    """Lee y valida un export del panel ya generado."""
    try:
        if path.stat().st_size > max_bytes:
            raise InvalidExport("invalid_export")
        raw = path.read_bytes()
        if len(raw) > max_bytes:
            raise InvalidExport("invalid_export")
        return PanelExport.model_validate_json(raw)
    except InvalidExport:
        raise
    except (OSError, ValidationError, ValueError):
        raise InvalidExport("invalid_export") from None


def build_mcp_engine(*, host: str, password: str, port: int = 5432) -> Engine:
    """Motor del rol `llmgate_reader` sin pool: no retiene conexiones entre llamadas."""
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
        poolclass=NullPool,
        connect_args={"connect_timeout": 2},
        hide_parameters=True,
    )


def postgres_loader(
    store: ReadStore, *, clock: Callable[[], datetime]
) -> Callable[[], PanelExport]:
    """Cada llamada construye las secciones en una instantánea de solo lectura del almacén."""

    def _load() -> PanelExport:
        with store.snapshot() as snap:
            return build_export(snap, now=clock())

    return _load
