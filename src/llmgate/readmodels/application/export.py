"""Construcción pura del export estático del panel (Fase 3 · T9)."""

from datetime import datetime

from llmgate.readmodels.application import sections
from llmgate.readmodels.domain.views import SCHEMA_VERSION, PanelExport
from llmgate.readmodels.ports import ReadStore


def build_export(store: ReadStore, *, now: datetime) -> PanelExport:
    """Reúne las cinco secciones completas con los casos de uso de T7."""
    return PanelExport(
        schema_version=SCHEMA_VERSION,
        generated_at=now,
        costs=sections.costs(store),
        budgets=sections.budgets(store, now=now),
        fallbacks=sections.fallbacks(store),
        eval_runs=sections.eval_runs(store),
        pii=sections.pii(store),
    )
