"""Evento LLM normalizado desde lista blanca (dominio puro, Fase 3 · T2).

STUB de la Entrega 1: las constantes son definitivas; `build_event` devuelve un evento
con tipos correctos pero valores equivocados a propósito.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from llmgate.finops.domain.attribution import ModelCatalog, Origin

CALL_TYPES: frozenset[str] = frozenset({"chat", "embedding"})
STATUSES: frozenset[str] = frozenset(
    {
        "success",
        "provider_error",
        "budget_exceeded",
        "pii_blocked",
        "invalid_request",
        "client_closed",
        "provider_interrupted",
    }
)
ERROR_CATEGORIES: frozenset[str] = frozenset(
    {"unavailable", "timeout", "connection", "rate_limited", "other"}
)


class EventRejected(Exception):
    """Evento rechazado. Solo lleva un código fijo; nunca el nombre ni el valor recibidos."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class LlmEvent:
    """Campos de `llm_events` sin `id`."""

    origin: Origin
    provenance: str | None
    request_id: UUID
    occurred_at: datetime
    project: str
    call_type: str
    model_requested: str
    model_served: str | None
    status: str
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: Decimal | None
    latency_ms: int | None
    fallback_used: bool
    error_category: str | None


def build_event(raw: Mapping[str, object], catalog: ModelCatalog) -> LlmEvent:
    """Construye el evento desde una lista blanca de claves (STUB)."""
    return LlmEvent(
        origin="real",
        provenance=None,
        request_id=UUID(int=0),
        occurred_at=datetime(1970, 1, 1, tzinfo=UTC),
        project="llmgate",
        call_type="embedding",
        model_requested="",
        model_served=None,
        status="provider_error",
        input_tokens=0,
        output_tokens=0,
        cost_usd=Decimal("0"),
        latency_ms=0,
        fallback_used=False,
        error_category="other",
    )
