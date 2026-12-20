"""Correlación pura de avisos por petición (Fase 3 · T3a.1).

Stub mínimo para Entrega 1 (ROJO): no correlaciona ni emite eventos todavía.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

GRACE = timedelta(seconds=1)
DEFAULT_MAX_ACTIVE = 10_000
DEFAULT_TTL = timedelta(minutes=15)


@dataclass(frozen=True)
class FinalNotice:
    """Datos del aviso final de una petición (`success` o `post_call_failure`)."""

    status: str
    ended_at: datetime
    model_served: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: Decimal | float | int | None = None
    category: str | None = None


class RequestTracker:
    """Stub de seguimiento de peticiones en vuelo."""

    def __init__(
        self,
        *,
        max_active: int = DEFAULT_MAX_ACTIVE,
        ttl: timedelta = DEFAULT_TTL,
        grace: timedelta = GRACE,
    ) -> None:
        self._max_active = max_active
        self._ttl = ttl
        self._grace = grace
        self.lost_count = 0

    def start(
        self,
        request_id: UUID,
        *,
        model_requested: str,
        call_type: str,
        key_alias: str | None,
        now: datetime,
    ) -> None:
        """Registra el inicio de una petición."""
        del request_id, model_requested, call_type, key_alias, now

    def note_failure(
        self,
        request_id: UUID,
        *,
        category: str | None,
        cost_usd: Decimal | float | int | None,
        now: datetime,
    ) -> None:
        """Anota el fallo de una petición conocida."""
        del request_id, category, cost_usd, now

    def note_fallback(self, request_id: UUID) -> None:
        """Marca que una petición ha pasado por fallback."""
        del request_id

    def finish(
        self,
        request_id: UUID,
        *,
        outcome: FinalNotice,
        now: datetime,
    ) -> None:
        """Registra el aviso final de una petición."""
        del request_id, outcome, now

    def is_active(self, request_id: UUID) -> bool:
        """Indica si el identificador fue creado mediante `start` y sigue activo."""
        del request_id
        return False

    def finish_untracked(
        self,
        request_id: UUID,
        *,
        key_alias: str | None,
        model_requested: str,
        call_type: str,
        outcome: FinalNotice,
        now: datetime,
    ) -> None:
        """Registra un rechazo previo a `start` (por ejemplo, 422)."""
        del request_id, key_alias, model_requested, call_type, outcome, now

    def ready(self, now: datetime, *, force: bool = False) -> list[dict[str, object]]:
        """Devuelve y olvida los eventos listos para `build_event`."""
        del now, force
        return []
