"""Cortacircuitos del experimento de ahorro (stub Entrega 1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class ExperimentReservation:
    """Reserva abierta del peor caso; solo la emite el `ExperimentBreaker` que la creó."""

    serial: int
    worst_case_usd: Decimal
    _owner: object = field(repr=False, compare=False)


class ExperimentBreaker:
    """Reserva peor caso y liquida coste real (o peor caso si es desconocido)."""

    def __init__(self, max_cost_usd: Decimal, price_drift_abort: Decimal) -> None:
        self._max_cost_usd = max_cost_usd
        self._price_drift_abort = price_drift_abort
        self._charged = Decimal("0")
        self._reserved = Decimal("0")
        self._tripped = False
        self._trip_reason: str | None = None

    @property
    def charged_usd(self) -> Decimal:
        return self._charged

    @property
    def reserved_usd(self) -> Decimal:
        return self._reserved

    @property
    def tripped(self) -> bool:
        return self._tripped

    @property
    def trip_reason(self) -> str | None:
        return self._trip_reason

    def reserve(self, worst_case_usd: Decimal) -> ExperimentReservation | None:
        """Stub: nunca reserva."""
        del worst_case_usd
        return None

    def settle(self, reservation: ExperimentReservation, actual_cost_usd: Decimal | None) -> None:
        """Stub: no liquida."""
        del reservation, actual_cost_usd

    def trip(self, reason: str) -> None:
        """Stub: no dispara."""
        del reason
