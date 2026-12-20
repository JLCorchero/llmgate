"""Veredicto puro, motivos cerrados e intervalo de Wilson del experimento (stub Entrega 1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from llmgate.experiment.domain.policy import ExperimentCriteria
from llmgate.readmodels.domain.views import Verdict

VerdictReason = Literal[
    "missing_repetitions",
    "run_aborted",
    "events_count_mismatch",
    "cost_mismatch",
    "reference_below_min_cases",
    "small_below_min_cases",
    "small_case_gap_exceeded",
    "small_below_min_responses",
    "savings_below_threshold",
    "savings_unavailable",
]


@dataclass(frozen=True)
class ModelSummaryCounts:
    """Recuentos y costes exactos de un modelo para decidir el veredicto."""

    cases_passed: int
    cases_total: int
    responses_correct: int
    responses_total: int
    known_cost_usd: Decimal | None


@dataclass(frozen=True)
class VerdictDecision:
    """Resultado del cálculo puro del veredicto."""

    verdict: Verdict
    reasons: list[VerdictReason]
    savings_ratio: float | None


def wilson_interval(successes: int, total: int, confidence: float = 0.95) -> tuple[float, float]:
    """Stub: devuelve (0.0, 0.0)."""
    del successes, total, confidence
    return (0.0, 0.0)


def compute_verdict(
    small: ModelSummaryCounts,
    reference: ModelSummaryCounts,
    criteria: ExperimentCriteria,
    *,
    missing_repetitions: bool = False,
    run_aborted: bool = False,
    events_count_matched: bool = True,
    cost_matched: bool = True,
) -> VerdictDecision:
    """Stub: devuelve siempre `INCONCLUSIVE` sin motivos."""
    del (
        small,
        reference,
        criteria,
        missing_repetitions,
        run_aborted,
        events_count_matched,
        cost_matched,
    )
    return VerdictDecision(verdict="INCONCLUSIVE", reasons=[], savings_ratio=None)
