"""Correlación pura de avisos por petición (Fase 3 · T3a.1).

Une los avisos de una misma petición sin suponer orden tras `start` y produce una única
fila en bruto lista para `build_event`.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

GRACE = timedelta(seconds=1)
DEFAULT_MAX_ACTIVE = 10_000
DEFAULT_TTL = timedelta(minutes=15)

_ZERO_COST_STATUSES = frozenset({"budget_exceeded", "pii_blocked", "invalid_request"})
_INTERRUPTION_STATUSES = frozenset({"client_closed", "provider_interrupted"})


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


@dataclass
class _RequestState:
    request_id: UUID
    model_requested: str
    call_type: str
    key_alias: str | None
    started_at: datetime | None
    first_failure_category: str | None = None
    last_failure_cost: Decimal | float | int | None = None
    fallback_noted: bool = False
    outcome: FinalNotice | None = None
    finished_at: datetime | None = None


class RequestTracker:
    """Seguimiento en memoria de peticiones en vuelo y finalizadas en espera de `GRACE`.

    No lleva bloqueo propio: debe usarse desde un único hilo.
    """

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
        self._active: dict[UUID, _RequestState] = {}
        self._pending: dict[UUID, _RequestState] = {}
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
        """Registra el inicio; si se alcanza `max_active`, expulsa la activa más antigua."""
        if request_id in self._active or request_id in self._pending:
            return
        if len(self._active) >= self._max_active:
            oldest_id = next(iter(self._active))
            del self._active[oldest_id]
            self.lost_count += 1
        self._active[request_id] = _RequestState(
            request_id=request_id,
            model_requested=model_requested,
            call_type=call_type,
            key_alias=key_alias,
            started_at=now,
        )

    def note_failure(
        self,
        request_id: UUID,
        *,
        category: str | None,
        cost_usd: Decimal | float | int | None,
        now: datetime,
    ) -> None:
        """Anota el fallo de una petición conocida (activa o en espera de `GRACE`)."""
        del now
        state = self._active.get(request_id) or self._pending.get(request_id)
        if state is None:
            return
        if state.first_failure_category is None and category is not None:
            state.first_failure_category = category
        if _is_positive_cost(cost_usd):
            state.last_failure_cost = cost_usd

    def note_fallback(self, request_id: UUID) -> None:
        """Marca que una petición conocida ha pasado por fallback."""
        state = self._active.get(request_id) or self._pending.get(request_id)
        if state is None:
            return
        state.fallback_noted = True

    def finish(
        self,
        request_id: UUID,
        *,
        outcome: FinalNotice,
        now: datetime,
    ) -> None:
        """Registra el primer aviso final de una petición iniciada con `start`."""
        state = self._active.pop(request_id, None)
        if state is None:
            # Ignora identificadores desconocidos, ya finalizados o ya emitidos.
            return
        state.outcome = outcome
        state.finished_at = now
        self._enqueue_pending(state)

    def is_active(self, request_id: UUID) -> bool:
        """Indica si el identificador fue creado mediante `start` y sigue activo."""
        return request_id in self._active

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
        if request_id in self._pending or request_id in self._active:
            return
        state = _RequestState(
            request_id=request_id,
            model_requested=model_requested,
            call_type=call_type,
            key_alias=key_alias,
            started_at=None,
            outcome=outcome,
            finished_at=now,
        )
        self._enqueue_pending(state)

    def ready(self, now: datetime, *, force: bool = False) -> list[dict[str, object]]:
        """Caduca peticiones activas sin finalizar y devuelve las listas para `build_event`."""
        expired = [
            rid for rid, state in self._active.items() if now - state.started_at >= self._ttl
        ]
        for rid in expired:
            del self._active[rid]
            self.lost_count += 1

        emitted_ids: list[UUID] = []
        rows: list[dict[str, object]] = []
        for rid, state in self._pending.items():
            if state.finished_at is None or state.outcome is None:
                continue
            if force or (now - state.finished_at >= self._grace):
                emitted_ids.append(rid)
                rows.append(_build_raw(state, state.outcome))

        for rid in emitted_ids:
            del self._pending[rid]
        return rows

    def _enqueue_pending(self, state: _RequestState) -> None:
        if len(self._pending) >= self._max_active:
            # Las finalizadas pendientes no expulsan a otras: se descarta la nueva.
            self.lost_count += 1
            return
        self._pending[state.request_id] = state


def _is_positive_cost(value: Decimal | float | int | None) -> bool:
    if value is None or isinstance(value, bool):
        return False
    if not isinstance(value, (int, float, Decimal)):
        return False
    amount = Decimal(str(value)) if isinstance(value, float) else Decimal(value)
    return amount.is_finite() and amount > 0


def _build_raw(state: _RequestState, outcome: FinalNotice) -> dict[str, object]:
    status = outcome.status
    fallback_used = state.fallback_noted or (
        outcome.model_served is not None and outcome.model_served != state.model_requested
    )

    if status == "provider_error":
        model_served: str | None = None
    else:
        model_served = outcome.model_served

    if fallback_used:
        error_category: str | None = state.first_failure_category or outcome.category or "other"
    elif status in _INTERRUPTION_STATUSES or status == "provider_error":
        error_category = state.first_failure_category or outcome.category
    else:
        error_category = None

    if status in _ZERO_COST_STATUSES:
        cost_usd: Decimal | float | int | None = Decimal("0")
    elif status == "provider_error":
        cost_usd = None
    elif status == "provider_interrupted" and outcome.cost_usd is None:
        cost_usd = state.last_failure_cost
    else:
        cost_usd = outcome.cost_usd

    latency_ms: int | None = None
    if state.started_at is not None:
        delta = outcome.ended_at - state.started_at
        ms = (delta.days * 86_400 + delta.seconds) * 1_000 + delta.microseconds // 1_000
        if ms >= 0:
            latency_ms = ms

    return {
        "request_id": state.request_id,
        "occurred_at": outcome.ended_at,
        "key_alias": state.key_alias,
        "call_type": state.call_type,
        "model_requested": state.model_requested,
        "model_served": model_served,
        "status": status,
        "input_tokens": outcome.input_tokens,
        "output_tokens": outcome.output_tokens,
        "cost_usd": cost_usd,
        "latency_ms": latency_ms,
        "fallback_used": fallback_used,
        "error_category": error_category,
    }
