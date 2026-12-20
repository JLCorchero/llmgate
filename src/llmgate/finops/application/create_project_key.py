"""Caso de uso para crear una clave virtual de proyecto (Fase 3 · T4).

Stub mínimo para la Entrega 1 (rojo).
"""

from datetime import datetime

from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.finops.ports import BudgetRegistry, KeyIssuer


class ProjectKeyError(Exception):
    """Error controlado del caso de uso con código fijo, sin secretos ni eco."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def create_project_key(
    budget: ProjectBudget,
    registry: BudgetRegistry,
    issuer: KeyIssuer,
    now: datetime,
) -> str:
    """Stub mínimo: devuelve cadena vacía para fallar por aserción en rojo."""
    del budget, registry, issuer, now
    return ""
