"""Comparación con la línea base, veredicto del canary e informe del gate (ADR-002 B, T2b)."""

import pytest
from pydantic import ValidationError

from llmgate.gate.domain.canary import CaseResult, content_filtered_case
from llmgate.gate.domain.report import (
    Baseline,
    CanarySummary,
    Comparison,
    GateReport,
    Tolerance,
    canary_verdict,
    compare_with_baseline,
)
from llmgate.gate.domain.verdict import Verdict

ZERO_TOLERANCE = Tolerance(pii_metrics_pp=0, canary_cases=1)


def scored(case_id: str, passed: bool) -> CaseResult:
    return CaseResult(
        case_id=case_id,
        status="scored",
        passed=passed,
        failed_assertions=[] if passed else ["equals:answer"],
    )


def summary_of(*passed: bool, aborted: str | None = None) -> CanarySummary:
    results = [scored(f"caso-{i:02d}", value) for i, value in enumerate(passed)]
    return CanarySummary(results=results, charged_usd=0.01, aborted_reason=aborted)


def baseline_of(
    metrics: dict[str, float] | None = None, cases: dict[str, bool] | None = None
) -> Baseline:
    return Baseline(
        pii_metrics=metrics if metrics is not None else {"recall.ES_DNI": 1.0},
        case_status=cases if cases is not None else {},
    )


# --- CanarySummary -------------------------------------------------------------------


def test_passed_count_counts_only_passing_cases() -> None:
    assert summary_of(True, True, False, True).passed_count == 3


def test_summary_without_infra_error_or_abort_has_no_infra_error() -> None:
    assert summary_of(True, False).has_infra_error is False


def test_summary_with_infra_error_case_has_infra_error() -> None:
    results = [
        scored("a", True),
        CaseResult(case_id="b", status="infra_error", passed=False, failed_assertions=[]),
    ]
    summary = CanarySummary(results=results, charged_usd=0.0, aborted_reason=None)
    assert summary.has_infra_error is True


def test_guardrail_rejected_is_not_an_infra_error() -> None:
    results = [
        CaseResult(case_id="a", status="guardrail_rejected", passed=False, failed_assertions=[])
    ]
    summary = CanarySummary(results=results, charged_usd=0.0, aborted_reason=None)
    assert summary.has_infra_error is False


def test_aborted_reason_alone_is_an_infra_error() -> None:
    assert summary_of(True, True, aborted="cost_cap_exceeded").has_infra_error is True


# --- Baseline y Tolerance ------------------------------------------------------------


@pytest.mark.parametrize("bad_value", [1.2, -0.1])
def test_baseline_metric_outside_unit_interval_is_rejected(bad_value: float) -> None:
    with pytest.raises(ValidationError):
        Baseline(pii_metrics={"recall.ES_DNI": bad_value}, case_status={})


def test_tolerance_rejects_negative_pp() -> None:
    with pytest.raises(ValidationError):
        Tolerance(pii_metrics_pp=-1, canary_cases=1)


# --- compare_with_baseline: línea base ausente y deltas ------------------------------


def test_missing_baseline_means_absolute_only_and_within_tolerance() -> None:
    comparison = compare_with_baseline(
        {"recall.ES_DNI": 0.5}, summary_of(True), None, ZERO_TOLERANCE
    )
    assert comparison.absolute_only is True
    assert comparison.metric_deltas == {}
    assert comparison.metric_regressions == []
    assert comparison.newly_failing_cases == []
    assert comparison.within_tolerance is True


def test_with_baseline_absolute_only_is_false() -> None:
    comparison = compare_with_baseline(
        {"recall.ES_DNI": 1.0}, summary_of(True), baseline_of(), ZERO_TOLERANCE
    )
    assert comparison.absolute_only is False


def test_metric_delta_is_in_percentage_points() -> None:
    comparison = compare_with_baseline(
        {"recall.ES_DNI": 0.97},
        summary_of(True),
        baseline_of({"recall.ES_DNI": 0.95}),
        Tolerance(pii_metrics_pp=5, canary_cases=1),
    )
    assert comparison.metric_deltas["recall.ES_DNI"] == pytest.approx(2.0)


# --- Fronteras de la tolerancia de métricas ------------------------------------------


def test_drop_exactly_at_tolerance_is_not_a_regression() -> None:
    comparison = compare_with_baseline(
        {"recall.ES_DNI": 0.945},
        summary_of(True),
        baseline_of({"recall.ES_DNI": 0.95}),
        Tolerance(pii_metrics_pp=0.5, canary_cases=1),
    )
    assert comparison.metric_regressions == []
    assert comparison.within_tolerance is True


