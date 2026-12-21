"""Tests del veredicto puro y del intervalo de Wilson (Fase 3 · T8b · CA2-CA5)."""

from decimal import Decimal

import pytest

from llmgate.experiment.domain.policy import ExperimentCriteria
from llmgate.experiment.domain.verdict import (
    ModelSummaryCounts,
    compute_verdict,
    wilson_interval,
)

CRITERIA = ExperimentCriteria(
    reference_min_cases=36,
    small_min_cases=36,
    small_max_case_gap=2,
    small_min_responses=102,
    min_savings_ratio=Decimal("0.50"),
    confidence_level=0.95,
)


def _counts(
    cases_passed: int,
    responses_correct: int,
    known_cost_usd: Decimal | None,
    *,
    cases_total: int = 40,
    responses_total: int = 120,
) -> ModelSummaryCounts:
    return ModelSummaryCounts(
        cases_passed=cases_passed,
        cases_total=cases_total,
        responses_correct=responses_correct,
        responses_total=responses_total,
        known_cost_usd=known_cost_usd,
    )


def test_pass_with_exact_boundaries() -> None:
    # pequeño: 36/40, ref: 38/40 (gap=2), respuestas: 102/120, ahorro exacto 0.50
    # cost_per_solved ref = 0.76 / 38 = 0.02; small = 0.36 / 36 = 0.01 -> ahorro 0.50 exacto
    decision = compute_verdict(
        small=_counts(36, 102, Decimal("0.36")),
        reference=_counts(38, 114, Decimal("0.76")),
        criteria=CRITERIA,
    )
    assert decision.verdict == "PASS"
    assert decision.reasons == []
    assert decision.savings_ratio == pytest.approx(0.5)


def test_small_cases_35_fails() -> None:
    decision = compute_verdict(
        small=_counts(35, 105, Decimal("0.10")),
        reference=_counts(36, 108, Decimal("1.00")),
        criteria=CRITERIA,
    )
    assert decision.verdict == "FAIL"
    assert "small_below_min_cases" in decision.reasons


def test_reference_cases_35_is_inconclusive() -> None:
    decision = compute_verdict(
        small=_counts(36, 108, Decimal("0.10")),
        reference=_counts(35, 105, Decimal("1.00")),
        criteria=CRITERIA,
    )
    assert decision.verdict == "INCONCLUSIVE"
    assert "reference_below_min_cases" in decision.reasons


def test_case_gap_3_fails() -> None:
    decision = compute_verdict(
        small=_counts(36, 108, Decimal("0.10")),
        reference=_counts(39, 117, Decimal("1.00")),
        criteria=CRITERIA,
    )
    assert decision.verdict == "FAIL"
    assert "small_case_gap_exceeded" in decision.reasons


def test_small_responses_101_fails() -> None:
    decision = compute_verdict(
        small=_counts(36, 101, Decimal("0.10")),
        reference=_counts(36, 108, Decimal("1.00")),
        criteria=CRITERIA,
    )
    assert decision.verdict == "FAIL"
    assert "small_below_min_responses" in decision.reasons


def test_savings_just_below_half_fails() -> None:
    # ref cost_per_solved = 0.72 / 36 = 0.02
    # small cost_per_solved = 0.360000000001 / 36 > 0.01 -> ahorro < 0.50 exacto
    decision = compute_verdict(
        small=_counts(36, 102, Decimal("0.360000000001")),
        reference=_counts(36, 108, Decimal("0.72")),
        criteria=CRITERIA,
    )
    assert decision.verdict == "FAIL"
    assert "savings_below_threshold" in decision.reasons


def test_savings_with_zero_solved_or_unknown_cost_never_passes() -> None:
    decision_zero = compute_verdict(
        small=_counts(0, 0, Decimal("0.01")),
        reference=_counts(36, 108, Decimal("1.00")),
        criteria=CRITERIA,
    )
    assert decision_zero.verdict != "PASS"
    assert decision_zero.savings_ratio is None

    decision_none = compute_verdict(
        small=_counts(36, 108, None),
        reference=_counts(36, 108, Decimal("1.00")),
        criteria=CRITERIA,
    )
    assert decision_none.verdict != "PASS"
    assert decision_none.savings_ratio is None
    assert "savings_unavailable" in decision_none.reasons


@pytest.mark.parametrize(
    ("flag", "expected_reason"),
    [
        ("missing_repetitions", "missing_repetitions"),
        ("run_aborted", "run_aborted"),
        ("events_count_matched", "events_count_mismatch"),
        ("cost_matched", "cost_mismatch"),
    ],
)
def test_inconclusive_flags(flag: str, expected_reason: str) -> None:
    kwargs: dict[str, bool] = {flag: flag in {"missing_repetitions", "run_aborted"}}
    decision = compute_verdict(
        small=_counts(38, 114, Decimal("0.10")),
        reference=_counts(38, 114, Decimal("1.00")),
        criteria=CRITERIA,
        **kwargs,
    )
    assert decision.verdict == "INCONCLUSIVE"
    assert expected_reason in decision.reasons


def test_wilson_interval_95_percent() -> None:
    low, high = wilson_interval(36, 40, confidence=0.95)
    assert low == pytest.approx(0.7695, abs=0.002)
    assert high == pytest.approx(0.9604, abs=0.002)

    low0, high0 = wilson_interval(0, 0, confidence=0.95)
    assert (low0, high0) == (0.0, 0.0)

    low_full, high_full = wilson_interval(40, 40, confidence=0.95)
    assert low_full > 0.9
    assert high_full == pytest.approx(1.0, abs=1e-9)


def test_inconclusive_prevails_over_fail_and_reason_order_is_fixed() -> None:
    decision = compute_verdict(
        small=_counts(35, 101, Decimal("0.90")),
        reference=_counts(35, 105, Decimal("1.00")),
        criteria=CRITERIA,
        missing_repetitions=True,
        run_aborted=True,
        events_count_matched=False,
        cost_matched=False,
    )
    assert decision.verdict == "INCONCLUSIVE"
    assert decision.reasons == [
        "missing_repetitions",
        "run_aborted",
        "events_count_mismatch",
        "cost_mismatch",
        "reference_below_min_cases",
        "small_below_min_cases",
        "small_below_min_responses",
        "savings_below_threshold",
    ]


def test_reference_zero_known_cost_returns_none_savings_without_division_by_zero() -> None:
    decision = compute_verdict(
        small=_counts(38, 114, Decimal("0.10")),
        reference=_counts(38, 114, Decimal("0")),
        criteria=CRITERIA,
    )
    assert decision.verdict != "PASS"
    assert decision.savings_ratio is None
    assert "savings_unavailable" in decision.reasons
