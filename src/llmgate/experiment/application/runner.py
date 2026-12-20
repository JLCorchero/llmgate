"""Ejecución, estimación y conciliación del experimento de ahorro."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from itertools import product
from typing import Any

from llmgate.experiment.domain.breaker import ExperimentBreaker
from llmgate.experiment.domain.policy import ExperimentPolicy, ModelRole
from llmgate.experiment.domain.report import (
    AttemptRecord,
    CaseRepetitionReport,
    ExperimentReport,
    OutcomeKind,
    ReconciliationSummary,
    RepetitionStatus,
    StoppedReason,
)
from llmgate.experiment.domain.verdict import (
    ModelSummaryCounts,
    VerdictReason,
    compute_verdict,
    wilson_interval,
)
from llmgate.experiment.ports import (
    EXPERIMENT_KEY_ALIAS,
    EXPERIMENT_PROJECT,
    EXPERIMENT_PROVENANCE,
    EventReadError,
    ExperimentEvent,
    ExperimentEventReader,
    KeySpendError,
    KeySpendReader,
)
from llmgate.finops.application.create_project_key import ProjectKeyError, create_project_key
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.project_budget import BudgetRejected, build_project_budget
from llmgate.finops.ports import BudgetRegistry, KeyIssuer
from llmgate.gate.domain.canary import CanaryCase, CanarySuite, ScoringTools, score_case
from llmgate.gate.domain.cost import estimate_call
from llmgate.gate.domain.outcome import (
    ContentFiltered,
    GuardrailRejection,
    LlmOutcome,
    LlmRequest,
    PromptContractError,
    Response,
)
from llmgate.gate.domain.prompts import PromptSpec
from llmgate.gate.ports import LlmClient, PiiScanner
from llmgate.readmodels.domain.views import (
    ErrorCategory,
    ExperimentModel,
    ExperimentResult,
    Origin,
    UnknownCostReason,
    Verdict,
)

COST_TOLERANCE_USD = Decimal("1e-9")
# LiteLLM v1.114.0 escribe el gasto de la clave cada PROXY_BATCH_WRITE_AT (10 s) + jitter (0..5 s).
# 45 s da un margen de 3x el ciclo máximo normal.
DEFAULT_WAIT_TIMEOUT_S = 45.0
EXIT_CODES: dict[Verdict, int] = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}
_SCHEMA_NAME_RE = re.compile(r"[^A-Za-z0-9_-]")
_ROLES: tuple[ModelRole, ...] = ("small", "reference")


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
    wait_timeout_s: float = DEFAULT_WAIT_TIMEOUT_S
    poll_interval_s: float = 0.25
    monotonic: Callable[[], float] | None = None
    sleep: Callable[[float], None] | None = None


def _to_decimal(value: float) -> Decimal:
    """Único punto de conversión de `float` (devuelto por `estimate_call`) a `Decimal`."""
    return Decimal(str(value))


def _sanitize_schema_name(prompt_id: str) -> str:
    return _SCHEMA_NAME_RE.sub("_", prompt_id) or "response"


def _render_messages(prompt: PromptSpec, variables: dict[str, str]) -> list[dict[str, str]]:
    return [
        {"role": msg.role, "content": msg.content.format(**variables)} for msg in prompt.template
    ]


def _estimate_case_worst_case(
    policy: ExperimentPolicy,
    role: ModelRole,
    prompt: PromptSpec,
    case: CanaryCase,
    messages: list[dict[str, str]],
) -> Decimal:
    cfg = policy.cost_config_for(role)
    est = estimate_call(
        cfg,
        [m["content"] for m in messages],
        has_schema=bool(prompt.output_schema),
        max_tokens=case.max_tokens,
    )
    return _to_decimal(est.worst_case_usd)


def estimate_experiment(
    policy: ExperimentPolicy,
    suite: CanarySuite,
    prompts: dict[str, PromptSpec],
) -> ExperimentEstimate:
    """Calcula llamadas y peor caso por modelo sin red."""
    totals: dict[ModelRole, Decimal] = {"small": Decimal("0"), "reference": Decimal("0")}
    for case in suite.cases:
        prompt = prompts[case.prompt_id]
        messages = _render_messages(prompt, case.variables)
        for role in _ROLES:
            totals[role] += _estimate_case_worst_case(policy, role, prompt, case, messages)

    reps = Decimal(policy.repetitions)
    relaunch_factor = Decimal(1 + policy.relaunch.max_per_repetition)
    calls = len(suite.cases) * policy.repetitions

    small_wc = totals["small"] * reps
    ref_wc = totals["reference"] * reps
    small_est = ModelEstimate(
        model=policy.models.small.name,
        calls=calls,
        worst_case_usd=small_wc,
        worst_case_with_relaunches_usd=small_wc * relaunch_factor,
    )
    ref_est = ModelEstimate(
        model=policy.models.reference.name,
        calls=calls,
        worst_case_usd=ref_wc,
        worst_case_with_relaunches_usd=ref_wc * relaunch_factor,
    )
    return ExperimentEstimate(
        small=small_est,
        reference=ref_est,
        total_worst_case_usd=small_wc + ref_wc,
        total_worst_case_with_relaunches_usd=(small_wc + ref_wc) * relaunch_factor,
    )


def reconcile(
    event_reader: ExperimentEventReader,
    spend_reader: KeySpendReader,
    *,
    since: datetime,
    key_alias: str,
    expected_attempts: int,
    expected_models: frozenset[str] | None = None,
    wait_timeout_s: float = DEFAULT_WAIT_TIMEOUT_S,
    poll_interval_s: float = 0.25,
    tolerance_usd: Decimal = COST_TOLERANCE_USD,
    monotonic: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> tuple[ReconciliationSummary, list[ExperimentEvent]]:
    """Espera y concilia los eventos de `llm_events` frente al gasto de la clave en LiteLLM."""
    clock = monotonic if monotonic is not None else (lambda: 0.0)
    sleeper = sleep
    deadline = clock() + max(0.0, wait_timeout_s)

    last_events: list[ExperimentEvent] = []
    last_known_sum: Decimal | None = None
    last_spend: Decimal | None = None
    last_unknown_count = 0
    last_events_ok = False
    last_cost_ok = False

    while True:
        events: list[ExperimentEvent] | None
        try:
            events = event_reader.fetch_events(since)
        except EventReadError:
            events = None

        if events is not None:
            last_events = events
            count_ok = len(events) == expected_attempts
            models_ok = expected_models is None or all(
                e.model_requested in expected_models for e in events
            )
            last_events_ok = count_ok and models_ok
            last_known_sum = sum(
                (e.cost_usd for e in events if e.cost_usd is not None),
                Decimal("0"),
            )
            last_unknown_count = sum(1 for e in events if e.cost_usd is None)
        else:
            last_events = []
            last_events_ok = False
            last_known_sum = None
            last_unknown_count = 0

        try:
            last_spend = spend_reader.fetch_spend_usd(key_alias)
        except KeySpendError:
            last_spend = None

        last_cost_ok = (
            last_known_sum is not None
            and last_spend is not None
            and abs(last_known_sum - last_spend) <= tolerance_usd
        )

        if last_events_ok and last_cost_ok:
            summary = ReconciliationSummary(
                ok=True,
                expected_attempts=expected_attempts,
                events_count=len(last_events),
                known_cost_sum_usd=last_known_sum,
                litellm_spend_usd=last_spend,
                unknown_cost_attempts=last_unknown_count,
                reasons=[],
            )
            return summary, last_events

        now = clock()
        if sleeper is None or now >= deadline:
            break
        remaining = deadline - now
        sleeper(min(poll_interval_s, remaining) if poll_interval_s > 0 else remaining)

    reasons: list[VerdictReason] = []
    if not last_events_ok:
        reasons.append("events_count_mismatch")
    if not last_cost_ok:
        reasons.append("cost_mismatch")

    summary = ReconciliationSummary(
        ok=False,
        expected_attempts=expected_attempts,
        events_count=len(last_events),
        known_cost_sum_usd=last_known_sum,
        litellm_spend_usd=last_spend,
        unknown_cost_attempts=last_unknown_count,
        reasons=reasons,
    )
    return summary, last_events


def _build_model_summary(
    role: ModelRole,
    model_name: str,
    cases_total: int,
    policy: ExperimentPolicy,
    case_reports: list[CaseRepetitionReport],
    attempts: list[AttemptRecord],
    events: list[ExperimentEvent],
) -> tuple[ExperimentModel, ModelSummaryCounts]:
    role_reports = [r for r in case_reports if r.model_role == role]
    role_attempts = [a for a in attempts if a.model_role == role]
    role_events = [e for e in events if e.model_requested == model_name]

    correct_by_case: dict[str, int] = defaultdict(int)
    for rep in role_reports:
        if rep.passed:
            correct_by_case[rep.case_id] += 1

    cases_passed = sum(
        1 for count in correct_by_case.values() if count >= policy.min_correct_per_case
    )
    responses_correct = sum(1 for rep in role_reports if rep.passed)
    responses_total = len(role_reports)
    total_attempts = len(role_attempts)
    relaunched = sum(rep.relaunched for rep in role_reports)

    known_costs = [e.cost_usd for e in role_events if e.cost_usd is not None]
    known_cost_usd: Decimal | None = sum(known_costs, Decimal("0")) if known_costs else None

    unknown_counter: Counter[ErrorCategory] = Counter()
    for event in role_events:
        if event.cost_usd is None:
            reason: ErrorCategory = event.error_category or "other"
            unknown_counter[reason] += 1
    unknown_costs = [
        UnknownCostReason(reason=reason, attempts=count)
        for reason, count in sorted(unknown_counter.items())
    ]

    cost_per_case_usd = (
        known_cost_usd / Decimal(cases_total)
        if known_cost_usd is not None and cases_total > 0
        else None
    )
    cost_per_solved_case_usd = (
        known_cost_usd / Decimal(cases_passed)
        if known_cost_usd is not None and cases_passed > 0
        else None
    )

    low, high = wilson_interval(cases_passed, cases_total, policy.criteria.confidence_level)
    model_view = ExperimentModel(
        model=model_name,
        cases_passed=cases_passed,
        cases_total=cases_total,
        case_rate_low=low,
        case_rate_high=high,
        responses_correct=responses_correct,
        responses_total=responses_total,
        attempts=total_attempts,
        relaunched=relaunched,
        known_cost_usd=known_cost_usd,
        unknown_costs=unknown_costs,
        cost_per_case_usd=cost_per_case_usd,
        cost_per_solved_case_usd=cost_per_solved_case_usd,
    )
    counts = ModelSummaryCounts(
        cases_passed=cases_passed,
        cases_total=cases_total,
        responses_correct=responses_correct,
        responses_total=responses_total,
        known_cost_usd=known_cost_usd,
    )
    return model_view, counts


@dataclass(frozen=True)
class _Step:
    """Qué hace el experimento con el resultado de una llamada."""

    kind: OutcomeKind
    status: RepetitionStatus
    # `None` es coste desconocido: se carga el peor caso reservado.
    cost_usd: Decimal | None = None
    passed: bool = False
    failed_assertions: tuple[str, ...] = ()
    relaunch: bool = False
    stop: StoppedReason | None = None


def _interpret(
    outcome: LlmOutcome, case: CanaryCase, prompt: PromptSpec, tools: ScoringTools
) -> _Step:
    if isinstance(outcome, Response | ContentFiltered):
        reported = outcome.reported_cost_usd
        cost = None if reported is None else _to_decimal(reported)
        if isinstance(outcome, ContentFiltered):
            failed = ("content_filtered",)
            return _Step("content_filtered", "content_filtered", cost, failed_assertions=failed)
        scored = score_case(case, outcome.content, prompt.output_schema, tools)
        return _Step("response", "scored", cost, scored.passed, tuple(scored.failed_assertions))
    if isinstance(outcome, GuardrailRejection):
        # Rechazado antes de llegar al proveedor: no cuesta nada.
        failed = (f"guardrail:{outcome.code}",)
        return _Step(
            "guardrail_rejection", "guardrail_rejected", Decimal("0"), failed_assertions=failed
        )
    if isinstance(outcome, PromptContractError):
        failed = (f"prompt_contract:{outcome.status}",)
        return _Step(
            "prompt_contract_error",
            "aborted",
            failed_assertions=failed,
            stop="prompt_contract_error",
        )

    failed = (f"infra:{outcome.kind}",)
    match outcome.kind:
        case "provider":
            return _Step("infra_provider", "missing", failed_assertions=failed, relaunch=True)
        case "network":
            return _Step("infra_network", "missing", failed_assertions=failed, relaunch=True)
        case "upstream":
            return _Step("infra_upstream", "missing", failed_assertions=failed)
        case "budget":
            return _Step("infra_budget", "aborted", failed_assertions=failed, stop="infra_budget")
        case "auth":
            return _Step("infra_auth", "aborted", failed_assertions=failed, stop="infra_auth")


def _run_repetition(
    deps: ExperimentDeps,
    breaker: ExperimentBreaker,
    tools: ScoringTools,
    case: CanaryCase,
    role: ModelRole,
    repetition: int,
    attempts: list[AttemptRecord],
) -> tuple[CaseRepetitionReport, StoppedReason | None]:
    """Ejecuta una repetición con sus relanzamientos; devuelve también si hay que parar todo."""
    policy = deps.policy
    prompt = deps.prompts[case.prompt_id]
    messages = _render_messages(prompt, case.variables)
    worst_case = _estimate_case_worst_case(policy, role, prompt, case, messages)
    request = LlmRequest(
        model=policy.models.get(role).name,
        messages=messages,
        max_tokens=case.max_tokens,
        temperature=policy.temperature,
        output_schema=prompt.output_schema,
        schema_name=_sanitize_schema_name(prompt.id),
    )

    made = 0
    while True:
        reservation = breaker.reserve(worst_case)
        if reservation is None:
            return _repetition_report(case, role, repetition, made), "cost_cap"
        made += 1
        step = _interpret(deps.llm_client.complete(request), case, prompt, tools)
        breaker.settle(reservation, step.cost_usd)
        attempts.append(
            AttemptRecord(
                model_role=role,
                model_name=request.model,
                case_id=case.id,
                repetition=repetition,
                attempt=made,
                outcome_kind=step.kind,
            )
        )
        if step.relaunch and made <= policy.relaunch.max_per_repetition:
            continue
        stop: StoppedReason | None = "price_drift" if breaker.tripped else step.stop
        return _repetition_report(case, role, repetition, made, step), stop


def _repetition_report(
    case: CanaryCase, role: ModelRole, repetition: int, made: int, step: _Step | None = None
) -> CaseRepetitionReport:
    """Informe de una repetición; sin `step`, la ejecución se detuvo antes de resolverla."""
    return CaseRepetitionReport(
        case_id=case.id,
        model_role=role,
        repetition=repetition,
        status=step.status if step else "aborted",
        passed=step.passed if step else False,
        failed_assertions=list(step.failed_assertions) if step else [],
        attempts=made,
        relaunched=max(0, made - 1),
    )


def run_experiment(deps: ExperimentDeps) -> ExperimentReport:
    """Ejecuta el experimento de forma determinista, concilia y construye el informe."""
    policy = deps.policy
    breaker = ExperimentBreaker(
        max_cost_usd=policy.budget.max_cost_usd,
        price_drift_abort=policy.budget.price_drift_abort,
    )
    tools = ScoringTools(
        validate_schema=deps.validate_schema,
        find_pii=deps.scanner.find_pii,
    )

    attempts: list[AttemptRecord] = []
    case_reports: list[CaseRepetitionReport] = []
    stopped_reason: StoppedReason | None = None
    # Pequeño y referencia se alternan para que una caída temporal afecte a los dos por igual.
    for repetition, case, role in product(
        range(1, policy.repetitions + 1), deps.suite.cases, _ROLES
    ):
        if stopped_reason is not None:
            case_reports.append(_repetition_report(case, role, repetition, made=0))
            continue
        report, stopped_reason = _run_repetition(
            deps, breaker, tools, case, role, repetition, attempts
        )
        case_reports.append(report)

    expected_models = frozenset({policy.models.small.name, policy.models.reference.name})
    reconciliation, events = reconcile(
        deps.event_reader,
        deps.spend_reader,
        since=deps.started_at,
        key_alias=deps.key_alias,
        expected_attempts=len(attempts),
        expected_models=expected_models,
        wait_timeout_s=deps.wait_timeout_s,
        poll_interval_s=deps.poll_interval_s,
        monotonic=deps.monotonic,
        sleep=deps.sleep,
    )

    cases_total = len(deps.suite.cases)
    small_view, small_counts = _build_model_summary(
        "small",
        policy.models.small.name,
        cases_total,
        policy,
        case_reports,
        attempts,
        events,
    )
    ref_view, ref_counts = _build_model_summary(
        "reference",
        policy.models.reference.name,
        cases_total,
        policy,
        case_reports,
        attempts,
        events,
    )

    decision = compute_verdict(
        small_counts,
        ref_counts,
        policy.criteria,
        missing_repetitions=any(r.status == "missing" for r in case_reports),
        run_aborted=stopped_reason is not None,
        events_count_matched="events_count_mismatch" not in reconciliation.reasons,
        cost_matched="cost_mismatch" not in reconciliation.reasons,
    )

    result = ExperimentResult(
        origin=deps.origin,
        occurred_at=deps.started_at,
        commit_sha=deps.commit_sha,
        verdict=decision.verdict,
        small=small_view,
        reference=ref_view,
        savings_ratio=decision.savings_ratio,
    )
    return ExperimentReport(
        result=result,
        verdict_reasons=decision.reasons,
        reconciliation=reconciliation,
        stopped_reason=stopped_reason,
        cases=case_reports,
        attempts=attempts,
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
    wait_timeout_s: float = DEFAULT_WAIT_TIMEOUT_S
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
    """Valida catálogo y confirmación, gestiona la clave efímera y ejecuta el experimento."""
    small_name = deps.policy.models.small.name
    ref_name = deps.policy.models.reference.name
    if not deps.catalog.contains(small_name) or not deps.catalog.contains(ref_name):
        return OrchestrationResult(
            exit_code=2, report=None, error_code="model_missing_from_catalog"
        )

    small_origin = deps.catalog.origin_of(small_name)
    ref_origin = deps.catalog.origin_of(ref_name)
    if small_origin != ref_origin:
        return OrchestrationResult(exit_code=2, report=None, error_code="mixed_model_origins")
    origin: Origin = small_origin
    if origin == "real" and not deps.confirm_real_spend:
        return OrchestrationResult(exit_code=2, report=None, error_code="real_spend_not_confirmed")

    try:
        budget = build_project_budget(
            project=EXPERIMENT_PROJECT,
            provenance=EXPERIMENT_PROVENANCE,
            max_budget_usd=deps.policy.budget.max_cost_usd,
            period="total",
            models=(small_name, ref_name),
            catalog=deps.catalog,
        )
    except BudgetRejected as exc:
        return OrchestrationResult(exit_code=2, report=None, error_code=exc.code)

    try:
        virtual_key = create_project_key(
            budget, deps.budget_registry, deps.key_issuer, deps.started_at
        )
    except ProjectKeyError as exc:
        return OrchestrationResult(exit_code=2, report=None, error_code=exc.code)

    report: ExperimentReport | None = None
    error_code: str | None = None
    key_delete_error: str | None = None
    exit_code = 2
    try:
        llm_client = deps.client_factory(virtual_key)
        exp_deps = ExperimentDeps(
            policy=deps.policy,
            suite=deps.suite,
            prompts=deps.prompts,
            llm_client=llm_client,
            event_reader=deps.event_reader,
            spend_reader=deps.spend_reader,
            scanner=deps.scanner,
            validate_schema=deps.validate_schema,
            origin=origin,
            commit_sha=deps.commit_sha,
            started_at=deps.started_at,
            key_alias=deps.key_alias,
            wait_timeout_s=deps.wait_timeout_s,
            poll_interval_s=deps.poll_interval_s,
            monotonic=deps.monotonic,
            sleep=deps.sleep,
        )
        report = run_experiment(exp_deps)
        exit_code = EXIT_CODES[report.result.verdict]
    except Exception:
        error_code = "experiment_failed"
        exit_code = 2
    finally:
        try:
            deps.key_issuer.revoke(deps.key_alias)
        except Exception:
            key_delete_error = "key_delete_failed"
            if exit_code == 0:
                exit_code = 2

    return OrchestrationResult(
        exit_code=exit_code,
        report=report,
        error_code=error_code,
        key_delete_error=key_delete_error,
    )
