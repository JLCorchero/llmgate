"""Secciones del panel a partir de registros (Fase 3 · T7). Stub del paso rojo."""

from datetime import datetime

from llmgate.readmodels.domain.views import (
    BudgetsSection,
    CostsSection,
    EvalRunsSection,
    FallbacksSection,
    PiiSection,
)
from llmgate.readmodels.ports import ReadStore


def costs(store: ReadStore, *, limit: int | None = None, offset: int = 0) -> CostsSection:
    return CostsSection(total=0, data_until=None, items=[], totals=[], experiment=None)


def budgets(
    store: ReadStore, *, now: datetime, limit: int | None = None, offset: int = 0
) -> BudgetsSection:
    return BudgetsSection(total=0, data_until=None, items=[])


def fallbacks(store: ReadStore, *, limit: int | None = None, offset: int = 0) -> FallbacksSection:
    return FallbacksSection(total=0, data_until=None, items=[])


def eval_runs(store: ReadStore, *, limit: int | None = None, offset: int = 0) -> EvalRunsSection:
    return EvalRunsSection(total=0, data_until=None, items=[])


def pii(store: ReadStore, *, limit: int | None = None, offset: int = 0) -> PiiSection:
    return PiiSection(total=0, data_until=None, items=[])
