"""Tests del export estático del panel y su contrato (Fase 3 · T9 · ROJO)."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import jsonschema

from llmgate.finops.domain.event import LlmEvent
from llmgate.readmodels.adapters.export_json import serialize_export
from llmgate.readmodels.application.export import build_export
from llmgate.readmodels.domain.records import BudgetRecord, EvalRunRecord, PiiRecord
from llmgate.readmodels.domain.views import ExperimentModel, ExperimentResult
from llmgate.readmodels.fakes import InMemoryReadStore

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "contracts" / "panel-export.schema.json"
NOW = datetime(2026, 12, 20, 19, 0, 0, tzinfo=UTC)
SHA = "a" * 40


def _load_schema() -> dict[str, object]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _experiment() -> ExperimentResult:
    def model(name: str, cost: str) -> ExperimentModel:
        return ExperimentModel(
            model=name,
            cases_passed=38,
            cases_total=40,
            case_rate_low=0.83,
            case_rate_high=0.99,
            responses_correct=114,
            responses_total=120,
            attempts=120,
            relaunched=0,
            known_cost_usd=Decimal(cost),
            unknown_costs=[],
            cost_per_case_usd=Decimal("0.0002"),
            cost_per_solved_case_usd=Decimal("0.00021"),
        )

    return ExperimentResult(
        origin="real",
        occurred_at=NOW,
        commit_sha=SHA,
        verdict="PASS",
        small=model("small-model", "0.01"),
        reference=model("large-model", "0.49"),
        savings_ratio=0.98,
    )


def _populated_store() -> InMemoryReadStore:
    return InMemoryReadStore(
        llm=[
            LlmEvent(
                origin="real",
                provenance="experiment",
                request_id=UUID("11111111-1111-1111-1111-111111111111"),
                occurred_at=NOW,
                project="llmgate",
                call_type="chat",
                model_requested="small-model",
                model_served="small-model",
                status="success",
                input_tokens=100,
                output_tokens=50,
                cost_usd=Decimal("0.50"),
                latency_ms=120,
                fallback_used=False,
                error_category=None,
            ),
            LlmEvent(
                origin="simulated",
                provenance="smoke",
                request_id=UUID("22222222-2222-2222-2222-222222222222"),
                occurred_at=NOW,
                project="finrag",
                call_type="chat",
                model_requested="mock-primary",
                model_served="mock-secondary",
                status="success",
                input_tokens=20,
                output_tokens=10,
                cost_usd=Decimal("0.001"),
                latency_ms=50,
                fallback_used=True,
                error_category="unavailable",
            ),
        ],
        budget=[
            BudgetRecord(
                origin="real",
                provenance="test_session",
                project="finrag",
                created_at=NOW,
                max_budget_usd=Decimal("0.05"),
                period="total",
            )
        ],
        runs=[
            EvalRunRecord(
                origin="real",
                provenance="experiment",
                occurred_at=NOW,
                kind="experiment",
                run_number=1,
                verdict="PASS",
                models=("small-model", "large-model"),
                commit_sha=SHA,
                cases_passed=38,
                cases_total=40,
                cost_usd=Decimal("0.50"),
                experiment=_experiment(),
            ),
            EvalRunRecord(
                origin="real",
                provenance="eval_gate",
                occurred_at=NOW,
                kind="eval_gate",
                run_number=42,
                verdict="PASS",
                models=("ministral-14b-2512",),
                commit_sha=SHA,
                cases_passed=12,
                cases_total=12,
                cost_usd=Decimal("0.0025"),
            ),
        ],
        pii=[
            PiiRecord(
                origin="real",
                provenance="test_session",
                occurred_at=NOW,
                project="finrag",
                action="mask",
                entity_counts={"ES_DNI": 1},
            )
        ],
    )


def test_export_counts_experiment_cost_only_once() -> None:
    export = build_export(_populated_store(), now=NOW)
    real_totals = [t for t in export.costs.totals if t.origin == "real"]
    assert len(real_totals) == 1
    # 0.50 (llm_events del experimento); la cota de eval_gate (0.0025) va aparte en su fila.
    assert real_totals[0].known_cost_usd == Decimal("0.50")


def test_populated_and_empty_exports_validate_against_json_schema() -> None:
    schema = _load_schema()
    for store in (InMemoryReadStore(), _populated_store()):
        text = serialize_export(build_export(store, now=NOW))
        data = json.loads(text)
        jsonschema.validate(instance=data, schema=schema)
    populated = json.loads(serialize_export(build_export(_populated_store(), now=NOW)))
    assert populated["costs"]["total"] > 0
    assert populated["budgets"]["total"] == 1
    assert populated["fallbacks"]["total"] == 1
    assert populated["eval_runs"]["total"] == 2
    assert populated["pii"]["total"] == 1


def test_export_serialization_is_deterministic_sorted_and_indented() -> None:
    store = _populated_store()
    reversed_store = InMemoryReadStore(
        llm=list(reversed(store.llm)),
        budget=list(reversed(store.budget)),
        runs=list(reversed(store.runs)),
        pii=list(reversed(store.pii)),
    )
    text_a = serialize_export(build_export(store, now=NOW))
    text_b = serialize_export(build_export(reversed_store, now=NOW))

    assert text_a == text_b
    assert text_a.endswith("\n")
    assert text_a.startswith("{\n  ")
    data = json.loads(text_a)
    assert text_a == json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
