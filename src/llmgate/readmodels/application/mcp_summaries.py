"""Resúmenes de solo lectura para el servidor MCP (Fase 4 · T1, ADR-005).

Trabajan sobre un `PanelExport` ya construido, venga de PostgreSQL o de un fichero, para que las
dos fuentes den las mismas cifras por construcción. Lo real y lo simulado nunca se suman.
"""

from typing import Literal

from llmgate.readmodels.domain.views import (
    EvalRunList,
    PanelExport,
    PiiSummary,
    Project,
    SpendAndBudgets,
)

Kind = Literal["eval_gate", "experiment"]


def spend_and_budgets(export: PanelExport, *, project: Project | None) -> SpendAndBudgets:
    """Totales de coste por origen y presupuestos, de un proyecto o de todos."""
    return SpendAndBudgets(
        project=project, includes_unassigned=False, totals=[], budgets=[], data_until=None
    )


def recent_eval_runs(export: PanelExport, *, kind: Kind | None, limit: int) -> EvalRunList:
    """Últimas ejecuciones, de la más reciente a la más antigua."""
    return EvalRunList(kind=kind, verdict=None, total_matching=0, items=[])


def failed_eval_runs(export: PanelExport, *, kind: Kind | None, limit: int) -> EvalRunList:
    """Solo las ejecuciones con veredicto `FAIL` del backend: las regresiones detectadas."""
    return EvalRunList(kind=kind, verdict="FAIL", total_matching=0, items=[])


def pii_summary(export: PanelExport, *, project: Project | None) -> PiiSummary:
    """Eventos y entidades por origen y acción, de un proyecto o de todos."""
    return PiiSummary(project=project, includes_unassigned=False, items=[], data_until=None)
