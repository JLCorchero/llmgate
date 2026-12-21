"""Cortacircuitos del experimento de ahorro."""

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
        if max_cost_usd < 0:
            raise ValueError("max_cost_usd no puede ser negativo")
        if price_drift_abort <= 0:
            raise ValueError("price_drift_abort debe ser positivo")
        self._max_cost_usd = max_cost_usd
        self._price_drift_abort = price_drift_abort
        self._charged = Decimal("0")
        self._reserved = Decimal("0")
        self._tripped = False
        self._trip_reason: str | None = None
        self._next_serial = 0
        self._open: dict[int, Decimal] = {}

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
        """Reserva `worst_case_usd` si no está cortado y cabe en el tope."""
        if worst_case_usd < 0:
            raise ValueError("worst_case_usd no puede ser negativo")
        if self._tripped:
            return None
        if self._charged + self._reserved + worst_case_usd > self._max_cost_usd:
            return None
        serial = self._next_serial
        self._next_serial += 1
        self._open[serial] = worst_case_usd
        self._reserved += worst_case_usd
        return ExperimentReservation(serial=serial, worst_case_usd=worst_case_usd, _owner=self)

    def settle(self, reservation: ExperimentReservation, actual_cost_usd: Decimal | None) -> None:
        """Libera la reserva y carga el coste real si se conoce, o el peor caso si no."""
        if reservation._owner is not self or reservation.serial not in self._open:
            raise ValueError("reserva desconocida o ya liquidada")
        worst_case = self._open.pop(reservation.serial)
        self._reserved -= worst_case
        if actual_cost_usd is None:
            self._charged += worst_case
            return
        if actual_cost_usd < 0:
            raise ValueError("actual_cost_usd no puede ser negativo")
        self._charged += actual_cost_usd
        if worst_case > 0 and actual_cost_usd > self._price_drift_abort * worst_case:
            self.trip("price_drift")

    def trip(self, reason: str) -> None:
        """Dispara el cortacircuitos manteniendo el primer motivo registrado."""
        if not self._tripped:
            self._tripped = True
            self._trip_reason = reason