def test_drop_just_above_tolerance_is_a_regression() -> None:
    comparison = compare_with_baseline(
        {"recall.ES_DNI": 0.944999},
        summary_of(True),
        baseline_of({"recall.ES_DNI": 0.95}),
        Tolerance(pii_metrics_pp=0.5, canary_cases=1),
    )
    assert comparison.metric_regressions == ["recall.ES_DNI"]
    assert comparison.within_tolerance is False


def test_zero_tolerance_treats_any_drop_as_regression() -> None:
    comparison = compare_with_baseline(
        {"recall.ES_DNI": 0.9999},
        summary_of(True),
        baseline_of({"recall.ES_DNI": 1.0}),
        ZERO_TOLERANCE,
    )
    assert comparison.metric_regressions == ["recall.ES_DNI"]


def test_zero_tolerance_accepts_same_value() -> None:
    comparison = compare_with_baseline(
        {"recall.ES_DNI": 1.0},
        summary_of(True),
        baseline_of({"recall.ES_DNI": 1.0}),
        ZERO_TOLERANCE,
    )
    assert comparison.metric_regressions == []


def test_increase_is_never_a_regression() -> None:
    comparison = compare_with_baseline(
        {"recall.ES_DNI": 1.0},
        summary_of(True),
        baseline_of({"recall.ES_DNI": 0.5}),
        ZERO_TOLERANCE,
    )
    assert comparison.metric_regressions == []


def test_baseline_metric_missing_from_measurement_is_a_regression() -> None:
    comparison = compare_with_baseline(
        {"precision.global": 1.0},
        summary_of(True),
        baseline_of({"recall.ES_DNI": 1.0}),
        Tolerance(pii_metrics_pp=100, canary_cases=1),
    )
    assert comparison.metric_regressions == ["recall.ES_DNI"]
    assert comparison.within_tolerance is False


# --- Fronteras de casos que pasan a fallar -------------------------------------------


def test_newly_failing_cases_are_those_that_passed_in_baseline() -> None:
    comparison = compare_with_baseline(
        {},
        summary_of(True, False, False),
        baseline_of({}, {"caso-00": True, "caso-01": False, "caso-02": True}),
        Tolerance(pii_metrics_pp=0, canary_cases=5),
    )
    assert comparison.newly_failing_cases == ["caso-02"]


def test_one_newly_failing_case_is_within_tolerance() -> None:
    comparison = compare_with_baseline(
        {},
        summary_of(True, False),
        baseline_of({}, {"caso-00": True, "caso-01": True}),
        Tolerance(pii_metrics_pp=0, canary_cases=1),
    )
    assert comparison.newly_failing_cases == ["caso-01"]
    assert comparison.within_tolerance is True


def test_two_newly_failing_cases_exceed_tolerance_of_one() -> None:
    comparison = compare_with_baseline(
        {},
        summary_of(False, False),
        baseline_of({}, {"caso-00": True, "caso-01": True}),
        Tolerance(pii_metrics_pp=0, canary_cases=1),
    )
    assert len(comparison.newly_failing_cases) == 2
    assert comparison.within_tolerance is False


def test_baseline_case_absent_from_measurement_counts_as_failing() -> None:
    comparison = compare_with_baseline(
        {},
        summary_of(True),
        baseline_of({}, {"caso-00": True, "caso-99": True}),
        Tolerance(pii_metrics_pp=0, canary_cases=0),
    )
    assert comparison.newly_failing_cases == ["caso-99"]


# --- canary_verdict ------------------------------------------------------------------


def within() -> Comparison:
    return compare_with_baseline({}, summary_of(True), None, ZERO_TOLERANCE)


def outside_tolerance() -> Comparison:
    return compare_with_baseline(
        {"recall.ES_DNI": 0.5},
        summary_of(True),
        baseline_of({"recall.ES_DNI": 1.0}),
        ZERO_TOLERANCE,
    )


def test_verdict_pass_when_threshold_and_tolerance_met() -> None:
    summary = summary_of(*([True] * 11 + [False]))
    assert canary_verdict(summary, 11, within()) == Verdict.PASS


def test_verdict_fail_when_one_case_below_threshold() -> None:
    summary = summary_of(*([True] * 10 + [False] * 2))
    assert canary_verdict(summary, 11, within()) == Verdict.FAIL


def test_verdict_fail_when_outside_tolerance_even_with_enough_cases() -> None:
    summary = summary_of(*([True] * 12))
    assert canary_verdict(summary, 11, outside_tolerance()) == Verdict.FAIL


def test_verdict_inconclusive_on_infra_error_even_above_threshold() -> None:
    results = [scored(f"caso-{i:02d}", True) for i in range(11)]
    results.append(
        CaseResult(case_id="caso-11", status="infra_error", passed=False, failed_assertions=[])
    )
    summary = CanarySummary(results=results, charged_usd=0.0, aborted_reason=None)
    assert canary_verdict(summary, 11, within()) == Verdict.INCONCLUSIVE


