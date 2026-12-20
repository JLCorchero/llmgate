"""Informe determinista del experimento de ahorro (sin textos libres)."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from llmgate.experiment.domain.policy import ModelRole
from llmgate.experiment.domain.verdict import VerdictReason
from llmgate.readmodels.domain.views import ExperimentResult

OutcomeKind = Literal[
    "response",
    "content_filtered",
    "guardrail_rejection",
    "infra_provider",
    "infra_network",
    "infra_upstream",
    "infra_budget",
    "infra_auth",
    "prompt_contract_error",
    "budget_cap",
]

RepetitionStatus = Literal[
    "scored",
    "content_filtered",
    "guardrail_rejected",
    "missing",
    "aborted",
]

StoppedReason = Literal[
    "cost_cap",
    "price_drift",
    "infra_budget",
    "infra_auth",
    "prompt_contract_error",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AttemptRecord(_Strict):
    """Registro mínimo de un intento; nunca contiene prompts, respuestas ni errores en bruto."""

    model_role: ModelRole
    model_name: str
    case_id: str
    repetition: int
    attempt: int
    outcome_kind: OutcomeKind


class CaseRepetitionReport(_Strict):
    """Resultado de una repetición de un caso para un modelo."""

    case_id: str
    model_role: ModelRole
    repetition: int
    status: RepetitionStatus
    passed: bool
    failed_assertions: list[str]
    attempts: int
    relaunched: int


class ReconciliationSummary(_Strict):
    """Resultado de conciliar `llm_events` frente al gasto de la clave en LiteLLM."""

    ok: bool
    expected_attempts: int
    events_count: int
    known_cost_sum_usd: Decimal | None
    litellm_spend_usd: Decimal | None
    unknown_cost_attempts: int
    reasons: list[VerdictReason]


class ExperimentReport(_Strict):
    """Informe JSON completo y determinista del experimento."""

    result: ExperimentResult
    verdict_reasons: list[VerdictReason]
    reconciliation: ReconciliationSummary
    stopped_reason: StoppedReason | None
    cases: list[CaseRepetitionReport]
    attempts: list[AttemptRecord]


def to_deterministic_json(report: ExperimentReport) -> str:
    """Serializa el informe de forma determinista sin exponer textos libres."""
    return report.model_dump_json(indent=2) + "\n"
