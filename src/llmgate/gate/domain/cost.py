"""CostBreaker secuencial y fail-closed del Eval Gate (dominio puro).

Sin E/S ni estado global: el caso de uso crea un breaker por ejecución del canary.

Garantías (con `float` y sin margen de tolerancia):
- (a) `reserve` nunca deja `charged_usd + reserved_usd > max_cost_usd`.
- (b) Si todos los costes reales son `<= worst` o `None`, `charged + reserved <= max` siempre.
- (c) Si una liquidación supera el tope, el breaker queda disparado (`cost_cap_exceeded`)
  y ningún `reserve` posterior prospera.
- (d) El exceso sobre el tope está acotado por `actual - worst` de cada liquidación.
  `settle` nunca recorta el coste real: `charged_usd` refleja el gasto, aunque supere el tope.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class CostConfig:
    """Parámetros del gate ya cargados desde `policies/gate.yaml`."""

    max_cost_usd: float
    input_usd_per_token: float
    output_usd_per_token: float
    bytes_per_token: int
    overhead_tokens_per_message: int
    overhead_tokens_per_schema: int
    safety_factor: float
    drift_abort: float

    def __post_init__(self) -> None:
        positive = (
            "max_cost_usd",
            "input_usd_per_token",
            "output_usd_per_token",
            "bytes_per_token",
            "overhead_tokens_per_message",
            "overhead_tokens_per_schema",
        )
        for name in positive:
            if not getattr(self, name) > 0:
                raise ValueError(f"{name} debe ser positivo")
        if not self.safety_factor >= 1:
            raise ValueError("safety_factor debe ser >= 1")
        if not self.drift_abort > 1:
            raise ValueError("drift_abort debe ser > 1")


@dataclass(frozen=True)
class CallEstimate:
    """Estimación del peor caso de una llamada."""

    input_tokens: int
    max_tokens: int
    worst_case_usd: float


@dataclass(frozen=True)
class Reservation:
    """Reserva abierta del peor caso; solo la emite el `CostBreaker` que la creó."""

    serial: int
    worst_case_usd: float
    _owner: object = field(repr=False, compare=False)


def estimate_call(
    config: CostConfig,
    messages: Sequence[str],
    has_schema: bool,
    max_tokens: int,
) -> CallEstimate:
    """Calcula la cota conservadora de entrada y el peor caso en USD.

    La cota usa `ceil(bytes_utf8 / bytes_per_token)` por mensaje, nunca `chars / 4`.
    """
    if max_tokens <= 0:
        raise ValueError("max_tokens debe ser positivo")
    if not messages:
        raise ValueError("una llamada necesita al menos un mensaje")
    message_tokens = sum(
        math.ceil(len(message.encode("utf-8")) / config.bytes_per_token) for message in messages
    )
    input_tokens = (
        message_tokens
        + config.overhead_tokens_per_message * len(messages)
        + (config.overhead_tokens_per_schema if has_schema else 0)
    )
    worst = (
        input_tokens * config.input_usd_per_token + max_tokens * config.output_usd_per_token
    ) * config.safety_factor
    return CallEstimate(input_tokens=input_tokens, max_tokens=max_tokens, worst_case_usd=worst)


class CostBreaker:
    """Acumula cargos y reservas; nunca supera `max_cost_usd`."""

    def __init__(self, config: CostConfig) -> None:
        self._config = config
        self._charged = 0.0
        self._open: dict[int, float] = {}  # serial -> peor caso reservado
        self._next_serial = 0
        self._tripped = False
        self._trip_reason: str | None = None

    @property
    def charged_usd(self) -> float:
        return self._charged

    @property
    def reserved_usd(self) -> float:
        # Suma en orden de inserción: `reserve` usa la misma expresión que la invariante.
        return float(sum(self._open.values()))

    @property
    def tripped(self) -> bool:
        return self._tripped

    @property
    def trip_reason(self) -> str | None:
        return self._trip_reason

    def reserve(self, estimate: CallEstimate) -> Reservation | None:
        """Reserva el peor caso si cabe bajo el tope; si no, devuelve `None` sin cambiar estado."""
        if self._tripped:
            return None
        worst = estimate.worst_case_usd
        if self._charged + (self.reserved_usd + worst) > self._config.max_cost_usd:
            return None
        serial = self._next_serial
        self._next_serial += 1
        self._open[serial] = worst
        return Reservation(serial=serial, worst_case_usd=worst, _owner=self)

    def settle(self, reservation: Reservation, actual_cost_usd: float | None) -> None:
        """Liquida una reserva con el coste real (o el peor caso si `None`).

        Reconciliación conservadora: se carga `max(actual, peor_caso)` completo, sin recortar.
        Si el coste real supera `drift_abort` veces el peor caso, dispara `price_drift`.
        Si tras cargar `charged + reserved` supera el tope, dispara `cost_cap_exceeded`.
        """
        if reservation._owner is not self or reservation.serial not in self._open:
            raise ValueError("reserva ajena o ya liquidada")
        if actual_cost_usd is not None and not actual_cost_usd >= 0:
            raise ValueError("el coste real no puede ser negativo ni NaN")

        worst = self._open.pop(reservation.serial)
        if actual_cost_usd is None:
            charge = worst
        else:
            charge = max(actual_cost_usd, worst)
            if actual_cost_usd > self._config.drift_abort * worst:
                self._trip("price_drift")
        self._charged += charge
        if self._charged + self.reserved_usd > self._config.max_cost_usd:
            self._trip("cost_cap_exceeded")

    def trip(self, reason: str) -> None:
        """Dispara el breaker: no se admiten más reservas. Conserva el primer motivo."""
        self._trip(reason)

    def _trip(self, reason: str) -> None:
        if not self._tripped:
            self._tripped = True
            self._trip_reason = reason
