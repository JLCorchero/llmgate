"""Evento PII normalizado desde lista blanca (dominio puro, Fase 3 · T3a.1).

Stub mínimo para Entrega 1 (ROJO): no valida ni filtra todavía.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from llmgate.finops.domain.attribution import Origin

PII_ENTITIES: frozenset[str] = frozenset(
    {"ES_DNI", "ES_NIE", "ES_IBAN", "ES_CIF", "ES_PHONE", "EMAIL_ADDRESS"}
)
PII_ACTIONS: frozenset[str] = frozenset({"mask", "block", "reject"})

ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "request_id",
        "occurred_at",
        "key_alias",
        "call_type",
        "action",
        "entity_counts",
        "value_hashes",
    }
)
REQUIRED_KEYS: frozenset[str] = frozenset(
    {"request_id", "occurred_at", "call_type", "action", "entity_counts", "value_hashes"}
)


@dataclass(frozen=True)
class PiiEvent:
    """Campos de `pii_events` sin `id`."""

    origin: Origin
    provenance: str | None
    request_id: UUID
    occurred_at: datetime
    project: str
    call_type: str
    action: str
    entity_counts: dict[str, int]
    value_hashes: tuple[str, ...]


def build_pii_event(raw: Mapping[str, object], *, origin: Origin) -> PiiEvent:
    """Stub de construcción de evento PII."""
    del raw
    return PiiEvent(
        origin=origin,
        provenance=None,
        request_id=UUID(int=0),
        occurred_at=datetime(2000, 1, 1, tzinfo=UTC),
        project="unassigned",
        call_type="chat",
        action="mask",
        entity_counts={},
        value_hashes=(),
    )
