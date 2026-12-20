"""Evento PII normalizado desde lista blanca (dominio puro, Fase 3 · T3a.1).

Solo entran las claves admitidas. Cualquier valor fuera de contrato provoca un rechazo con
código fijo (`EventRejected`), sin eco del valor recibido.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from llmgate.finops.domain.attribution import Origin, attribute
from llmgate.finops.domain.event import (
    CALL_TYPES,
    EventRejected,
    _closed,
    _request_id,
    _utc_instant,
)

PII_ENTITIES: frozenset[str] = frozenset(
    {"ES_DNI", "ES_NIE", "ES_IBAN", "ES_CIF", "ES_PHONE", "EMAIL_ADDRESS"}
)
PII_ACTIONS: frozenset[str] = frozenset({"mask", "block", "reject"})
VALID_ORIGINS: frozenset[str] = frozenset({"real", "simulated"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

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

    def __post_init__(self) -> None:
        # Evita compartir el diccionario recibido con el código llamante.
        object.__setattr__(self, "entity_counts", dict(self.entity_counts))


def build_pii_event(raw: Mapping[str, object], *, origin: Origin) -> PiiEvent:
    """Construye un `PiiEvent` validado desde una lista blanca de claves."""
    if any(key not in ALLOWED_KEYS for key in raw):
        raise EventRejected("unknown_field")
    if any(key not in raw for key in REQUIRED_KEYS):
        raise EventRejected("missing_field")

    if not isinstance(origin, str) or origin not in VALID_ORIGINS:
        raise EventRejected("invalid_value")

    attribution = attribute(raw.get("key_alias"))
    return PiiEvent(
        origin=origin,
        provenance=attribution.provenance,
        request_id=_request_id(raw["request_id"]),
        occurred_at=_utc_instant(raw["occurred_at"]),
        project=attribution.project,
        call_type=_closed(raw["call_type"], CALL_TYPES),  # type: ignore[arg-type]
        action=_closed(raw["action"], PII_ACTIONS),  # type: ignore[arg-type]
        entity_counts=_entity_counts(raw["entity_counts"]),
        value_hashes=_value_hashes(raw["value_hashes"]),
    )


def _entity_counts(value: object) -> dict[str, int]:
    if not isinstance(value, Mapping):
        raise EventRejected("invalid_value")
    copied: dict[str, int] = {}
    for entity, count in value.items():
        if (
            not isinstance(entity, str)
            or entity not in PII_ENTITIES
            or isinstance(count, bool)
            or not isinstance(count, int)
            or count < 1
        ):
            raise EventRejected("invalid_value")
        copied[entity] = count
    return copied


def _value_hashes(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise EventRejected("invalid_value")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or _SHA256_RE.fullmatch(item) is None:
            raise EventRejected("invalid_value")
        result.append(item)
    return tuple(result)
