"""Reglas de lectura compartidas por API, export y MCP (Fase 3 · T7)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from llmgate.finops.domain.event import LlmEvent
from llmgate.readmodels.application import sections
from llmgate.readmodels.domain.records import BudgetRecord, EvalRunRecord, PiiRecord
from llmgate.readmodels.domain.views import ExperimentModel, ExperimentResult
from llmgate.readmodels.fakes import InMemoryReadStore

T0 = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
SHA = "a" * 40
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def _event(n: int = 1, **overrides: Any) -> LlmEvent:
    base: dict[str, Any] = {
        "origin": "real",
        "provenance": None,
        "request_id": UUID(int=n),
        "occurred_at": T0,
        "project": "finrag",
        "call_type": "chat",
        "model_requested": "small",
        "model_served": "small",
        "status": "success",
        "input_tokens": 10,
        "output_tokens": 5,
        "cost_usd": Decimal("0.001"),
        "latency_ms": 100,
        "fallback_used": False,
        "error_category": None,
    }
    return LlmEvent(**{**base, **overrides})


def _run(n: int = 1, **overrides: Any) -> EvalRunRecord:
    base: dict[str, Any] = {
        "origin": "real",
        "provenance": "eval_gate",
        "occurred_at": T0,
        "kind": "eval_gate",
        "run_number": n,
        "verdict": "PASS",
        "models": ("ministral",),
        "commit_sha": SHA,
        "cases_passed": 12,
        "cases_total": 12,
        "cost_usd": Decimal("0.0025"),
    }
    return EvalRunRecord(**{**base, **overrides})


def _budget(**overrides: Any) -> BudgetRecord:
    base: dict[str, Any] = {
        "origin": "real",
        "provenance": None,
        "project": "finrag",
        "created_at": T0,
        "max_budget_usd": Decimal("1"),
        "period": "total",
    }
    return BudgetRecord(**{**base, **overrides})


def _pii(**overrides: Any) -> PiiRecord:
    base: dict[str, Any] = {
        "origin": "real",
        "provenance": None,
        "occurred_at": T0,
        "project": "finrag",
        "action": "mask",
        "entity_counts": {"ES_DNI": 1},
    }
    return PiiRecord(**{**base, **overrides})


def _experiment(verdict: str = "PASS") -> ExperimentResult:
    def model(name: str) -> ExperimentModel:
        return ExperimentModel(
            model=name,
            cases_passed=38,
            cases_total=40,
            case_rate_low=0.83,
            case_rate_high=0.99,
            responses_correct=114,
            responses_total=120,
            attempts=121,
            relaunched=1,
            known_cost_usd=Decimal("0.01"),
            unknown_costs=[],
            cost_per_case_usd=Decimal("0.00025"),
            cost_per_solved_case_usd=Decimal("0.000263"),
        )

    return ExperimentResult(
        origin="real",
        occurred_at=T0,
        commit_sha=SHA,
        verdict=verdict,
        small=model("small"),
        reference=model("large"),
        savings_ratio=0.8,
    )


# --- Coste ------------------------------------------------------------------------------------


def test_costs_group_by_project_and_served_model() -> None:
    store = InMemoryReadStore(
        llm=[
            _event(1, latency_ms=100),
            _event(2, latency_ms=300, occurred_at=T0 + HOUR, cost_usd=Decimal("0.002")),
            _event(3, model_served="large", fallback_used=True, error_category="timeout"),
            _event(4, project="campaignpilot"),
        ]
    )
    section = sections.costs(store)
    assert [(r.project, r.models, r.records) for r in section.items] == [
        ("campaignpilot", ["small"], 1),
        ("finrag", ["large"], 1),
        ("finrag", ["small"], 2),
    ]
    row = section.items[2]
    assert row.known_cost_usd == Decimal("0.003")
    assert (row.input_tokens, row.output_tokens, row.median_latency_ms) == (20, 10, 200)
    assert (row.first_at, row.last_at) == (T0, T0 + HOUR)
    assert (row.source, row.upper_bound) == ("llm_events", False)
    assert section.data_until == T0 + HOUR


def test_costs_use_the_requested_model_when_nothing_was_served() -> None:
    store = InMemoryReadStore(llm=[_event(model_served=None, status="provider_error")])
    assert [row.models for row in sections.costs(store).items] == [["small"]]


def test_experiment_cost_comes_only_from_events() -> None:
    """El experimento figura en las dos tablas: sumarlo dos veces inflaría el gasto."""
    store = InMemoryReadStore(
        llm=[_event(provenance="experiment", project="llmgate", cost_usd=Decimal("0.4"))],
        runs=[
            _run(
                provenance="experiment",
                kind="experiment",
                cost_usd=Decimal("0.4"),
                experiment=_experiment(),
            )
        ],
    )
    section = sections.costs(store)
    assert [(r.source, r.known_cost_usd) for r in section.items] == [("llm_events", Decimal("0.4"))]
    assert [t.known_cost_usd for t in section.totals] == [Decimal("0.4")]


def test_eval_gate_cost_comes_only_from_its_reports_and_is_an_upper_bound() -> None:
    store = InMemoryReadStore(
        llm=[_event(provenance="eval_gate", project="llmgate", cost_usd=Decimal("0.0020"))],
        runs=[_run(1), _run(2, occurred_at=T0 + HOUR), _run(3, cost_usd=None)],
    )
    section = sections.costs(store)
    assert len(section.items) == 1
    row = section.items[0]
    assert (row.source, row.upper_bound, row.project) == ("eval_runs", True, "llmgate")
    assert (row.records, row.known_cost_usd, row.unknown_cost_count) == (3, Decimal("0.0050"), 1)
    assert (row.input_tokens, row.output_tokens, row.median_latency_ms) == (None, None, None)
    assert section.totals == []
    assert section.data_until == T0 + HOUR


def test_totals_exclude_gate_bounds_and_unknowns_and_keep_data_until() -> None:
    store = InMemoryReadStore(
        llm=[_event(1, origin="real", project="finrag", cost_usd=Decimal("0.10"), occurred_at=T0)],
        runs=[
            _run(1, origin="real", occurred_at=T0 + HOUR, cost_usd=Decimal("0.0025")),
            _run(2, origin="real", occurred_at=T0 + 2 * HOUR, cost_usd=None),
            _run(3, origin="simulated", occurred_at=T0 + 3 * HOUR, cost_usd=Decimal("0.05")),
        ],
    )
    section = sections.costs(store)
    assert [(t.origin, t.known_cost_usd, t.unknown_cost_count) for t in section.totals] == [
        ("real", Decimal("0.10"), 0)
    ]
    gate_rows = [row for row in section.items if row.upper_bound]
    assert [(row.origin, row.known_cost_usd, row.unknown_cost_count) for row in gate_rows] == [
        ("real", Decimal("0.0025"), 1),
        ("simulated", Decimal("0.05"), 0),
    ]
    assert section.data_until == T0 + 3 * HOUR


def test_real_and_simulated_costs_are_never_added() -> None:
    store = InMemoryReadStore(
        llm=[
            _event(1),
            _event(2, origin="simulated", provenance="smoke", cost_usd=Decimal("5")),
            _event(3, origin="simulated", cost_usd=Decimal("7")),
        ]
    )
    section = sections.costs(store)
    assert [(t.origin, t.known_cost_usd) for t in section.totals] == [
        ("real", Decimal("0.001")),
        ("simulated", Decimal("12")),
    ]
    assert [(r.origin, r.provenance) for r in section.items] == [
        ("real", None),
        ("simulated", None),
        ("simulated", "smoke"),
    ]


def test_unknown_cost_is_null_and_counted_never_zero() -> None:
    unknown = _event(1, cost_usd=None, input_tokens=None, output_tokens=None, latency_ms=None)
    section = sections.costs(InMemoryReadStore(llm=[unknown]))
    row = section.items[0]
    assert row.known_cost_usd is None
    assert row.unknown_cost_count == 1
    assert (row.input_tokens, row.output_tokens, row.median_latency_ms) == (None, None, None)
    assert section.totals[0].known_cost_usd is None

    mixed = sections.costs(InMemoryReadStore(llm=[unknown, _event(2, cost_usd=Decimal("0"))]))
    assert mixed.items[0].known_cost_usd == Decimal("0")
    assert mixed.items[0].unknown_cost_count == 1


def test_costs_show_the_latest_experiment() -> None:
    runs = [
        _run(
            n,
            kind="experiment",
            provenance="experiment",
            occurred_at=T0 + n * HOUR,
            experiment=_experiment(verdict),
        )
        for n, verdict in ((2, "FAIL"), (1, "PASS"))
    ]
    experiment = sections.costs(InMemoryReadStore(runs=runs)).experiment
    assert experiment is not None
    assert experiment.verdict == "FAIL"


# --- Presupuesto ------------------------------------------------------------------------------


def test_budget_adds_only_matching_activity() -> None:
    store = InMemoryReadStore(
        budget=[_budget()],
        llm=[
            _event(1, cost_usd=Decimal("0.3")),
            _event(2, status="budget_exceeded", cost_usd=Decimal("0"), occurred_at=T0 + HOUR),
            _event(3, origin="simulated", cost_usd=Decimal("9")),
            _event(4, provenance="experiment", cost_usd=Decimal("9")),
            _event(5, project="campaignpilot", cost_usd=Decimal("9")),
            _event(6, occurred_at=T0 - HOUR, cost_usd=Decimal("9")),
        ],
    )
    section = sections.budgets(store, now=T0 + DAY)
    row = section.items[0]
    assert row.known_spent_usd == Decimal("0.3")
    assert (row.status, row.rejected_requests, row.unknown_cost_count) == ("ok", 1, 0)
    assert section.data_until == T0 + HOUR


def test_budget_without_activity_has_spent_zero() -> None:
    row = sections.budgets(InMemoryReadStore(budget=[_budget()]), now=T0 + HOUR).items[0]
    assert (row.known_spent_usd, row.status, row.rejected_requests) == (Decimal("0"), "ok", 0)


@pytest.mark.parametrize(
    ("spent", "unknown", "known_spent", "status"),
    [
        ("0.79", False, "0.79", "ok"),
        ("0.80", False, "0.80", "warning"),
        ("1", False, "1", "exceeded"),
        ("0.5", True, "0.5", None),
        ("1", True, "1", "exceeded"),
        (None, True, None, None),
    ],
)
def test_budget_status_is_null_when_missing_costs_could_change_it(
    spent: str | None, unknown: bool, known_spent: str | None, status: str | None
) -> None:
    events = [] if spent is None else [_event(1, cost_usd=Decimal(spent))]
    if unknown:
        events.append(_event(2, cost_usd=None))
    store = InMemoryReadStore(budget=[_budget()], llm=events)
    row = sections.budgets(store, now=T0 + HOUR).items[0]
    assert row.known_spent_usd == (None if known_spent is None else Decimal(known_spent))
    assert row.status == status


@pytest.mark.parametrize(
    ("period", "elapsed", "window"),
    [
        ("total", 400 * DAY, timedelta(0)),
        ("1d", DAY - timedelta(seconds=1), timedelta(0)),
        ("1d", DAY, DAY),
        ("7d", 15 * DAY, 14 * DAY),
        ("30d", 29 * DAY, timedelta(0)),
    ],
)
def test_budget_window_restarts_with_each_period(
    period: str, elapsed: timedelta, window: timedelta
) -> None:
    store = InMemoryReadStore(
        budget=[_budget(period=period)],
        llm=[
            _event(1, occurred_at=T0 + window - timedelta(seconds=1), cost_usd=Decimal("0.7")),
            _event(2, occurred_at=T0 + window, cost_usd=Decimal("0.1")),
        ],
    )
    row = sections.budgets(store, now=T0 + elapsed).items[0]
    assert row.window_start == T0 + window
    assert row.known_spent_usd == Decimal("0.1")


# --- Fallback ---------------------------------------------------------------------------------


def test_fallbacks_count_served_failed_and_causes() -> None:
    failed = {"error_category": "timeout", "status": "provider_error", "model_served": None}
    store = InMemoryReadStore(
        llm=[
            _event(1),
            _event(2, model_served="large", fallback_used=True, error_category="timeout"),
            _event(3, model_served="large", fallback_used=True, error_category="unavailable"),
            _event(4, **failed),
            _event(5, **{**failed, "fallback_used": True, "occurred_at": T0 + HOUR}),
            _event(6, status="provider_interrupted", error_category="connection"),
            _event(7, model_requested="sano", model_served="sano"),
        ]
    )
    section = sections.fallbacks(store)
    assert section.total == 1
    row = section.items[0]
    assert (row.model_requested, row.requests) == ("small", 6)
    assert (row.served_by_fallback, row.failed_requests) == (2, 3)
    assert [(c.cause, c.requests) for c in row.causes] == [
        ("connection", 1),
        ("timeout", 3),
        ("unavailable", 1),
    ]
    assert section.data_until == T0 + HOUR


def test_fallbacks_keep_real_and_simulated_apart() -> None:
    down = {"status": "provider_error", "error_category": "unavailable"}
    store = InMemoryReadStore(llm=[_event(1, **down), _event(2, origin="simulated", **down)])
    assert [(r.origin, r.requests) for r in sections.fallbacks(store).items] == [
        ("real", 1),
        ("simulated", 1),
    ]


# --- Evaluación y PII -------------------------------------------------------------------------


def test_eval_runs_go_from_newest_to_oldest() -> None:
    store = InMemoryReadStore(
        runs=[_run(1), _run(3, occurred_at=T0 + HOUR), _run(2, cost_usd=None)]
    )
    section = sections.eval_runs(store)
    assert [row.run_number for row in section.items] == [3, 2, 1]
    assert section.items[1].cost_usd is None
    assert section.data_until == T0 + HOUR


def test_pii_groups_by_action_and_adds_entities() -> None:
    store = InMemoryReadStore(
        pii=[
            _pii(entity_counts={"ES_IBAN": 1, "ES_DNI": 2}),
            _pii(entity_counts={"ES_DNI": 1}, occurred_at=T0 + HOUR),
            _pii(action="block", entity_counts={"ES_IBAN": 1}),
            _pii(origin="simulated"),
        ]
    )
    section = sections.pii(store)
    assert [(r.origin, r.action, r.events) for r in section.items] == [
        ("real", "block", 1),
        ("real", "mask", 2),
        ("simulated", "mask", 1),
    ]
    assert [(e.entity, e.count) for e in section.items[1].entities] == [
        ("ES_DNI", 3),
        ("ES_IBAN", 1),
    ]


# --- Comunes ----------------------------------------------------------------------------------


def _all_sections(store: InMemoryReadStore, **page: int) -> list[Any]:
    return [
        sections.costs(store, **page),
        sections.budgets(store, now=T0 + DAY, **page),
        sections.fallbacks(store, **page),
        sections.eval_runs(store, **page),
        sections.pii(store, **page),
    ]


def test_empty_store_gives_empty_lists_and_no_date() -> None:
    for section in _all_sections(InMemoryReadStore()):
        assert (section.items, section.total, section.data_until) == ([], 0, None)


def _wide_store() -> InMemoryReadStore:
    projects = ("campaignpilot", "finrag", "llmgate")
    return InMemoryReadStore(
        llm=[
            _event(n, project=p, status="provider_error", error_category="other")
            for n, p in enumerate(projects)
        ],
        budget=[_budget(project=p) for p in projects],
        runs=[_run(n, kind="experiment", provenance="experiment") for n in (1, 2, 3)],
        pii=[_pii(project=p) for p in projects],
    )


def test_pages_are_consecutive_and_total_counts_everything() -> None:
    store = _wide_store()
    for full, first, rest in zip(
        _all_sections(store),
        _all_sections(store, limit=2),
        _all_sections(store, limit=2, offset=2),
        strict=True,
    ):
        assert len(full.items) == 3
        assert first.items + rest.items == full.items
        assert (len(first.items), first.total, rest.total) == (2, 3, 3)
        assert first.data_until == full.data_until


def test_totals_ignore_the_page() -> None:
    store = _wide_store()
    assert sections.costs(store, limit=1).totals == sections.costs(store).totals
    assert sections.costs(store).totals[0].known_cost_usd == Decimal("0.003")


def test_row_order_does_not_depend_on_input_order() -> None:
    store = _wide_store()
    reverse = InMemoryReadStore(
        llm=store.llm[::-1], budget=store.budget[::-1], runs=store.runs[::-1], pii=store.pii[::-1]
    )
    assert len(sections.costs(store).items) == 3
    assert _all_sections(store) == _all_sections(reverse)
