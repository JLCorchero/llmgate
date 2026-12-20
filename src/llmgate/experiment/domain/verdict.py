"""Veredicto puro, motivos cerrados e intervalo de Wilson del experimento."""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from statistics import NormalDist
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

_INCONCLUSIVE_REASONS: frozenset[str] = frozenset(
    {
        "missing_repetitions",
        "run_aborted",
        "events_count_mismatch",
        "cost_mismatch",
        "reference_below_min_cases",
    }
)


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
    """Calcula el intervalo de confianza de Wilson para una proporción."""
    if total <= 0:
        return (0.0, 0.0)
    z = NormalDist().inv_cdf((1.0 + confidence) / 2.0)
    z2 = z * z
    n = float(total)
    p = successes / n
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    return (max(0.0, center - margin), min(1.0, center + margin))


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
    """Calcula el veredicto del experimento con aritmética exacta en `Decimal`."""
    reasons: list[VerdictReason] = []
    if missing_repetitions:
        reasons.append("missing_repetitions")
    if run_aborted:
        reasons.append("run_aborted")
    if not events_count_matched:
        reasons.append("events_count_mismatch")
    if not cost_matched:
        reasons.append("cost_mismatch")
    if reference.cases_passed < criteria.reference_min_cases:
        reasons.append("reference_below_min_cases")

    if small.cases_passed < criteria.small_min_cases:
        reasons.append("small_below_min_cases")
    if reference.cases_passed - small.cases_passed > criteria.small_max_case_gap:
        reasons.append("small_case_gap_exceeded")
    if small.responses_correct < criteria.small_min_responses:
        reasons.append("small_below_min_responses")

    savings_ratio: float | None = None
    if (
        small.cases_passed > 0
        and reference.cases_passed > 0
        and small.known_cost_usd is not None
        and reference.known_cost_usd is not None
        and reference.known_cost_usd > 0
    ):
        small_cps = small.known_cost_usd / Decimal(small.cases_passed)
        ref_cps = reference.known_cost_usd / Decimal(reference.cases_passed)
        savings_dec = Decimal("1") - (small_cps / ref_cps)
        savings_ratio = float(savings_dec)
        # Comparación cruzada exacta en Decimal sin error de redondeo en la división.
        max_small_term = (Decimal("1") - criteria.min_savings_ratio) * (
            reference.known_cost_usd * Decimal(small.cases_passed)
        )
        if small.known_cost_usd * Decimal(reference.cases_passed) > max_small_term:
            reasons.append("savings_below_threshold")
    else:
        reasons.append("savings_unavailable")

    if any(reason in _INCONCLUSIVE_REASONS for reason in reasons):
        verdict: Verdict = "INCONCLUSIVE"
    elif reasons:
        verdict = "FAIL"
    else:
        verdict = "PASS"

    return VerdictDecision(verdict=verdict, reasons=reasons, savings_ratio=savings_ratio)
