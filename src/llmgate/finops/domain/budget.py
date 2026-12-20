"""Estado del presupuesto y resumen de costes (dominio puro, Fase 3 · T2).

STUB de la Entrega 1: `budget_status` y `summarize_costs` devuelven valores equivocados.
"""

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
    """`exceeded` si gasto >= límite; `warning` si gasto >= 80 %; si no `ok` (STUB)."""
    return "ok"


def summarize_costs(events: Iterable[LlmEvent]) -> CostSummary:
    """Suma costes conocidos; mezclar `real` y `simulated` lanza ValueError (STUB)."""
    return CostSummary(known_usd=Decimal("0"), unknown_count=0)
