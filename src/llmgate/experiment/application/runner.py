"""Ejecución, estimación y conciliación del experimento de ahorro (stub Entrega 1)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from llmgate.experiment.domain.policy import ExperimentPolicy
from llmgate.experiment.domain.report import ExperimentReport, ReconciliationSummary
from llmgate.experiment.ports import (
    EXPERIMENT_KEY_ALIAS,
    ExperimentEvent,
    ExperimentEventReader,
    KeySpendReader,
)
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.ports import BudgetRegistry, KeyIssuer
from llmgate.gate.domain.canary import CanarySuite
from llmgate.gate.domain.prompts import PromptSpec
from llmgate.gate.ports import LlmClient, PiiScanner
from llmgate.readmodels.domain.views import (
    ExperimentModel,
    ExperimentResult,
    Origin,
)

COST_TOLERANCE_USD = Decimal("1e-9")


@dataclass(frozen=True)
class ModelEstimate:
    """Estimación sin red de un modelo del experimento."""

    model: str
    calls: int
    worst_case_usd: Decimal
    worst_case_with_relaunches_usd: Decimal


@dataclass(frozen=True)
class ExperimentEstimate:
    """Estimación total del experimento sin red."""

    small: ModelEstimate
    reference: ModelEstimate
    total_worst_case_usd: Decimal
    total_worst_case_with_relaunches_usd: Decimal


@dataclass(frozen=True)
class ExperimentDeps:
    """Dependencias inyectadas para ejecutar el experimento."""

    policy: ExperimentPolicy
    suite: CanarySuite
    prompts: dict[str, PromptSpec]
    llm_client: LlmClient
    event_reader: ExperimentEventReader
    spend_reader: KeySpendReader
    scanner: PiiScanner
    validate_schema: Callable[[Any, dict[str, Any]], list[str]]
    origin: Origin
    commit_sha: str
    started_at: datetime
    key_alias: str = EXPERIMENT_KEY_ALIAS
    wait_timeout_s: float = 30.0
    poll_interval_s: float = 0.25
    monotonic: Callable[[], float] | None = None
    sleep: Callable[[float], None] | None = None


def estimate_experiment(
    policy: ExperimentPolicy,
    suite: CanarySuite,
    prompts: dict[str, PromptSpec],
) -> ExperimentEstimate:
    """Stub: devuelve ceros."""
    del suite, prompts
    zero_small = ModelEstimate(
        model=policy.models.small.name,
        calls=0,
        worst_case_usd=Decimal("0"),
        worst_case_with_relaunches_usd=Decimal("0"),
    )
    zero_ref = ModelEstimate(
        model=policy.models.reference.name,
        calls=0,
        worst_case_usd=Decimal("0"),
        worst_case_with_relaunches_usd=Decimal("0"),
    )
    return ExperimentEstimate(
        small=zero_small,
        reference=zero_ref,
        total_worst_case_usd=Decimal("0"),
        total_worst_case_with_relaunches_usd=Decimal("0"),
    )


def reconcile(
    event_reader: ExperimentEventReader,
    spend_reader: KeySpendReader,
    *,
    since: datetime,
    key_alias: str,
    expected_attempts: int,
    expected_models: frozenset[str] | None = None,
    wait_timeout_s: float = 30.0,
    poll_interval_s: float = 0.25,
    tolerance_usd: Decimal = COST_TOLERANCE_USD,
    monotonic: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> tuple[ReconciliationSummary, list[ExperimentEvent]]:
    """Stub: no concilia y devuelve lista vacía de eventos."""
    del (
        event_reader,
        spend_reader,
        since,
        key_alias,
        expected_models,
        wait_timeout_s,
        poll_interval_s,
        tolerance_usd,
        monotonic,
        sleep,
    )
    summary = ReconciliationSummary(
        ok=False,
        expected_attempts=expected_attempts,
        events_count=0,
        known_cost_sum_usd=None,
        litellm_spend_usd=None,
        unknown_cost_attempts=0,
        reasons=["events_count_mismatch"],
    )
    return summary, []


def run_experiment(deps: ExperimentDeps) -> ExperimentReport:
    """Stub: no llama al cliente y devuelve un informe vacío `INCONCLUSIVE`."""
    empty_small = ExperimentModel(
        model=deps.policy.models.small.name,
        cases_passed=0,
        cases_total=len(deps.suite.cases),
        case_rate_low=0.0,
        case_rate_high=0.0,
        responses_correct=0,
        responses_total=0,
        attempts=0,
        relaunched=0,
        known_cost_usd=None,
        unknown_costs=[],
        cost_per_case_usd=None,
        cost_per_solved_case_usd=None,
    )
    empty_ref = ExperimentModel(
        model=deps.policy.models.reference.name,
        cases_passed=0,
        cases_total=len(deps.suite.cases),
        case_rate_low=0.0,
        case_rate_high=0.0,
        responses_correct=0,
        responses_total=0,
        attempts=0,
        relaunched=0,
        known_cost_usd=None,
        unknown_costs=[],
        cost_per_case_usd=None,
        cost_per_solved_case_usd=None,
    )
    result = ExperimentResult(
        origin=deps.origin,
        occurred_at=deps.started_at,
        commit_sha=deps.commit_sha,
        verdict="INCONCLUSIVE",
        small=empty_small,
        reference=empty_ref,
        savings_ratio=None,
    )
    recon = ReconciliationSummary(
        ok=False,
        expected_attempts=0,
        events_count=0,
        known_cost_sum_usd=None,
        litellm_spend_usd=None,
        unknown_cost_attempts=0,
        reasons=[],
    )
    return ExperimentReport(
        result=result,
        verdict_reasons=[],
        reconciliation=recon,
        stopped_reason=None,
        cases=[],
        attempts=[],
    )


@dataclass(frozen=True)
class OrchestrationDeps:
    """Dependencias para ejecutar el ciclo completo del experimento con clave efímera."""

    policy: ExperimentPolicy
    suite: CanarySuite
    prompts: dict[str, PromptSpec]
    catalog: ModelCatalog
    key_issuer: KeyIssuer
    budget_registry: BudgetRegistry
    client_factory: Callable[[str], LlmClient]
    event_reader: ExperimentEventReader
    spend_reader: KeySpendReader
    scanner: PiiScanner
    validate_schema: Callable[[Any, dict[str, Any]], list[str]]
    commit_sha: str
    started_at: datetime
    confirm_real_spend: bool = False
    key_alias: str = EXPERIMENT_KEY_ALIAS
    wait_timeout_s: float = 30.0
    poll_interval_s: float = 0.25
    monotonic: Callable[[], float] | None = None
    sleep: Callable[[float], None] | None = None


@dataclass(frozen=True)
class OrchestrationResult:
    """Resultado del caso de uso completo: código de salida, error fijo e informe."""

    exit_code: int
    report: ExperimentReport | None
    error_code: str | None = None
    key_delete_error: str | None = None


def execute_experiment(deps: OrchestrationDeps) -> OrchestrationResult:
    """Stub: no comprueba el catálogo, no crea la clave ni ejecuta el experimento."""
    del deps
    return OrchestrationResult(exit_code=0, report=None, error_code=None, key_delete_error=None)
