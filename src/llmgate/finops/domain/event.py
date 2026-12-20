"""Evento LLM normalizado desde lista blanca (dominio puro, Fase 3 · T2).

Solo entran las claves admitidas. Los valores no válidos quedan nulos (coste, tokens, latencia)
o provocan un rechazo con código fijo, sin eco del valor recibido.
"""

from collections.abc import Container, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from llmgate.finops.domain.attribution import ModelCatalog, Origin, attribute

CALL_TYPES: frozenset[str] = frozenset({"chat", "embedding", "other"})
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

ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "request_id",
        "occurred_at",
        "key_alias",
        "call_type",
        "model_requested",
        "model_served",
        "status",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "latency_ms",
        "fallback_used",
        "error_category",
    }
)
REQUIRED_KEYS: frozenset[str] = frozenset(
    {"request_id", "occurred_at", "call_type", "model_requested", "status", "fallback_used"}
)
MAX_INT4 = 2147483647
# NUMERIC(20, 12) de la columna: a partir de 1e8 no cabe.
COST_LIMIT = Decimal("100000000")
COST_QUANTUM = Decimal("1e-12")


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
    """Construye el evento desde una lista blanca de claves.

    Orden de comprobación: claves desconocidas, claves obligatorias ausentes y, por último,
    valores. El origen sale del modelo servido si lo hay y, si no, del pedido.
    """
    if any(key not in ALLOWED_KEYS for key in raw):
        raise EventRejected("unknown_field")
    if any(key not in raw for key in REQUIRED_KEYS):
        raise EventRejected("missing_field")

    model_requested = raw["model_requested"]
    model_served = raw.get("model_served")
    origin_model = model_requested if model_served is None else model_served
    attribution = attribute(raw.get("key_alias"))
    fallback_used = _boolean(raw["fallback_used"])
    error_category = _closed(raw.get("error_category"), ERROR_CATEGORIES, nullable=True)
    if fallback_used and error_category is None:
        raise EventRejected("invalid_value")

    return LlmEvent(
        origin=catalog.origin_of(origin_model),
        provenance=attribution.provenance,
        request_id=_request_id(raw["request_id"]),
        occurred_at=_utc_instant(raw["occurred_at"]),
        project=attribution.project,
        call_type=_closed(raw["call_type"], CALL_TYPES),
        model_requested=catalog.safe_name(model_requested),
        model_served=None if model_served is None else catalog.safe_name(model_served),
        status=_closed(raw["status"], STATUSES),
        input_tokens=_bounded_int(raw.get("input_tokens")),
        output_tokens=_bounded_int(raw.get("output_tokens")),
        cost_usd=_cost(raw.get("cost_usd")),
        latency_ms=_bounded_int(raw.get("latency_ms")),
        fallback_used=fallback_used,
        error_category=error_category,
    )


def _request_id(value: object) -> UUID:
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    raise EventRejected("invalid_value")


def _utc_instant(value: object) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise EventRejected("invalid_value")
    try:
        return value.astimezone(UTC)
    except OverflowError:
        raise EventRejected("invalid_value") from None


def _boolean(value: object) -> bool:
    if isinstance(value, bool):
        return value
    raise EventRejected("invalid_value")


def _closed(value: object, allowed: Container[str], *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if isinstance(value, str) and value in allowed:
        return value
    raise EventRejected("invalid_value")


def _bounded_int(value: object) -> int | None:
    """Entero entre 0 y el máximo de int4; cualquier otra cosa es nula."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 <= value <= MAX_INT4 else None


def _cost(value: object) -> Decimal | None:
    """Coste en USD redondeado a 12 decimales. Nulo (nunca 0) si no es un número finito no negativo
    que quepa en la columna. Un 0 real sigue siendo 0."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    amount = Decimal(str(value)) if isinstance(value, float) else Decimal(value)
    if not amount.is_finite() or amount < 0 or amount >= COST_LIMIT:
        return None
    rounded = amount.quantize(COST_QUANTUM)
    return rounded if rounded < COST_LIMIT else None