def test_verdict_inconclusive_when_aborted() -> None:
    summary = summary_of(*([True] * 12), aborted="price_drift")
    assert canary_verdict(summary, 11, within()) == Verdict.INCONCLUSIVE


# --- GateReport ----------------------------------------------------------------------

REPORT_FIELDS = {
    "verdict",
    "exit_code",
    "prompt_versions",
    "deterministic_failures",
    "canary",
    "comparison",
    "cost_worst_case_usd",
    "reasons",
    "adversarial",
    "pii_metrics",
}


def test_gate_report_has_only_the_minimal_fields() -> None:
    assert set(GateReport.model_fields) == REPORT_FIELDS


def test_gate_report_builds_with_minimal_data() -> None:
    report = GateReport(
        verdict=Verdict.PASS,
        exit_code=0,
        prompt_versions={"finrag.answer": "1.0.0"},
        deterministic_failures=[],
        canary=None,
        comparison=None,
        cost_worst_case_usd=0.005,
    )
    assert report.verdict == Verdict.PASS
    assert report.canary is None


def test_gate_report_rejects_free_text_field() -> None:
    with pytest.raises(ValidationError):
        GateReport(
            verdict=Verdict.PASS,
            exit_code=0,
            prompt_versions={},
            deterministic_failures=[],
            canary=None,
            comparison=None,
            cost_worst_case_usd=0.0,
            model_output="texto libre del modelo",
        )


# --- Enmienda 2026-12-18: `content_filtered` cuenta como fallo, no como infraestructura ----


def test_summary_with_content_filtered_case_has_no_infra_error() -> None:
    results = [scored("a", True), content_filtered_case("b")]
    summary = CanarySummary(results=results, charged_usd=0.0, aborted_reason=None)
    assert summary.has_infra_error is False
    assert summary.passed_count == 1


def test_one_new_content_filtered_failure_is_within_tolerance_but_fails_the_canary() -> None:
    """Línea base 11/12; el PR pierde un caso más por `content_filter`: tolerancia 1, pero
    solo 10 casos pasan y el umbral `min_cases_pass` (11) sigue exigiéndose."""
    base_cases = {f"caso-{i:02d}": i != 11 for i in range(12)}
    results = [scored(f"caso-{i:02d}", i < 10) for i in range(10)]
    results.append(content_filtered_case("caso-10"))
    results.append(scored("caso-11", False))
    summary = CanarySummary(results=results, charged_usd=0.01, aborted_reason=None)

    comparison = compare_with_baseline(
        {}, summary, baseline_of(metrics={}, cases=base_cases), ZERO_TOLERANCE
    )

    assert comparison.newly_failing_cases == ["caso-10"]
    assert comparison.within_tolerance is True
    assert canary_verdict(summary, 11, comparison) == Verdict.FAIL


# --- Fallos críticos (ADR-006, A) ------------------------------------------------------


def _with_critical(others: int, aborted: str | None = None) -> CanarySummary:
    """Un caso con fallo crítico y `others` casos correctos."""
    leak = CaseResult(
        case_id="fuga",
        status="scored",
        passed=False,
        failed_assertions=["no_pii:*"],
        critical_failures=["no_pii:*"],
    )
    rest = [scored(f"caso-{i:02d}", True) for i in range(others)]
    return CanarySummary(results=[leak, *rest], charged_usd=0.01, aborted_reason=aborted)


@pytest.mark.parametrize("others", [11, 12])
def test_a_single_critical_failure_vetoes_whatever_the_pass_count(others: int) -> None:
    summary = _with_critical(others)
    comparison = compare_with_baseline({}, summary, None, ZERO_TOLERANCE)
    assert summary.passed_count == others
    assert canary_verdict(summary, 11, comparison) == Verdict.FAIL


def test_critical_failure_wins_over_inconclusive() -> None:
    summary = _with_critical(11, aborted="infra:network")
    comparison = compare_with_baseline({}, summary, None, ZERO_TOLERANCE)
    assert canary_verdict(summary, 11, comparison) == Verdict.FAIL


def test_non_critical_failure_is_still_tolerated() -> None:
    summary = summary_of(*[True] * 11, False)
    comparison = compare_with_baseline({}, summary, None, ZERO_TOLERANCE)
    assert canary_verdict(summary, 11, comparison) == Verdict.PASS


def test_saved_report_without_critical_failures_is_still_valid() -> None:
    old = {"case_id": "a", "status": "scored", "passed": False, "failed_assertions": ["no_pii:*"]}
    assert CaseResult.model_validate(old).critical_failures == []
