"""Datos del MCP: real y simulado, cuatro proyectos y los tres veredictos (Fase 4 · T1)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from llmgate.readmodels.application.export import build_export
from llmgate.readmodels.domain.records import BudgetRecord, EvalRunRecord, LlmRecord, PiiRecord
from llmgate.readmodels.domain.views import PanelExport
from llmgate.readmodels.fakes import InMemoryReadStore

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
GATE_MODEL = "openrouter/mistralai/ministral-14b-2512"


def _event(origin, provenance, project, cost, hours) -> LlmRecord:
    return LlmRecord(
        origin=origin,
        provenance=provenance,
        occurred_at=NOW - timedelta(hours=hours),
        project=project,
        model_requested="ministral-14b-2512",
        model_served="ministral-14b-2512",
        status="success",
        input_tokens=10,
        output_tokens=5,
        cost_usd=None if cost is None else Decimal(cost),
        latency_ms=900,
        fallback_used=False,
        error_category=None,
    )


def _run(origin, provenance, kind, number, verdict, days, models=(GATE_MODEL,)) -> EvalRunRecord:
    return EvalRunRecord(
        origin=origin,
        provenance=provenance,
        occurred_at=NOW - timedelta(days=days),
        kind=kind,
        run_number=number,
        verdict=verdict,
        models=models,
        commit_sha=f"{number:x}".rjust(40, "a"),
        cases_passed=10,
        cases_total=12,
        cost_usd=Decimal("0.0025"),
    )


def _pii(origin, provenance, project, action, counts, hours) -> PiiRecord:
    return PiiRecord(
        origin=origin,
        provenance=provenance,
        occurred_at=NOW - timedelta(hours=hours),
        project=project,
        action=action,
        entity_counts=counts,
    )


def make_store(*, models: tuple[str, ...] = (GATE_MODEL,)) -> InMemoryReadStore:
    return InMemoryReadStore(
        llm=[
            _event("real", "experiment", "llmgate", "0.01", 12),
            _event("real", "test_session", "finrag", "0.002", 20),
            _event("real", "test_session", "campaignpilot", None, 19),
            _event("simulated", "smoke", "unassigned", "0.5", 5),
            _event("simulated", "smoke", "llmgate", "0.25", 4),
        ],
        budget=[
            BudgetRecord(
                origin="real",
                provenance="experiment",
                project="llmgate",
                created_at=NOW - timedelta(days=1),
                max_budget_usd=Decimal("0.002"),
                period="total",
            ),
            BudgetRecord(
                origin="simulated",
                provenance="smoke",
                project="finrag",
                created_at=NOW - timedelta(hours=6),
                max_budget_usd=Decimal("1"),
                period="30d",
            ),
        ],
        runs=[
            _run("real", "eval_gate", "eval_gate", 1, "PASS", 4, models),
            _run("real", "eval_gate", "eval_gate", 2, "FAIL", 3, models),
            _run("real", "eval_gate", "eval_gate", 3, "INCONCLUSIVE", 2, models),
            _run("simulated", "smoke", "eval_gate", 4, "FAIL", 1.5, models),
            _run("real", "experiment", "experiment", 5, "FAIL", 1, ("ministral-14b-2512",)),
        ],
        pii=[
            _pii("real", "test_session", "finrag", "mask", {"ES_DNI": 1}, 20),
            _pii("real", "test_session", "finrag", "mask", {"ES_DNI": 1}, 19),
            _pii("real", "test_session", "llmgate", "mask", {"EMAIL_ADDRESS": 2}, 18),
            _pii("simulated", "smoke", "unassigned", "block", {"ES_IBAN": 1}, 3),
            _pii("simulated", "smoke", "llmgate", "block", {"ES_PHONE": 1}, 2),
        ],
    )


def make_export(**kwargs) -> PanelExport:
    return build_export(make_store(**kwargs), now=NOW)
