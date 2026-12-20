"""Adaptador PostgreSQL para registro de presupuestos por proyecto (Fase 3 · T4).

Stub mínimo para la Entrega 1 (rojo).
"""

from datetime import datetime

from sqlalchemy import Engine

from llmgate.finops.domain.project_budget import ProjectBudget


class PostgresBudgetRegistry:
    """Stub mínimo: no ejecuta SQL todavía para fallar por aserción en rojo."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def register(self, budget: ProjectBudget, created_at: datetime) -> None:
        """Stub mínimo."""
        del budget, created_at
