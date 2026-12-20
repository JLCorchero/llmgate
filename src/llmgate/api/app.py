"""API de solo lectura. T7 fija rutas y formas; T10 añade la base real y los errores."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from fastapi import FastAPI

from llmgate.api.schemas import DEFAULT_LIMIT, ErrorResponse, Health, Limit, Offset
from llmgate.readmodels.application import sections
from llmgate.readmodels.domain.views import (
    SCHEMA_VERSION,
    BudgetsSection,
    CostsSection,
    EvalRunsSection,
    FallbacksSection,
    PiiSection,
)
from llmgate.readmodels.ports import ReadStore

ERRORS: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorResponse, "description": "Parámetro no válido"},
    503: {"model": ErrorResponse, "description": "Base de datos no disponible"},
}


def create_app(store: ReadStore, *, clock: Callable[[], datetime]) -> FastAPI:
    """Crea la aplicación sobre un almacén de lectura."""
    app = FastAPI(title="LLMGate", version=SCHEMA_VERSION, docs_url=None, redoc_url=None)

    @app.get("/health", operation_id="health")
    def health() -> Health:
        return Health(status="ok")

    @app.get("/api/v1/costs", operation_id="costs", responses=ERRORS)
    def costs(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> CostsSection:
        return sections.costs(store, limit=limit, offset=offset)

    @app.get("/api/v1/budgets", operation_id="budgets", responses=ERRORS)
    def budgets(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> BudgetsSection:
        return sections.budgets(store, now=clock(), limit=limit, offset=offset)

    @app.get("/api/v1/fallbacks", operation_id="fallbacks", responses=ERRORS)
    def fallbacks(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> FallbacksSection:
        return sections.fallbacks(store, limit=limit, offset=offset)

    @app.get("/api/v1/eval-runs", operation_id="eval_runs", responses=ERRORS)
    def eval_runs(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> EvalRunsSection:
        return sections.eval_runs(store, limit=limit, offset=offset)

    @app.get("/api/v1/pii", operation_id="pii", responses=ERRORS)
    def pii(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> PiiSection:
        return sections.pii(store, limit=limit, offset=offset)

    return app
