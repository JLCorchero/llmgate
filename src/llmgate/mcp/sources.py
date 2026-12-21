"""Fuentes de datos del servidor MCP (Fase 4, ADR-005): PostgreSQL lector o export. Stub de T1."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine

from llmgate.readmodels.adapters.postgres_read import build_reader_engine
from llmgate.readmodels.application.export import build_export
from llmgate.readmodels.domain.views import PanelExport
from llmgate.readmodels.ports import ReadStore

MAX_EXPORT_BYTES = 5 * 1024 * 1024


class InvalidExport(Exception):
    """Export ilegible, demasiado grande o fuera del contrato. Nunca lleva la ruta."""


def load_export_file(path: Path, *, max_bytes: int = MAX_EXPORT_BYTES) -> PanelExport:
    """Lee y valida un export del panel ya generado."""
    return PanelExport.model_validate_json(path.read_bytes())


def build_mcp_engine(*, host: str, password: str, port: int = 5432) -> Engine:
    """Motor del rol `llmgate_reader` sin pool: no retiene conexiones entre llamadas."""
    return build_reader_engine(host=host, password=password, port=port)


def postgres_loader(
    store: ReadStore, *, clock: Callable[[], datetime]
) -> Callable[[], PanelExport]:
    """Cada llamada construye las secciones en una instantánea de solo lectura del almacén."""
    return lambda: build_export(store, now=clock())
