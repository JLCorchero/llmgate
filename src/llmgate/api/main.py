"""Arranque de la API de solo lectura sobre PostgreSQL (Fase 3 · T10)."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI

from llmgate.api.app import create_app
from llmgate.readmodels.adapters.postgres_read import PostgresReadStore, build_reader_engine

_API_POOL_SIZE = 4


def build_app() -> FastAPI:
    """Construye la aplicación conectada al rol de solo lectura `llmgate_reader`."""
    password = os.environ.get("LLMGATE_READER_PASSWORD", "")
    if not password:
        raise RuntimeError("missing_reader_password")
    host = os.environ.get("LLMGATE_DB_HOST", "postgres")
    port = int(os.environ.get("LLMGATE_DB_PORT", "5432"))
    engine = build_reader_engine(
        host=host,
        password=password,
        port=port,
        pool_size=_API_POOL_SIZE,
    )
    store = PostgresReadStore(engine)
    app = create_app(store, clock=lambda: datetime.now(UTC))

    @asynccontextmanager
    async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        # Cierra las conexiones del pool al parar uvicorn.
        engine.dispose()

    app.router.lifespan_context = _lifespan
    return app
