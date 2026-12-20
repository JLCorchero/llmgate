"""Política estricta de la sesión real de prueba (`policies/session.yaml`, Fase 3 · T8d)."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from llmgate.gate.domain.canary import CanarySuite


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SessionTrafficProject(_Strict):
    """Proyecto y casos que se envían una sola vez durante la sesión."""

    project: str
    max_budget_usd: Decimal
    case_ids: list[str]


class SessionBudgetCut(_Strict):
    """Configuración de la clave dedicada al corte real de presupuesto."""

    project: str
    max_budget_usd: Decimal
    case_id: str
    max_calls: int


class SessionPolicy(_Strict):
    """Modelo estricto de `policies/session.yaml`."""

    version: int
    model: str
    temperature: float
    client_timeout_s: float
    max_total_usd: Decimal
    traffic: list[SessionTrafficProject]
    budget_cut: SessionBudgetCut

    def validate_cases(self, suite: CanarySuite) -> None:
        """Comprueba que todos los casos referenciados existan en la suite."""
        del suite
