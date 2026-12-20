"""Presupuesto de proyecto validado (dominio puro, Fase 3 · T4).

Stub mínimo para la Entrega 1 (rojo).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from llmgate.finops.domain.attribution import ModelCatalog, Origin

MAX_PROJECT_BUDGET_USD = Decimal("40")
BUDGET_PERIODS: frozenset[str] = frozenset({"total", "1d", "7d", "30d"})


class BudgetRejected(Exception):
    """Presupuesto rechazado. Solo lleva un código fijo, nunca el valor recibido."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ProjectBudget:
    """Presupuesto validado para emitir una clave virtual de proyecto."""

    origin: Origin
    provenance: str | None
    project: str
    key_alias: str
    max_budget_usd: Decimal
    period: str
    models: tuple[str, ...]


def build_project_key_alias(project: str, provenance: str | None) -> str:
    """Construye el alias esperado `<proyecto>` o `<proyecto>--<procedencia>`."""
    return project if provenance is None else f"{project}--{provenance}"


def build_project_budget(
    *,
    project: object,
    provenance: object,
    max_budget_usd: object,
    period: object,
    models: Sequence[object],
    catalog: ModelCatalog,
) -> ProjectBudget:
    """Stub mínimo: devuelve un valor fijo para fallar por aserción en rojo."""
    del project, provenance, max_budget_usd, period, models, catalog
    return ProjectBudget(
        origin="real",
        provenance=None,
        project="invalid",
        key_alias="invalid",
        max_budget_usd=Decimal("0"),
        period="invalid",
        models=(),
    )
