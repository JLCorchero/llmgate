"""Arranque de la API de solo lectura sobre PostgreSQL (Fase 3 · T10)."""

from datetime import UTC, datetime

from fastapi import FastAPI

from llmgate.api.app import create_app
from llmgate.readmodels.fakes import InMemoryReadStore


def build_app() -> FastAPI:
    """Stub mínimo para Entrega 1 (ROJO): la implementación real se añade en Entrega 2."""
    return create_app(InMemoryReadStore(), clock=lambda: datetime.now(UTC))
