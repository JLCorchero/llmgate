"""Ciclo de vida de la API: sin esquema público y pool cerrado al parar (auditoría B, P2)."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from llmgate.api import main
from llmgate.api.app import create_app
from llmgate.readmodels.fakes import InMemoryReadStore


def test_openapi_schema_is_not_served() -> None:
    app = create_app(InMemoryReadStore(), clock=lambda: datetime(2026, 12, 21, tzinfo=UTC))
    with TestClient(app) as client:
        assert client.get("/openapi.json").status_code == 404
    # El contrato se sigue generando desde el código (scripts/contract.py).
    assert "/api/v1/costs" in app.openapi()["paths"]


def test_engine_is_disposed_when_the_app_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Engine:
        disposed = 0

        def dispose(self) -> None:
            _Engine.disposed += 1

    monkeypatch.setenv("LLMGATE_READER_PASSWORD", "sin-uso")
    monkeypatch.setattr(main, "build_reader_engine", lambda **_: _Engine())
    app = main.build_app()
    with TestClient(app):
        assert _Engine.disposed == 0
    assert _Engine.disposed == 1
