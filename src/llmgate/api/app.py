"""API de solo lectura sobre un `ReadStore` (Fase 3 · T7, T10)."""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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
from llmgate.readmodels.ports import ReadStore, ReadStoreUnavailable

logger = logging.getLogger(__name__)

ERRORS: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorResponse, "description": "Parámetro no válido"},
    503: {"model": ErrorResponse, "description": "Base de datos no disponible"},
}

_HTTP_ERROR_CODES = {
    404: "not_found",
    405: "method_not_allowed",
}


def _error_response(
    status_code: int, code: str, *, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code}},
        headers=headers,
    )


def _in_snapshot[T](store: ReadStore, action: Callable[[ReadStore], T]) -> T:
    """Ejecuta la lectura completa de una petición dentro de una única foto."""
    with store.snapshot() as snap:
        return action(snap)


class _InternalErrorMiddleware:
    """Captura excepciones no previstas sin relanzarlas ni registrar su detalle."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = False

        async def _send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self._app(scope, receive, _send)
        except Exception as exc:
            logger.error("internal %s", type(exc).__name__)
            if not started:
                await _error_response(500, "internal")(scope, receive, send)


def _register_error_handlers(app: FastAPI) -> None:
    """Registra los manejadores cerrados para 422, 404, 405 y 503."""

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
        return _error_response(422, "invalid_parameter")

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_ERROR_CODES.get(exc.status_code, "internal")
        return _error_response(exc.status_code, code, headers=exc.headers)

    @app.exception_handler(ReadStoreUnavailable)
    async def _unavailable(_: Request, exc: ReadStoreUnavailable) -> JSONResponse:
        logger.error("unavailable %s", type(exc).__name__)
        return _error_response(503, "unavailable")


def create_app(store: ReadStore, *, clock: Callable[[], datetime]) -> FastAPI:
    """Crea la aplicación sobre un almacén de lectura."""
    app = FastAPI(
        title="LLMGate",
        version=SCHEMA_VERSION,
        docs_url=None,
        redoc_url=None,
        # El contrato se publica en `contracts/openapi.json`; la API no sirve su esquema.
        openapi_url=None,
        redirect_slashes=False,
    )
    app.add_middleware(_InternalErrorMiddleware)
    _register_error_handlers(app)

    @app.get("/health", operation_id="health")
    def health() -> Health:
        return Health(status="ok")

    @app.get("/api/v1/costs", operation_id="costs", responses=ERRORS)
    def costs(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> CostsSection:
        return _in_snapshot(store, lambda snap: sections.costs(snap, limit=limit, offset=offset))

    @app.get("/api/v1/budgets", operation_id="budgets", responses=ERRORS)
    def budgets(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> BudgetsSection:
        now = clock()
        return _in_snapshot(
            store, lambda snap: sections.budgets(snap, now=now, limit=limit, offset=offset)
        )

    @app.get("/api/v1/fallbacks", operation_id="fallbacks", responses=ERRORS)
    def fallbacks(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> FallbacksSection:
        return _in_snapshot(
            store, lambda snap: sections.fallbacks(snap, limit=limit, offset=offset)
        )

    @app.get("/api/v1/eval-runs", operation_id="eval_runs", responses=ERRORS)
    def eval_runs(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> EvalRunsSection:
        return _in_snapshot(
            store, lambda snap: sections.eval_runs(snap, limit=limit, offset=offset)
        )

    @app.get("/api/v1/pii", operation_id="pii", responses=ERRORS)
    def pii(limit: Limit = DEFAULT_LIMIT, offset: Offset = 0) -> PiiSection:
        return _in_snapshot(store, lambda snap: sections.pii(snap, limit=limit, offset=offset))

    return app
