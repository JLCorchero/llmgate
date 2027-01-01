"""Caso de uso `run_gate`: orquesta gate determinista, canary secuencial y línea base (T5)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from llmgate.gate.domain.canary import (
    CanarySuite,
    CaseResult,
    ScoringTools,
    content_filtered_case,
    infra_error_case,
    rejected_case,
    score_case,
)
from llmgate.gate.domain.cost import CostBreaker, estimate_call
from llmgate.gate.domain.outcome import (
    ContentFiltered,
    GuardrailRejection,
    InfraError,
    LlmRequest,
    PromptContractError,
    Response,
)
from llmgate.gate.domain.policy import GatePolicy
from llmgate.gate.domain.prompts import PromptSpec, check_pricing, check_versioning
from llmgate.gate.domain.report import (
    AdversarialSummary,
    Baseline,
    CanarySummary,
    GateReport,
    canary_verdict,
    compare_with_baseline,
)
from llmgate.gate.domain.verdict import Verdict, combine, exit_code
from llmgate.gate.ports import (
    BaselineStore,
    LlmClient,
    PiiEvaluator,
    PiiScanner,
    PromptSource,
)

_SCHEMA_NAME_RE = re.compile(r"[^A-Za-z0-9_-]")


@dataclass(frozen=True)
class GateDeps:
    """Dependencias inyectadas del caso de uso `run_gate`."""

    prompt_source: PromptSource
    baseline_store: BaselineStore
    pii_evaluator: PiiEvaluator
    llm_client: LlmClient | None
    scanner: PiiScanner
    validate_schema: Callable[[Any, dict[str, Any]], list[str]]
    policy: GatePolicy
    suite: CanarySuite


def _sanitize_schema_name(prompt_id: str) -> str:
    return _SCHEMA_NAME_RE.sub("_", prompt_id) or "response"


def _render_messages(prompt: PromptSpec, variables: dict[str, str]) -> list[dict[str, str]]:
    return [
        {"role": msg.role, "content": msg.content.format(**variables)} for msg in prompt.template
    ]


def _check_suite(deps: GateDeps, head: dict[str, PromptSpec]) -> list[str]:
    """Límites de la suite y plantillas renderizables, a 0 € y antes de gastar en el canary."""
    failures: list[str] = []
    cases = deps.suite.cases
    if len(cases) > deps.policy.canary.max_cases_total:
        failures.append(f"too_many_cases:{len(cases)}")
    for case in cases:
        if case.max_tokens > deps.policy.canary.max_tokens_per_case:
            failures.append(f"max_tokens_exceeded:{case.id}")
        if case.prompt_id not in head:
            failures.append(f"missing_prompt:{case.id}:{case.prompt_id}")
            continue
        try:
            _render_messages(head[case.prompt_id], case.variables)
        except (KeyError, IndexError, ValueError, AttributeError, TypeError):
            failures.append(f"prompt_render:{case.id}:{case.prompt_id}")
    return failures


def _run_deterministic_checks(
    deps: GateDeps, head: dict[str, PromptSpec], base: dict[str, PromptSpec]
) -> tuple[list[str], dict[str, float], AdversarialSummary]:
    failures: list[str] = []
    failures.extend(check_versioning(base, head).errors)
    failures.extend(check_pricing(head, deps.policy.canary.model_pricing))

    pii_eval = deps.pii_evaluator.evaluate_split("test")
    if not pii_eval.passed:
        failures.extend(pii_eval.failures or ["pii_test_failed"])

    adv_eval = deps.pii_evaluator.evaluate_adversarial()
    if adv_eval.false_friend_fp > deps.policy.adversarial.max_false_positives_false_friends:
        failures.append(f"adversarial_false_friends:{adv_eval.false_friend_fp}")

    failures.extend(_check_suite(deps, head))

    adv_summary = AdversarialSummary(
        false_friend_fp=adv_eval.false_friend_fp,
        variant_recall=adv_eval.variant_recall,
    )
    return failures, pii_eval.metrics, adv_summary


def _run_canary_sequential(
    deps: GateDeps,
    head: dict[str, PromptSpec],
    llm_client: LlmClient,
) -> tuple[CanarySummary, float]:
    cases = deps.suite.cases
    if not cases:
        return CanarySummary(results=[], charged_usd=0.0, aborted_reason=None), 0.0

    first_model = head[cases[0].prompt_id].model
    breaker = CostBreaker(deps.policy.cost_config_for(first_model))
    tools = ScoringTools(
        validate_schema=deps.validate_schema,
        find_pii=deps.scanner.find_pii,
    )

    results: list[CaseResult] = []
    aborted_reason: str | None = None
    cost_worst_case_usd = 0.0

    def _fill_remaining(start_idx: int) -> None:
        for rem in cases[start_idx:]:
            results.append(infra_error_case(rem.id))

    for idx, case in enumerate(cases):
        prompt = head[case.prompt_id]
        messages = _render_messages(prompt, case.variables)
        msg_contents = [m["content"] for m in messages]
        cost_cfg = deps.policy.cost_config_for(prompt.model)
        estimate = estimate_call(
            cost_cfg,
            msg_contents,
            has_schema=bool(prompt.output_schema),
            max_tokens=case.max_tokens,
        )
        reservation = breaker.reserve(estimate)
        if reservation is None:
            aborted_reason = breaker.trip_reason or "cost_cap"
            _fill_remaining(idx)
            break

        cost_worst_case_usd += estimate.worst_case_usd
        outcome = llm_client.complete(
            LlmRequest(
                model=prompt.model,
                messages=messages,
                max_tokens=case.max_tokens,
                temperature=deps.policy.canary.temperature,
                output_schema=prompt.output_schema,
                schema_name=_sanitize_schema_name(prompt.id),
            )
        )

        if isinstance(outcome, Response):
            breaker.settle(reservation, outcome.reported_cost_usd)
            results.append(score_case(case, outcome.content, prompt.output_schema, tools))
        elif isinstance(outcome, ContentFiltered):
            # El canary continúa; el chequeo `breaker.tripped` de abajo sigue aplicando.
            breaker.settle(reservation, outcome.reported_cost_usd)
            results.append(content_filtered_case(case.id))
        elif isinstance(outcome, GuardrailRejection):
            breaker.settle(reservation, 0.0)
            results.append(rejected_case(case.id))
        elif isinstance(outcome, PromptContractError):
            breaker.settle(reservation, None)
            results.append(
                CaseResult(
                    case_id=case.id,
                    status="scored",
                    passed=False,
                    failed_assertions=[f"prompt_contract:{outcome.status}"],
                    critical_failures=[f"prompt_contract:{outcome.status}"],
                )
            )
        elif isinstance(outcome, InfraError):
            breaker.settle(reservation, None)
            if outcome.kind == "budget":
                breaker.trip("budget_exceeded")
                aborted_reason = breaker.trip_reason or "budget_exceeded"
            else:
                aborted_reason = f"infra:{outcome.kind}"
                if outcome.detail is not None:
                    aborted_reason += f":{outcome.detail}"
            results.append(infra_error_case(case.id))
            _fill_remaining(idx + 1)
            break

        if breaker.tripped:
            aborted_reason = breaker.trip_reason
            _fill_remaining(idx + 1)
            break

    summary = CanarySummary(
        results=results,
        charged_usd=breaker.charged_usd,
        aborted_reason=aborted_reason,
    )
    return summary, cost_worst_case_usd


def run_gate(deps: GateDeps, base_ref: str) -> GateReport:
    """Ejecuta el Eval Gate completo y devuelve un `GateReport` sin texto libre."""
    head = deps.prompt_source.load_head()
    base = deps.prompt_source.load_base(base_ref)
    prompt_versions = {pid: spec.version for pid, spec in sorted(head.items())}

    deterministic_failures, pii_metrics, adv_summary = _run_deterministic_checks(deps, head, base)
    if deterministic_failures:
        verdict = Verdict.FAIL
        return GateReport(
            verdict=verdict,
            exit_code=exit_code(verdict, deps.policy.exit_codes),
            prompt_versions=prompt_versions,
            deterministic_failures=deterministic_failures,
            canary=None,
            comparison=None,
            cost_worst_case_usd=0.0,
            reasons=[],
            adversarial=adv_summary,
            pii_metrics=pii_metrics,
        )

    if deps.llm_client is None:
        verdict = Verdict.INCONCLUSIVE
        return GateReport(
            verdict=verdict,
            exit_code=exit_code(verdict, deps.policy.exit_codes),
            prompt_versions=prompt_versions,
            deterministic_failures=[],
            canary=None,
            comparison=None,
            cost_worst_case_usd=0.0,
            reasons=["no_provider_key"],
            adversarial=adv_summary,
            pii_metrics=pii_metrics,
        )

    # Cargar la línea base antes del canary evita gastar presupuesto si está corrupta.
    try:
        baseline = deps.baseline_store.load()
    except ValueError:
        verdict = Verdict.INCONCLUSIVE
        return GateReport(
            verdict=verdict,
            exit_code=exit_code(verdict, deps.policy.exit_codes),
            prompt_versions=prompt_versions,
            deterministic_failures=[],
            canary=None,
            comparison=None,
            cost_worst_case_usd=0.0,
            reasons=["baseline_corrupt"],
            adversarial=adv_summary,
            pii_metrics=pii_metrics,
        )

    summary, cost_worst_case_usd = _run_canary_sequential(deps, head, deps.llm_client)

    comparison = compare_with_baseline(
        pii_metrics,
        summary,
        baseline,
        deps.policy.tolerance(),
    )
    c_verdict = canary_verdict(summary, deps.policy.canary.min_cases_pass, comparison)
    verdict = combine([Verdict.PASS, c_verdict])
    reasons = [summary.aborted_reason] if summary.aborted_reason else []

    return GateReport(
        verdict=verdict,
        exit_code=exit_code(verdict, deps.policy.exit_codes),
        prompt_versions=prompt_versions,
        deterministic_failures=[],
        canary=summary,
        comparison=comparison,
        cost_worst_case_usd=cost_worst_case_usd,
        reasons=reasons,
        adversarial=adv_summary,
        pii_metrics=pii_metrics,
    )


def build_baseline(report: GateReport, pii_metrics: dict[str, float]) -> Baseline:
    """Construye una `Baseline` a partir de un informe en verde y las métricas PII."""
    if report.canary is None:
        raise ValueError("no hay resultados de canary para construir la línea base")
    case_status = {result.case_id: result.passed for result in report.canary.results}
    return Baseline(pii_metrics=dict(pii_metrics), case_status=case_status)
