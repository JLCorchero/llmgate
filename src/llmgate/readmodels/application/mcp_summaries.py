"""Resúmenes de solo lectura para el servidor MCP (Fase 4 · T2, ADR-005).

Trabajan sobre un `PanelExport` ya construido, venga de PostgreSQL o de un fichero, para que las
dos fuentes den las mismas cifras por construcción. Lo real y lo simulado nunca se suman.
"""

from collections import Counter, defaultdict
from decimal import Decimal
from typing import Literal

from llmgate.readmodels.domain.views import (
    BudgetState,
    CostRow,
    CostTotal,
    EntityCount,
    EvalRunItem,
    EvalRunList,
    EvalRunRow,
    PanelExport,
    PiiActionCount,
    PiiSummary,
    Project,
    SpendAndBudgets,
)

Kind = Literal["eval_gate", "experiment"]


def spend_and_budgets(export: PanelExport, *, project: Project | None) -> SpendAndBudgets:
    """Totales de coste por origen y presupuestos, de un proyecto o de todos."""
    # Desde las filas también sin filtro: un export antiguo trae las cotas del gate en `totals`.
    totals = _project_totals(
        row for row in export.costs.items if project is None or row.project == project
    )
    budgets = [
        BudgetState(
            origin=row.origin,
            provenance=row.provenance,
            project=row.project,
            period=row.period,
            max_budget_usd=row.max_budget_usd,
            known_spent_usd=row.known_spent_usd,
            unknown_cost_count=row.unknown_cost_count,
            status=row.status,
            rejected_requests=row.rejected_requests,
        )
        for row in export.budgets.items
        if project is None or row.project == project
    ]
    return SpendAndBudgets(
        project=project,
        includes_unassigned=project is None or project == "unassigned",
        totals=totals,
        budgets=budgets,
        data_until=export.costs.data_until,
    )


def recent_eval_runs(export: PanelExport, *, kind: Kind | None, limit: int) -> EvalRunList:
    """Últimas ejecuciones, de la más reciente a la más antigua."""
    matching = [row for row in export.eval_runs.items if kind is None or row.kind == kind]
    return EvalRunList(
        kind=kind,
        verdict=None,
        total_matching=len(matching),
        items=[_eval_run_item(row) for row in matching[:limit]],
    )


def failed_eval_runs(export: PanelExport, *, kind: Kind | None, limit: int) -> EvalRunList:
    """Solo las ejecuciones con veredicto `FAIL` del backend: las regresiones detectadas."""
    matching = [
        row
        for row in export.eval_runs.items
        if row.verdict == "FAIL" and (kind is None or row.kind == kind)
    ]
    return EvalRunList(
        kind=kind,
        verdict="FAIL",
        total_matching=len(matching),
        items=[_eval_run_item(row) for row in matching[:limit]],
    )


def pii_summary(export: PanelExport, *, project: Project | None) -> PiiSummary:
    """Eventos y entidades por origen y acción, de un proyecto o de todos."""
    events: Counter[tuple[str, str]] = Counter()
    entities: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for row in export.pii.items:
        if project is not None and row.project != project:
            continue
        key = (row.origin, row.action)
        events[key] += row.events
        for entry in row.entities:
            entities[key][entry.entity] += entry.count

    items = [
        PiiActionCount(
            origin=origin,
            action=action,
            events=events[(origin, action)],
            entities=[
                EntityCount(entity=entity, count=entities[(origin, action)][entity])
                for entity in sorted(entities[(origin, action)])
            ],
        )
        for origin, action in sorted(events)
    ]
    return PiiSummary(
        project=project,
        includes_unassigned=project is None or project == "unassigned",
        items=items,
        data_until=export.pii.data_until,
    )


def _project_totals(rows) -> list[CostTotal]:
    by_origin: dict[str, list[CostRow]] = defaultdict(list)
    for row in rows:
        if row.upper_bound:
            continue
        by_origin[row.origin].append(row)
    result: list[CostTotal] = []
    for origin in sorted(by_origin):
        group = by_origin[origin]
        known = [row.known_cost_usd for row in group if row.known_cost_usd is not None]
        result.append(
            CostTotal(
                origin=origin,
                known_cost_usd=sum(known, Decimal("0")) if known else None,
                unknown_cost_count=sum(row.unknown_cost_count for row in group),
            )
        )
    return result


def _eval_run_item(row: EvalRunRow) -> EvalRunItem:
    return EvalRunItem(
        origin=row.origin,
        provenance=row.provenance,
        kind=row.kind,
        run_number=row.run_number,
        occurred_at=row.occurred_at,
        verdict=row.verdict,
        models=row.models,
        commit_sha=row.commit_sha,
        cases_passed=row.cases_passed,
        cases_total=row.cases_total,
        cost_usd=row.cost_usd,
    )
