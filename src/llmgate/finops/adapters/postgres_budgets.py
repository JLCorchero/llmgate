"""Adaptador PostgreSQL para registro de presupuestos por proyecto (Fase 3 · T4)."""

from datetime import datetime

from sqlalchemy import Engine
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError

from llmgate.finops.adapters.tables import budgets
from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.finops.ports import StoreRejected, StoreUnavailable


class PostgresBudgetRegistry:
    """Upsert de presupuestos por `key_alias` sobre la tabla `budgets`."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def register(self, budget: ProjectBudget, created_at: datetime) -> None:
        """Persiste o actualiza todos los campos del presupuesto sin encadenar errores."""
        stmt = insert(budgets).values(
            origin=budget.origin,
            provenance=budget.provenance,
            created_at=created_at,
            project=budget.project,
            key_alias=budget.key_alias,
            max_budget_usd=budget.max_budget_usd,
            period=budget.period,
        )
        upsert = stmt.on_conflict_do_update(
            index_elements=["key_alias"],
            set_={
                "origin": stmt.excluded.origin,
                "provenance": stmt.excluded.provenance,
                "created_at": stmt.excluded.created_at,
                "project": stmt.excluded.project,
                "max_budget_usd": stmt.excluded.max_budget_usd,
                "period": stmt.excluded.period,
            },
        )
        try:
            with self._engine.begin() as connection:
                connection.execute(upsert)
        except (IntegrityError, DataError):
            raise StoreRejected("store_rejected") from None
        except SQLAlchemyError:
            raise StoreUnavailable("store_unavailable") from None
