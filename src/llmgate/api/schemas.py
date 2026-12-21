"""Contrato HTTP de la API (Fase 3 · T7). Ruta protegida.

Las secciones salen de `readmodels/domain/views.py`; aquí solo se añade lo propio de HTTP.
"""

from typing import Annotated, Literal

from fastapi import Query

from llmgate.readmodels.domain.views import View

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_OFFSET = 1_000_000

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
Offset = Annotated[int, Query(ge=0, le=MAX_OFFSET)]


class ErrorBody(View):
    """Código cerrado, sin mensaje ni detalle interno."""

    code: Literal["invalid_parameter", "not_found", "method_not_allowed", "unavailable", "internal"]


class ErrorResponse(View):
    """Respuesta de error de cualquier ruta."""

    error: ErrorBody


class Health(View):
    """La API responde. No comprueba la base."""

    status: Literal["ok"]
