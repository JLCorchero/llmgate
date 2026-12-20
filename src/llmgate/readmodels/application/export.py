"""Construcción pura del export estático del panel (Fase 3 · T9)."""

from datetime import datetime

from llmgate.readmodels.domain.views import (
    SCHEMA_VERSION,
    BudgetsSection,
    CostsSection,
    EvalRunsSection,
    FallbacksSection,
    PanelExport,
    PiiSection,
)
from llmgate.readmodels.ports import ReadStore


def build_export(store: ReadStore, *, now: datetime) -> PanelExport:
    """Stub de Entrega 1 (ROJO): reúne las cinco secciones completas con los casos de uso de T7."""
    del store
    return PanelExport(
        schema_version=SCHEMA_VERSION,
        generated_at=now,
        costs=CostsSection(total=0, data_until=None, items=[], totals=[], experiment=None),
        budgets=BudgetsSection(total=0, data_until=None, items=[]),
        fallbacks=FallbacksSection(total=0, data_until=None, items=[]),
        eval_runs=EvalRunsSection(total=0, data_until=None, items=[]),
        pii=PiiSection(total=0, data_until=None, items=[]),
    )
