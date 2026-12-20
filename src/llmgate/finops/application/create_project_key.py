"""Caso de uso para crear una clave virtual de proyecto (Fase 3 · T4)."""

from datetime import datetime

from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.finops.ports import BudgetRegistry, KeyIssuer, KeyNotIssued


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
    """Comprueba el alias, registra el presupuesto y emite la clave virtual."""
    try:
        exists = issuer.alias_exists(budget.key_alias)
    except Exception:
        raise ProjectKeyError("alias_check_failed") from None
    if exists:
        raise ProjectKeyError("alias_already_active")

    try:
        registry.register(budget, now)
    except Exception:
        raise ProjectKeyError("budget_not_registered") from None

    try:
        return issuer.issue(budget)
    except KeyNotIssued:
        raise ProjectKeyError("key_not_issued") from None
    except Exception:
        try:
            issuer.revoke(budget.key_alias)
        except Exception:
            raise ProjectKeyError("key_state_unknown") from None
        raise ProjectKeyError("key_not_issued") from None
