"""Las cinco secciones del panel a partir de registros (Fase 3 · T7).

Aquí viven las reglas que comparten la API, el export y el MCP:

- Cada gasto tiene una sola fuente. El Eval Gate se cuenta desde sus informes (`eval_runs`), que
  guardan una cota; todo lo demás, también el experimento, desde `llm_events`.
- Los totales por origen (`totals`) suman solo el gasto registrado en `llm_events`; las cotas del
  Eval Gate quedan aparte en su fila de `items` con `upper_bound=True` (ADR-006, Decisión D).
- Nunca se suman datos reales y simulados.
- Un valor desconocido es nulo y se cuenta aparte.
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from llmgate.finops.domain.budget import budget_status
from llmgate.readmodels.domain.records import BudgetRecord, EvalRunRecord, LlmRecord
from llmgate.readmodels.domain.views import (
    BudgetRow,
    BudgetsSection,
    CauseCount,
    CostRow,
    CostsSection,
    CostTotal,
    EntityCount,
    EvalRunRow,
    EvalRunsSection,
    FallbackRow,
    FallbacksSection,
    PiiRow,
    PiiSection,
)
from llmgate.readmodels.ports import ReadStore

EVAL_GATE = "eval_gate"
EVAL_GATE_PROJECT = "llmgate"
FAILED_STATUSES = frozenset({"provider_error", "provider_interrupted"})
PERIODS = {"1d": timedelta(days=1), "7d": timedelta(days=7), "30d": timedelta(days=30)}


def costs(store: ReadStore, *, limit: int | None = None, offset: int = 0) -> CostsSection:
    """Gasto por proyecto y modelo, totales por origen y último experimento."""
    events = [event for event in store.llm_events() if event.provenance != EVAL_GATE]
    runs = store.eval_runs()
    gate_runs = [run for run in runs if run.kind == EVAL_GATE]
    experiments = [run for run in runs if run.experiment is not None]

    rows = [
        _event_costs(group)
        for group in _grouped(events, lambda e: (e.origin, e.provenance, e.project, _model_of(e)))
    ]
    rows += [
        _gate_costs(group)
        for group in _grouped(gate_runs, lambda r: (r.origin, r.provenance, r.models))
    ]
    rows.sort(key=lambda row: (*_attribution_key(row), row.models, row.source))

    amounts: dict[str, list[Decimal | None]] = defaultdict(list)
    for item in events:
        amounts[item.origin].append(item.cost_usd)
    latest = max(experiments, key=lambda run: (run.occurred_at, run.run_number), default=None)
    return CostsSection(
        total=len(rows),
        data_until=_latest(item.occurred_at for item in (*events, *gate_runs, *experiments)),
        items=_page(rows, limit, offset),
        totals=[
            CostTotal(
                origin=origin,
                known_cost_usd=_known_sum(amounts[origin]),
                unknown_cost_count=amounts[origin].count(None),
            )
            for origin in sorted(amounts)
        ],
        experiment=None if latest is None else latest.experiment,
    )


def budgets(
    store: ReadStore, *, now: datetime, limit: int | None = None, offset: int = 0
) -> BudgetsSection:
    """Presupuestos con el gasto de su periodo en curso, estimado desde la fecha de alta."""
    events = store.llm_events()
    rows: list[BudgetRow] = []
    dates: list[datetime] = []
    for record in store.budgets():
        start = _window_start(record, now)
        spent = [
            event
            for event in events
            if (event.origin, event.provenance, event.project)
            == (record.origin, record.provenance, record.project)
            and event.occurred_at >= start
        ]
        dates += [record.created_at, *(event.occurred_at for event in spent)]
        rows.append(_budget_row(record, start, spent))
    rows.sort(key=lambda row: (*_attribution_key(row), row.created_at, row.period))
    return BudgetsSection(
        total=len(rows), data_until=_latest(dates), items=_page(rows, limit, offset)
    )


def fallbacks(store: ReadStore, *, limit: int | None = None, offset: int = 0) -> FallbacksSection:
    """Modelos con algún fallo del proveedor. Los que no han fallado no aparecen."""
    rows: list[FallbackRow] = []
    for group in _grouped(
        store.llm_events(), lambda e: (e.origin, e.provenance, e.project, e.model_requested)
    ):
        causes = Counter(e.error_category for e in group if e.error_category is not None)
        failed = sum(event.status in FAILED_STATUSES for event in group)
        if not causes and not failed:
            continue
        rows.append(
            FallbackRow(
                **_attribution(group),
                model_requested=group[0].model_requested,
                requests=len(group),
                served_by_fallback=sum(e.fallback_used and e.status == "success" for e in group),
                failed_requests=failed,
                causes=[CauseCount(cause=c, requests=causes[c]) for c in sorted(causes)],
            )
        )
    rows.sort(key=lambda row: (*_attribution_key(row), row.model_requested))
    return FallbacksSection(
        total=len(rows),
        data_until=_latest(row.last_at for row in rows),
        items=_page(rows, limit, offset),
    )


def eval_runs(store: ReadStore, *, limit: int | None = None, offset: int = 0) -> EvalRunsSection:
    """Ejecuciones de evaluación, de la más reciente a la más antigua."""
    runs = sorted(
        store.eval_runs(), key=lambda run: (run.occurred_at, run.run_number, run.kind), reverse=True
    )
    rows = [
        EvalRunRow(
            origin=run.origin,
            provenance=run.provenance,
            kind=run.kind,
            run_number=run.run_number,
            occurred_at=run.occurred_at,
            verdict=run.verdict,
            models=list(run.models),
            commit_sha=run.commit_sha,
            cases_passed=run.cases_passed,
            cases_total=run.cases_total,
            cost_usd=run.cost_usd,
        )
        for run in runs
    ]
    return EvalRunsSection(
        total=len(rows),
        data_until=_latest(run.occurred_at for run in runs),
        items=_page(rows, limit, offset),
    )


def pii(store: ReadStore, *, limit: int | None = None, offset: int = 0) -> PiiSection:
    """Peticiones con datos personales, por proyecto y acción."""
    rows: list[PiiRow] = []
    for group in _grouped(
        store.pii_events(), lambda e: (e.origin, e.provenance, e.project, e.action)
    ):
        entities: Counter[str] = Counter()
        for event in group:
            entities.update(event.entity_counts)
        rows.append(
            PiiRow(
                **_attribution(group),
                action=group[0].action,
                events=len(group),
                entities=[EntityCount(entity=e, count=entities[e]) for e in sorted(entities)],
            )
        )
    rows.sort(key=lambda row: (*_attribution_key(row), row.action))
    return PiiSection(
        total=len(rows),
        data_until=_latest(row.last_at for row in rows),
        items=_page(rows, limit, offset),
    )


def _model_of(event: LlmRecord) -> str:
    return event.model_requested if event.model_served is None else event.model_served


def _event_costs(group: Sequence[LlmRecord]) -> CostRow:
    amounts = [event.cost_usd for event in group]
    latencies = [event.latency_ms for event in group if event.latency_ms is not None]
    return CostRow(
        **_attribution(group),
        source="llm_events",
        models=[_model_of(group[0])],
        records=len(group),
        known_cost_usd=_known_sum(amounts),
        unknown_cost_count=amounts.count(None),
        upper_bound=False,
        input_tokens=_known_tokens(event.input_tokens for event in group),
        output_tokens=_known_tokens(event.output_tokens for event in group),
        median_latency_ms=int(median(latencies)) if latencies else None,
    )


def _gate_costs(group: Sequence[EvalRunRecord]) -> CostRow:
    amounts = [run.cost_usd for run in group]
    return CostRow(
        origin=group[0].origin,
        provenance=group[0].provenance,
        project=EVAL_GATE_PROJECT,
        first_at=min(run.occurred_at for run in group),
        last_at=max(run.occurred_at for run in group),
        source="eval_runs",
        models=list(group[0].models),
        records=len(group),
        known_cost_usd=_known_sum(amounts),
        unknown_cost_count=amounts.count(None),
        upper_bound=True,
        input_tokens=None,
        output_tokens=None,
        median_latency_ms=None,
    )


def _budget_row(record: BudgetRecord, start: datetime, events: Sequence[LlmRecord]) -> BudgetRow:
    amounts = [event.cost_usd for event in events]
    unknown = amounts.count(None)
    # Sin actividad el gasto es 0 de verdad; con actividad y ningún coste conocido, es nulo.
    spent = _known_sum(amounts) if events else Decimal("0")
    status = budget_status(spent or Decimal("0"), record.max_budget_usd)
    return BudgetRow(
        origin=record.origin,
        provenance=record.provenance,
        project=record.project,
        period=record.period,
        created_at=record.created_at,
        window_start=start,
        max_budget_usd=record.max_budget_usd,
        known_spent_usd=spent,
        unknown_cost_count=unknown,
        status=None if unknown and status != "exceeded" else status,
        rejected_requests=sum(event.status == "budget_exceeded" for event in events),
    )


def _window_start(record: BudgetRecord, now: datetime) -> datetime:
    length = PERIODS.get(record.period)
    if length is None or now < record.created_at:
        return record.created_at
    return record.created_at + ((now - record.created_at) // length) * length


def _grouped[T](items: Iterable[T], key: Callable[[T], tuple[object, ...]]) -> list[list[T]]:
    groups: dict[tuple[object, ...], list[T]] = defaultdict(list)
    for item in items:
        groups[key(item)].append(item)
    return list(groups.values())


def _attribution(group: Sequence) -> dict[str, object]:
    return {
        "origin": group[0].origin,
        "provenance": group[0].provenance,
        "project": group[0].project,
        "first_at": min(item.occurred_at for item in group),
        "last_at": max(item.occurred_at for item in group),
    }


def _attribution_key(row: CostRow | BudgetRow | FallbackRow | PiiRow) -> tuple[str, str, str]:
    return (row.origin, row.provenance or "", row.project)


def _known_sum(amounts: Iterable[Decimal | None]) -> Decimal | None:
    known = [amount for amount in amounts if amount is not None]
    return sum(known, Decimal("0")) if known else None


def _known_tokens(values: Iterable[int | None]) -> int | None:
    known = [value for value in values if value is not None]
    return sum(known) if known else None


def _latest(dates: Iterable[datetime]) -> datetime | None:
    return max(dates, default=None)


def _page[T](rows: list[T], limit: int | None, offset: int) -> list[T]:
    return rows[offset:] if limit is None else rows[offset : offset + limit]
