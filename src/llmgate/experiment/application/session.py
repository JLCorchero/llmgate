"""Caso de uso de la sesión real de prueba (Fase 3 · T8d)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from llmgate.experiment.domain.common import (
    COST_TOLERANCE_USD,
    DEFAULT_WAIT_TIMEOUT_S,
    render_messages,
    sanitize_schema_name,
)
from llmgate.experiment.domain.session_policy import SessionPolicy
from llmgate.experiment.domain.session_report import (
    SessionCheck,
    SessionProjectSummary,
    SessionReport,
)
from llmgate.experiment.ports import (
    SESSION_PROVENANCE,
    EventReadError,
    KeySpendError,
    KeySpendReader,
    SessionEvent,
    SessionEventReader,
    SessionPiiEvent,
    SessionPiiReader,
)
from llmgate.finops.application.create_project_key import ProjectKeyError, create_project_key
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.project_budget import BudgetRejected, build_project_budget
from llmgate.finops.ports import BudgetRegistry, KeyIssuer
from llmgate.gate.domain.canary import CanaryCase, CanarySuite
from llmgate.gate.domain.outcome import InfraError, LlmRequest, Response
from llmgate.gate.domain.prompts import PromptSpec
from llmgate.gate.ports import LlmClient, PiiScanner
from llmgate.readmodels.domain.views import Origin

_CHECK_ORDER: tuple[SessionCheck, ...] = (
    "traffic_failed",
    "pii_not_masked",
    "events_mismatch",
    "cost_mismatch",
    "budget_not_cut",
    "budget_exceeded",
)


@dataclass(frozen=True)
class SessionDeps:
    """Dependencias inyectadas para ejecutar la sesión de prueba."""

    policy: SessionPolicy
    suite: CanarySuite
    prompts: dict[str, PromptSpec]
    catalog: ModelCatalog
    key_issuer: KeyIssuer
    budget_registry: BudgetRegistry
    client_factory: Callable[[str], LlmClient]
    event_reader: SessionEventReader
    pii_reader: SessionPiiReader
    spend_reader: KeySpendReader
    scanner: PiiScanner
    commit_sha: str
    started_at: datetime
    confirm_real_spend: bool = False
    wait_timeout_s: float = DEFAULT_WAIT_TIMEOUT_S
    poll_interval_s: float = 0.25
    monotonic: Callable[[], float] | None = None
    sleep: Callable[[float], None] | None = None


@dataclass(frozen=True)
class SessionResult:
    """Resultado de ejecutar la sesión: código de salida, informe y errores fijos."""

    exit_code: int
    report: SessionReport | None
    error_code: str | None = None
    key_delete_error: str | None = None


@dataclass(frozen=True)
class _ProjectTask:
    """Especificación unificada de un proyecto dentro de la sesión."""

    project: str
    max_budget_usd: Decimal
    cases: list[CanaryCase]
    is_budget_cut: bool


@dataclass(frozen=True)
class _CallRun:
    """Resultado bruto de ejecutar las llamadas de un proyecto."""

    calls: int
    responses: int
    budget_rejections: int
    traffic_failed: bool
    cut_ok: bool
    response_pii_leaked: bool
    expected_pii: Counter[str]


@dataclass(frozen=True)
class _ReconciledProject:
    """Estado final de conciliar eventos, gasto y PII de un proyecto."""

    events_ok: bool
    cost_ok: bool
    pii_ok: bool
    known_cost_sum: Decimal | None
    spend_usd: Decimal | None
    masked_entities: dict[str, int]


def _build_request(deps: SessionDeps, case: CanaryCase) -> LlmRequest:
    prompt = deps.prompts[case.prompt_id]
    return LlmRequest(
        model=deps.policy.model,
        messages=render_messages(prompt, case.variables),
        max_tokens=case.max_tokens,
        temperature=deps.policy.temperature,
        output_schema=prompt.output_schema,
        schema_name=sanitize_schema_name(prompt.id),
    )


def _scan_case_variables(scanner: PiiScanner, case: CanaryCase) -> Counter[str]:
    counts: Counter[str] = Counter()
    for value in case.variables.values():
        counts.update(scanner.find_pii(value))
    return counts


def _run_calls(deps: SessionDeps, client: LlmClient, task: _ProjectTask) -> _CallRun:
    calls = 0
    responses = 0
    budget_rejections = 0
    traffic_failed = False
    cut_ok = not task.is_budget_cut
    response_pii_leaked = False
    expected_pii: Counter[str] = Counter()

    for case in task.cases:
        case_pii = _scan_case_variables(deps.scanner, case)
        case_entities = set(case_pii)
        expected_pii.update(case_pii)
        calls += 1
        outcome = client.complete(_build_request(deps, case))
        if isinstance(outcome, Response):
            responses += 1
            if case_entities and case_entities.intersection(deps.scanner.find_pii(outcome.content)):
                response_pii_leaked = True
            continue
        if task.is_budget_cut:
            if isinstance(outcome, InfraError) and outcome.kind == "budget":
                budget_rejections += 1
                cut_ok = responses >= 1
            else:
                traffic_failed = True
            break
        traffic_failed = True
        if isinstance(outcome, InfraError) and outcome.kind == "budget":
            budget_rejections += 1

    return _CallRun(
        calls=calls,
        responses=responses,
        budget_rejections=budget_rejections,
        traffic_failed=traffic_failed,
        cut_ok=cut_ok,
        response_pii_leaked=response_pii_leaked,
        expected_pii=expected_pii,
    )


def _sum_masked_entities(pii_events: list[SessionPiiEvent]) -> dict[str, int]:
    totals: Counter[str] = Counter()
    for event in pii_events:
        if event.action == "mask":
            totals.update(event.entity_counts)
    return {entity: totals[entity] for entity in sorted(totals)}


def _reconcile_project(
    deps: SessionDeps,
    *,
    project: str,
    key_alias: str,
    origin: Origin,
    run: _CallRun,
) -> _ReconciledProject:
    clock = deps.monotonic if deps.monotonic is not None else (lambda: 0.0)
    sleeper = deps.sleep
    deadline = clock() + max(0.0, deps.wait_timeout_s)

    while True:
        last_events: list[SessionEvent] | None
        try:
            last_events = deps.event_reader.fetch_events(
                project, SESSION_PROVENANCE, deps.started_at
            )
        except EventReadError:
            last_events = None

        last_pii: list[SessionPiiEvent] | None
        try:
            last_pii = deps.pii_reader.fetch_pii_events(
                project, SESSION_PROVENANCE, deps.started_at
            )
        except EventReadError:
            last_pii = None

        last_spend: Decimal | None
        try:
            last_spend = deps.spend_reader.fetch_spend_usd(key_alias)
        except KeySpendError:
            last_spend = None

        events_ok = (
            last_events is not None
            and len(last_events) == run.calls
            and all(e.provenance == SESSION_PROVENANCE and e.origin == origin for e in last_events)
        )
        known_sum = (
            sum((e.cost_usd for e in last_events if e.cost_usd is not None), Decimal("0"))
            if last_events is not None
            else None
        )
        cost_ok = (
            known_sum is not None
            and last_spend is not None
            and abs(known_sum - last_spend) <= COST_TOLERANCE_USD
        )
        masked = _sum_masked_entities(last_pii) if last_pii is not None else {}
        pii_events_ok = last_pii is not None and all(
            masked.get(entity, 0) >= count for entity, count in run.expected_pii.items()
        )
        pii_ok = pii_events_ok and not run.response_pii_leaked

        if events_ok and cost_ok and pii_ok:
            break

        now = clock()
        if sleeper is None or now >= deadline:
            break
        remaining = deadline - now
        sleeper(min(deps.poll_interval_s, remaining) if deps.poll_interval_s > 0 else remaining)

    return _ReconciledProject(
        events_ok=events_ok,
        cost_ok=cost_ok,
        pii_ok=pii_ok,
        known_cost_sum=known_sum,
        spend_usd=last_spend,
        masked_entities=masked,
    )


def _issue_session_key(
    deps: SessionDeps,
    project: str,
    max_budget_usd: Decimal,
    owned_aliases: list[str],
) -> tuple[str, str]:
    budget = build_project_budget(
        project=project,
        provenance=SESSION_PROVENANCE,
        max_budget_usd=max_budget_usd,
        period="total",
        models=(deps.policy.model,),
        catalog=deps.catalog,
    )
    virtual_key = create_project_key(budget, deps.budget_registry, deps.key_issuer, deps.started_at)
    owned_aliases.append(budget.key_alias)
    return budget.key_alias, virtual_key


def _revoke_owned_keys(key_issuer: KeyIssuer, owned_aliases: list[str]) -> str | None:
    delete_error: str | None = None
    for alias in owned_aliases:
        try:
            key_issuer.revoke(alias)
        except Exception:
            delete_error = "key_delete_failed"
    return delete_error


def _collect_project_checks(
    run: _CallRun,
    rec: _ReconciledProject,
    *,
    is_budget_cut: bool,
    max_budget_usd: Decimal,
) -> set[SessionCheck]:
    failed: set[SessionCheck] = set()
    if run.traffic_failed:
        failed.add("traffic_failed")
    if not rec.pii_ok:
        failed.add("pii_not_masked")
    if not rec.events_ok:
        failed.add("events_mismatch")
    if not rec.cost_ok:
        failed.add("cost_mismatch")
    if is_budget_cut:
        if not run.cut_ok:
            failed.add("budget_not_cut")
        spend_over = rec.spend_usd is not None and rec.spend_usd > max_budget_usd
        events_over = rec.known_cost_sum is not None and rec.known_cost_sum > max_budget_usd
        if spend_over or events_over:
            failed.add("budget_exceeded")
    return failed


def _build_tasks(policy: SessionPolicy, cases_by_id: dict[str, CanaryCase]) -> list[_ProjectTask]:
    tasks = [
        _ProjectTask(
            project=entry.project,
            max_budget_usd=entry.max_budget_usd,
            cases=[cases_by_id[cid] for cid in entry.case_ids],
            is_budget_cut=False,
        )
        for entry in policy.traffic
    ]
    cut = policy.budget_cut
    tasks.append(
        _ProjectTask(
            project=cut.project,
            max_budget_usd=cut.max_budget_usd,
            cases=[cases_by_id[cut.case_id]] * cut.max_calls,
            is_budget_cut=True,
        )
    )
    return tasks


def run_session(deps: SessionDeps) -> SessionResult:
    """Valida política y catálogo, gestiona claves efímeras y ejecuta la sesión de prueba."""
    try:
        deps.policy.validate_cases(deps.suite)
    except ValueError:
        return SessionResult(exit_code=2, report=None, error_code="unknown_case")

    model = deps.policy.model
    if not deps.catalog.contains(model):
        return SessionResult(exit_code=2, report=None, error_code="model_missing_from_catalog")

    origin: Origin = deps.catalog.origin_of(model)
    if origin == "real" and not deps.confirm_real_spend:
        return SessionResult(exit_code=2, report=None, error_code="real_spend_not_confirmed")

    cases_by_id = {case.id: case for case in deps.suite.cases}
    tasks = _build_tasks(deps.policy, cases_by_id)
    owned_aliases: list[str] = []
    summaries: list[SessionProjectSummary] = []
    failed_checks: set[SessionCheck] = set()
    error_code: str | None = None
    exit_code = 2
    report: SessionReport | None = None

    try:
        for task in tasks:
            alias, virtual_key = _issue_session_key(
                deps, task.project, task.max_budget_usd, owned_aliases
            )
            client = deps.client_factory(virtual_key)
            run = _run_calls(deps, client, task)
            rec = _reconcile_project(
                deps, project=task.project, key_alias=alias, origin=origin, run=run
            )
            failed_checks.update(
                _collect_project_checks(
                    run,
                    rec,
                    is_budget_cut=task.is_budget_cut,
                    max_budget_usd=task.max_budget_usd,
                )
            )
            summaries.append(
                SessionProjectSummary(
                    project=task.project,
                    calls=run.calls,
                    responses=run.responses,
                    budget_rejections=run.budget_rejections,
                    cost_usd=rec.spend_usd if rec.spend_usd is not None else rec.known_cost_sum,
                    masked_entities=rec.masked_entities,
                )
            )

        ordered_failures = [code for code in _CHECK_ORDER if code in failed_checks]
        report = SessionReport(
            occurred_at=deps.started_at,
            commit_sha=deps.commit_sha,
            origin=origin,
            provenance="test_session",
            model=model,
            projects=summaries,
            failed_checks=ordered_failures,
        )
        exit_code = 0 if not ordered_failures else 1
    except (BudgetRejected, ProjectKeyError) as exc:
        error_code = exc.code
        exit_code = 2
    except KeyboardInterrupt:
        error_code = "interrupted"
        exit_code = 2
    except Exception:
        error_code = "session_failed"
        exit_code = 2
    finally:
        key_delete_error = _revoke_owned_keys(deps.key_issuer, owned_aliases)
        if key_delete_error is not None and exit_code == 0:
            exit_code = 2

    return SessionResult(
        exit_code=exit_code,
        report=report,
        error_code=error_code,
        key_delete_error=key_delete_error,
    )
