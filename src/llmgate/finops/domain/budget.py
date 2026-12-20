"""Estado del presupuesto y resumen de costes (dominio puro, Fase 3 · T2)."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from llmgate.finops.domain.event import LlmEvent

WARNING_RATIO = Decimal("0.80")

BudgetStatus = Literal["ok", "warning", "exceeded"]


@dataclass(frozen=True)
class CostSummary:
    """Suma de costes conocidos y número de eventos con coste desconocido (nulo)."""

    known_usd: Decimal
    unknown_count: int


def budget_status(spent: Decimal, limit: Decimal) -> BudgetStatus:
    """Estado del presupuesto frente a su límite.

    `exceeded` si el gasto alcanza el límite (LiteLLM corta en ese punto), `warning` si llega
    al 80 % y `ok` en otro caso. Un límite no positivo o un gasto negativo o no finito lanzan
    `ValueError`.
    """
    if not spent.is_finite() or spent < 0:
        raise ValueError("el gasto debe ser un número finito y no negativo")
    if not limit.is_finite() or limit <= 0:
        raise ValueError("el límite debe ser un número finito y positivo")
    if spent >= limit:
        return "exceeded"
    if spent >= limit * WARNING_RATIO:
        return "warning"
    return "ok"


def summarize_costs(events: Iterable[LlmEvent]) -> CostSummary:
    """Suma los costes conocidos y cuenta aparte los nulos.

    Rechaza mezclar orígenes `real` y `simulated`, también cuando los costes son nulos.
    """
    items = list(events)
    if len({event.origin for event in items}) > 1:
        raise ValueError("no se pueden sumar eventos de orígenes distintos")
    known = [event.cost_usd for event in items if event.cost_usd is not None]
    return CostSummary(
        known_usd=sum(known, Decimal("0")),
        unknown_count=len(items) - len(known),
    )
