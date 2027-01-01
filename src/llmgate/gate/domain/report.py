"""Comparación con la línea base, veredicto del canary e informe del gate (dominio puro, T2b).

No contiene ningún campo de texto libre del modelo ni del prompt renderizado (contrato de T6).
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from llmgate.gate.domain.canary import CaseResult
from llmgate.gate.domain.verdict import Verdict


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CanarySummary(_Strict):
    """Resumen de una ejecución del canary."""

    results: list[CaseResult]
    charged_usd: float
    aborted_reason: str | None

    @property
    def passed_count(self) -> int:
        return sum(1 for result in self.results if result.passed)

    @property
    def has_infra_error(self) -> bool:
        if self.aborted_reason is not None:
            return True
        return any(result.status == "infra_error" for result in self.results)


class Baseline(_Strict):
    """Línea base de `main`: métricas PII en [0, 1] y estado de cada caso del canary."""

    pii_metrics: dict[str, float]
    case_status: dict[str, bool]

    @field_validator("pii_metrics")
    @classmethod
    def _in_unit_interval(cls, metrics: dict[str, float]) -> dict[str, float]:
        for name, value in metrics.items():
            if not 0 <= value <= 1:
                raise ValueError(f"la métrica {name} debe estar en [0, 1]")
        return metrics


class Tolerance(_Strict):
    """Tolerancias de `policies/gate.yaml` → `regression_tolerance`."""

    pii_metrics_pp: float = Field(ge=0)
    canary_cases: int = Field(ge=0)


class Comparison(_Strict):
    """Diferencias frente a la línea base."""

    absolute_only: bool
    metric_deltas: dict[str, float]
    metric_regressions: list[str]
    newly_failing_cases: list[str]
    within_tolerance: bool


def compare_with_baseline(
    pii_metrics: dict[str, float],
    summary: CanarySummary,
    baseline: Baseline | None,
    tolerance: Tolerance,
) -> Comparison:
    """Compara la medición con `main`. Sin línea base, solo aplican los umbrales absolutos."""
    base_metrics = baseline.pii_metrics if baseline is not None else {}
    base_status = baseline.case_status if baseline is not None else {}

    deltas: dict[str, float] = {}
    regressions: list[str] = []
    for name, base in base_metrics.items():
        if name not in pii_metrics:
            # Una métrica de la base que falta en la medición cuenta como regresión.
            regressions.append(name)
            continue
        actual = pii_metrics[name]
        deltas[name] = (actual - base) * 100
        # round evita que el ruido de coma flotante convierta una caída exacta en regresión.
        drop_pp = round((base - actual) * 100, 9)
        if drop_pp > tolerance.pii_metrics_pp:
            regressions.append(name)

    current = {result.case_id: result.passed for result in summary.results}
    newly_failing = [
        case_id
        for case_id, was_passing in base_status.items()
        if was_passing and not current.get(case_id, False)
    ]
    within = not regressions and len(newly_failing) <= tolerance.canary_cases
    return Comparison(
        absolute_only=baseline is None,
        metric_deltas=deltas,
        metric_regressions=regressions,
        newly_failing_cases=newly_failing,
        within_tolerance=within,
    )


def canary_verdict(summary: CanarySummary, min_cases_pass: int, comparison: Comparison) -> Verdict:
    """FAIL si hay fallo crítico; INCONCLUSIVE si falla la infra; si no, umbral y tolerancia."""
    if any(result.critical_failures for result in summary.results):
        return Verdict.FAIL
    if summary.has_infra_error:
        return Verdict.INCONCLUSIVE
    if summary.passed_count >= min_cases_pass and comparison.within_tolerance:
        return Verdict.PASS
    return Verdict.FAIL


_REASON_RE = re.compile(r"^[a-z0-9_:]+$")


class AdversarialSummary(_Strict):
    """Resumen numérico del conjunto adversarial (sin textos)."""

    false_friend_fp: int = Field(ge=0)
    variant_recall: dict[str, float]


class GateReport(_Strict):
    """Informe mínimo del gate. Sin texto libre del modelo ni del prompt."""

    verdict: Verdict
    exit_code: int
    prompt_versions: dict[str, str]
    deterministic_failures: list[str]
    canary: CanarySummary | None
    comparison: Comparison | None
    cost_worst_case_usd: float
    reasons: list[str] = Field(default_factory=list)
    adversarial: AdversarialSummary | None = None
    pii_metrics: dict[str, float] = Field(default_factory=dict)

    @field_validator("reasons")
    @classmethod
    def _normalized_reasons(cls, items: list[str]) -> list[str]:
        for item in items:
            if not _REASON_RE.fullmatch(item):
                raise ValueError(f"motivo no normalizado en GateReport.reasons: {item!r}")
        return items
