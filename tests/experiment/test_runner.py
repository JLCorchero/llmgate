"""Tests de ejecución, relanzamiento, conciliación e informe (Fase 3 · T8b)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from llmgate.experiment.adapters.policy_file import load_experiment_policy
from llmgate.experiment.application.runner import ExperimentDeps, reconcile, run_experiment
from llmgate.experiment.domain.policy import ExperimentBudget, ExperimentPolicy
from llmgate.experiment.domain.report import to_deterministic_json
from llmgate.experiment.fakes import FakeEventReader, FakeExperimentLlmClient, FakeKeySpendReader
from llmgate.experiment.ports import EventReadError, ExperimentEvent, KeySpendError
from llmgate.gate.domain.canary import CanaryCase, CanarySuite, EqualsAssertion, JsonSchemaAssertion
from llmgate.gate.domain.cost import estimate_call
from llmgate.gate.domain.outcome import (
    ContentFiltered,
    GuardrailRejection,
    InfraError,
    LlmOutcome,
    LlmRequest,
    PromptContractError,
    Response,
)
from llmgate.gate.domain.prompts import PromptMessage, PromptSpec

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMIT_SHA = "a" * 40
STARTED_AT = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
OK_CONTENT = json.dumps({"answer": "ok"})
# Por debajo del corte por deriva de precio de los dos modelos (el del pequeño es 0,000055 $).
FAKE_COST_USD = 0.00003
BAD_CONTENT = json.dumps({"answer": "mal"})
PROMPT_MARKER = "MARCA_PROMPT_NO_PUBLICAR"
RESPONSE_MARKER = "MARCA_RESPUESTA_NO_PUBLICAR"


class _FakeClock:
    """Reloj falso que avanza de forma determinista con cada `sleep`."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class _NoPiiScanner:
    def find_pii(self, text: str) -> list[str]:
        del text
        return []


def _noop_validate_schema(data: Any, schema: dict[str, Any]) -> list[str]:
    del data, schema
    return []


def _make_prompt() -> dict[str, PromptSpec]:
    return {
        "test.prompt": PromptSpec(
            id="test.prompt",
            version="1.0.0",
            owner="finrag",
            model="test-model",
            canary_cases="evals/experiment/cases.yaml",
            template=[
                PromptMessage(role="system", content=PROMPT_MARKER),
                PromptMessage(role="user", content="{q}"),
            ],
            output_schema={
                "type": "object",
                "properties": {"answer": {"type": "string"}},
                "required": ["answer"],
            },
        )
    }


def _make_suite(num_cases: int = 1, *, max_tokens: int = 50) -> CanarySuite:
    cases = [
        CanaryCase(
            id=f"case-{i}",
            prompt_id="test.prompt",
            max_tokens=max_tokens,
            variables={"q": f"pregunta {i}"},
            assertions=[
                JsonSchemaAssertion(type="json_schema"),
                EqualsAssertion(type="equals", path="answer", value="ok"),
            ],
        )
        for i in range(1, num_cases + 1)
    ]
    return CanarySuite(version=1, cases=cases)


def _policy() -> ExperimentPolicy:
    return load_experiment_policy(REPO_ROOT / "policies" / "experiment.yaml")


def _policy_with_cap(max_cost_usd: Decimal) -> ExperimentPolicy:
    base = _policy()
    budget = ExperimentBudget(
        max_cost_usd=max_cost_usd,
        input_token_estimate=base.budget.input_token_estimate,
        cost_safety_factor=base.budget.cost_safety_factor,
        price_drift_abort=base.budget.price_drift_abort,
    )
    return base.model_copy(update={"budget": budget})


def _events_for(
    small_name: str,
    ref_name: str,
    count_per_model: int,
    small_cost: Decimal = Decimal("0.001"),
    ref_cost: Decimal = Decimal("0.010"),
) -> list[ExperimentEvent]:
    events: list[ExperimentEvent] = []
    for _ in range(count_per_model):
        events.append(
            ExperimentEvent(
                model_requested=small_name,
                model_served=small_name,
                cost_usd=small_cost,
                error_category=None,
            )
        )
        events.append(
            ExperimentEvent(
                model_requested=ref_name,
                model_served=ref_name,
                cost_usd=ref_cost,
                error_category=None,
            )
        )
    return events


def _make_deps(
    client: FakeExperimentLlmClient,
    events: list[ExperimentEvent],
    spend: Decimal,
    *,
    num_cases: int = 1,
    policy: ExperimentPolicy | None = None,
    max_tokens: int = 50,
) -> ExperimentDeps:
    clock = _FakeClock()
    return ExperimentDeps(
        policy=policy or _policy(),
        suite=_make_suite(num_cases, max_tokens=max_tokens),
        prompts=_make_prompt(),
        llm_client=client,
        event_reader=FakeEventReader([events]),
        spend_reader=FakeKeySpendReader([spend]),
        scanner=_NoPiiScanner(),
        validate_schema=_noop_validate_schema,
        origin="simulated",
        commit_sha=COMMIT_SHA,
        started_at=STARTED_AT,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )


def _worst_case_for(policy: ExperimentPolicy, role: str, max_tokens: int, case_idx: int) -> Decimal:
    messages = [PROMPT_MARKER, f"pregunta {case_idx}"]
    cfg = policy.cost_config_for("small" if role == "small" else "reference")
    est = estimate_call(cfg, messages, has_schema=True, max_tokens=max_tokens)
    return Decimal(str(est.worst_case_usd))


def test_execution_alternates_small_and_reference_per_repetition() -> None:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    client = FakeExperimentLlmClient(
        lambda req, idx: Response(
            content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD
        )
    )
    events = _events_for(small, ref, count_per_model=3)
    report = run_experiment(_make_deps(client, events, Decimal("0.033")))

    assert [req.model for req in client.requests] == [small, ref, small, ref, small, ref]
    assert len(report.attempts) == 6
    assert report.reconciliation.ok is True


@pytest.mark.parametrize(
    ("failures_before_ok", "expected_calls", "expect_missing"),
    [
        (0, 6, False),
        (1, 7, False),
        (2, 8, False),
        (3, 8, True),  # 1 intento inicial + 2 relanzamientos = 3 fallos en la rep 1
    ],
)
def test_relaunch_count_for_provider_failures(
    failures_before_ok: int, expected_calls: int, expect_missing: bool
) -> None:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    seen = {"small_rep1": 0}

    def responder(req: LlmRequest, idx: int) -> LlmOutcome:
        del idx
        if req.model == small and seen["small_rep1"] < failures_before_ok:
            seen["small_rep1"] += 1
            return InfraError("provider", "http_503")
        return Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD)

    client = FakeExperimentLlmClient(responder)
    events = [
        ExperimentEvent(
            model_requested=small,
            model_served=small,
            cost_usd=None,
            error_category="unavailable",
        )
    ] * min(failures_before_ok, 3)
    while len(events) < expected_calls:
        events.append(
            ExperimentEvent(
                model_requested=ref if len(events) % 2 else small,
                model_served=ref if len(events) % 2 else small,
                cost_usd=Decimal("0.001"),
                error_category=None,
            )
        )
    spend = sum((e.cost_usd for e in events if e.cost_usd is not None), Decimal("0"))
    report = run_experiment(_make_deps(client, events, spend))

    assert len(client.requests) == expected_calls
    if expect_missing:
        assert report.result.verdict == "INCONCLUSIVE"
        assert "missing_repetitions" in report.verdict_reasons
    else:
        assert all(c.status == "scored" for c in report.cases)


def test_three_consecutive_network_errors_treated_like_provider() -> None:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    seen = {"small_rep1": 0}

    def responder(req: LlmRequest, idx: int) -> LlmOutcome:
        del idx
        if req.model == small and seen["small_rep1"] < 3:
            seen["small_rep1"] += 1
            return InfraError("network", "conn_reset")
        return Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD)

    client = FakeExperimentLlmClient(responder)
    events = [
        ExperimentEvent(
            model_requested=small,
            model_served=small,
            cost_usd=None,
            error_category="connection",
        )
    ] * 3 + [
        ExperimentEvent(
            model_requested=m,
            model_served=m,
            cost_usd=Decimal("0.001"),
            error_category=None,
        )
        for m in (ref, small, ref, small, ref)
    ]
    report = run_experiment(_make_deps(client, events, Decimal("0.005")))

    assert len(client.requests) == 8
    assert report.result.verdict == "INCONCLUSIVE"
    assert "missing_repetitions" in report.verdict_reasons
    first_small = next(c for c in report.cases if c.model_role == "small" and c.repetition == 1)
    assert first_small.status == "missing"
    assert first_small.attempts == 3
    assert first_small.relaunched == 2


def test_wrong_answer_content_filter_and_guardrail_never_relaunch() -> None:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    outcomes: list[LlmOutcome] = [
        Response(content=BAD_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
        ContentFiltered(reported_cost_usd=FAKE_COST_USD),
        GuardrailRejection("pii_blocked"),
        Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
        Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
        Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
    ]
    client = FakeExperimentLlmClient(lambda req, idx: outcomes[idx])
    events = _events_for(small, ref, count_per_model=3)
    report = run_experiment(_make_deps(client, events, Decimal("0.033")))

    assert len(client.requests) == 6
    assert report.result.small.relaunched == 0
    assert report.result.reference.relaunched == 0

    by_key = {(c.model_role, c.repetition): c for c in report.cases}
    assert by_key[("small", 1)].status == "scored"
    assert by_key[("small", 1)].passed is False
    assert by_key[("reference", 1)].status == "content_filtered"
    assert by_key[("reference", 1)].passed is False
    assert by_key[("small", 2)].status == "guardrail_rejected"
    assert by_key[("small", 2)].passed is False
    assert "missing_repetitions" not in report.verdict_reasons
    assert report.result.verdict != "PASS"


def test_case_passed_with_two_of_three_and_failed_with_one_of_three() -> None:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    # small: rep1 OK, rep2 OK, rep3 BAD -> 2/3 (caso superado)
    # ref:   rep1 OK, rep2 BAD, rep3 BAD -> 1/3 (caso no superado)
    outcomes: list[LlmOutcome] = [
        Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
        Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
        Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
        Response(content=BAD_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
        Response(content=BAD_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
        Response(content=BAD_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD),
    ]
    client = FakeExperimentLlmClient(lambda req, idx: outcomes[idx])
    events = _events_for(small, ref, count_per_model=3)
    report = run_experiment(_make_deps(client, events, Decimal("0.033")))

    assert report.result.small.cases_total == 1
    assert report.result.small.cases_passed == 1
    assert report.result.small.responses_total == 3
    assert report.result.small.responses_correct == 2

    assert report.result.reference.cases_total == 1
    assert report.result.reference.cases_passed == 0
    assert report.result.reference.responses_total == 3
    assert report.result.reference.responses_correct == 1


def test_reservation_that_does_not_fit_mid_run_stops_with_run_aborted() -> None:
    base = _policy()
    worst_small = _worst_case_for(base, "small", max_tokens=50, case_idx=1)
    worst_ref = _worst_case_for(base, "reference", max_tokens=50, case_idx=1)
    # Solo cabe la primera llamada (small); la segunda (reference) no cabe.
    tight_cap = worst_small + worst_ref * Decimal("0.5")
    policy = _policy_with_cap(tight_cap)
    small = policy.models.small.name

    client = FakeExperimentLlmClient(
        lambda req, idx: Response(
            content=OK_CONTENT, finish_reason="stop", reported_cost_usd=float(worst_small)
        )
    )
    events = [
        ExperimentEvent(
            model_requested=small,
            model_served=small,
            cost_usd=worst_small,
            error_category=None,
        )
    ]
    report = run_experiment(_make_deps(client, events, worst_small, policy=policy))

    # La llamada que sí cabía se ejecutó; ninguna posterior se hizo.
    assert len(client.requests) == 1
    assert client.requests[0].model == small
    assert report.result.verdict == "INCONCLUSIVE"
    assert "run_aborted" in report.verdict_reasons


def test_503_unknown_cost_charges_worst_case_and_guardrail_charges_zero() -> None:
    base = _policy()
    worst_small = _worst_case_for(base, "small", max_tokens=50, case_idx=1)
    worst_ref = _worst_case_for(base, "reference", max_tokens=50, case_idx=1)
    # GuardrailRejection en small carga 0; un 503 en ref carga worst_ref.
    # Con tope = worst_ref exacto, el siguiente intento de small SÍ cabe porque small cargó 0.
    policy_guardrail = _policy_with_cap(worst_ref)
    small = base.models.small.name
    ref = base.models.reference.name
    outcomes_g: list[LlmOutcome] = [
        GuardrailRejection("pii_blocked"),
        InfraError("provider", "http_503"),
        Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=0.0),
    ]
    client_g = FakeExperimentLlmClient(
        lambda req, idx: outcomes_g[idx] if idx < len(outcomes_g) else InfraError("budget")
    )
    events_g = [
        ExperimentEvent(
            model_requested=small, model_served=None, cost_usd=Decimal("0"), error_category=None
        ),
        ExperimentEvent(
            model_requested=ref, model_served=ref, cost_usd=None, error_category="unavailable"
        ),
    ]
    report_g = run_experiment(_make_deps(client_g, events_g, Decimal("0"), policy=policy_guardrail))
    # La primera (GuardrailRejection) cargó 0, la segunda (503) cargó worst_ref y agotó el tope,
    # por lo que el relanzamiento de ref (necesita worst_ref) NO cabe y se corta.
    assert len(client_g.requests) == 2
    assert report_g.result.verdict == "INCONCLUSIVE"
    assert "run_aborted" in report_g.verdict_reasons
    assert worst_small > 0


def test_upstream_error_is_missing_without_relaunch_and_continues() -> None:
    policy = _policy()
    small = policy.models.small.name
    client = FakeExperimentLlmClient(
        lambda req, idx: (
            InfraError("upstream", "invalid_body")
            if idx == 0 and req.model == small
            else Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD)
        )
    )
    events = _events_for(small, policy.models.reference.name, count_per_model=3)
    report = run_experiment(_make_deps(client, events, Decimal("0.033")))

    assert len(client.requests) == 6
    assert report.result.verdict == "INCONCLUSIVE"
    assert "missing_repetitions" in report.verdict_reasons


@pytest.mark.parametrize(
    "fatal",
    [
        InfraError("budget"),
        InfraError("auth", "http_401"),
        PromptContractError(400),
    ],
)
def test_fatal_errors_abort_immediately(fatal: LlmOutcome) -> None:
    client = FakeExperimentLlmClient(lambda req, idx: fatal)
    report = run_experiment(_make_deps(client, [], Decimal("0")))

    assert len(client.requests) == 1
    assert report.result.verdict == "INCONCLUSIVE"
    assert "run_aborted" in report.verdict_reasons


def test_report_costs_come_from_events_not_response_header() -> None:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    # La cabecera reporta FAKE_COST_USD pero los eventos registran 0.001 (small) y 0.010 (ref).
    client = FakeExperimentLlmClient(
        lambda req, idx: Response(
            content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD
        )
    )
    events = _events_for(
        small, ref, count_per_model=3, small_cost=Decimal("0.001"), ref_cost=Decimal("0.010")
    )
    report = run_experiment(_make_deps(client, events, Decimal("0.033")))

    assert report.result.small.known_cost_usd == Decimal("0.003")
    assert report.result.reference.known_cost_usd == Decimal("0.030")


def test_price_drift_stops_the_run_after_the_first_call() -> None:
    client = FakeExperimentLlmClient(
        lambda req, idx: Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=0.001)
    )
    report = run_experiment(_make_deps(client, [], Decimal("0")))

    assert len(client.requests) == 1
    assert report.result.verdict == "INCONCLUSIVE"
    assert "run_aborted" in report.verdict_reasons
    assert report.stopped_reason == "price_drift"


def test_full_40_case_pass_with_real_policy() -> None:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    client = FakeExperimentLlmClient(
        lambda req, idx: Response(
            content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD
        )
    )
    events = _events_for(
        small, ref, count_per_model=120, small_cost=Decimal("0.001"), ref_cost=Decimal("0.010")
    )
    spend = Decimal("120") * (Decimal("0.001") + Decimal("0.010"))
    report = run_experiment(_make_deps(client, events, spend, num_cases=40, policy=policy))

    res = report.result
    assert res.verdict == "PASS"
    assert report.verdict_reasons == []
    assert res.small.cases_passed == 40
    assert res.small.cases_total == 40
    assert res.small.case_rate_low > 0.9
    assert res.small.case_rate_high == pytest.approx(1.0, abs=1e-9)
    assert res.small.attempts == 120
    assert res.small.relaunched == 0
    assert res.small.known_cost_usd == Decimal("0.120")
    assert res.small.cost_per_case_usd == Decimal("0.003")
    assert res.small.cost_per_solved_case_usd == Decimal("0.003")

    assert res.reference.cases_passed == 40
    assert res.reference.attempts == 120
    assert res.reference.known_cost_usd == Decimal("1.200")
    assert res.reference.cost_per_case_usd == Decimal("0.030")
    assert res.reference.cost_per_solved_case_usd == Decimal("0.030")
    assert res.savings_ratio == pytest.approx(0.9)


def test_unknown_cost_on_resolved_503_still_passes_and_records_reason() -> None:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    failed_once = {"done": False}

    def responder(req: LlmRequest, idx: int) -> LlmOutcome:
        del idx
        if req.model == small and not failed_once["done"]:
            failed_once["done"] = True
            return InfraError("provider", "http_503")
        return Response(content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD)

    client = FakeExperimentLlmClient(responder)
    events = [
        ExperimentEvent(
            model_requested=small,
            model_served=small,
            cost_usd=None,
            error_category="unavailable",
        ),
        *_events_for(
            small, ref, count_per_model=120, small_cost=Decimal("0.001"), ref_cost=Decimal("0.010")
        ),
    ]
    spend = Decimal("120") * (Decimal("0.001") + Decimal("0.010"))
    report = run_experiment(_make_deps(client, events, spend, num_cases=40, policy=policy))

    assert report.result.verdict == "PASS"
    assert report.result.small.attempts == 121
    assert report.result.small.relaunched == 1
    assert len(report.result.small.unknown_costs) == 1
    assert report.result.small.unknown_costs[0].reason == "unavailable"
    assert report.result.small.unknown_costs[0].attempts == 1


# --- Conciliación (escenarios separados con reloj falso) -------------------------------------


def _ok_event(model: str = "m", cost: Decimal = Decimal("0.005")) -> ExperimentEvent:
    return ExperimentEvent(
        model_requested=model,
        model_served=model,
        cost_usd=cost,
        error_category=None,
    )


def test_reconcile_matches_immediately() -> None:
    clock = _FakeClock()
    event = _ok_event()
    summary, got = reconcile(
        FakeEventReader([[event]]),
        FakeKeySpendReader([Decimal("0.005")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert summary.ok is True
    assert len(got) == 1
    assert clock.sleeps == []


def test_reconcile_detects_missing_event() -> None:
    clock = _FakeClock()
    summary, _ = reconcile(
        FakeEventReader([[]]),
        FakeKeySpendReader([Decimal("0.005")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert summary.ok is False
    assert "events_count_mismatch" in summary.reasons


def test_reconcile_detects_extra_event() -> None:
    clock = _FakeClock()
    event = _ok_event()
    summary, _ = reconcile(
        FakeEventReader([[event, event]]),
        FakeKeySpendReader([Decimal("0.010")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert summary.ok is False
    assert "events_count_mismatch" in summary.reasons


def test_reconcile_detects_cost_mismatch() -> None:
    clock = _FakeClock()
    summary, _ = reconcile(
        FakeEventReader([[_ok_event(cost=Decimal("0.005"))]]),
        FakeKeySpendReader([Decimal("0.006")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert summary.ok is False
    assert "cost_mismatch" in summary.reasons


def test_reconcile_handles_late_arrival_within_timeout() -> None:
    clock = _FakeClock()
    event = _ok_event()
    summary, got = reconcile(
        FakeEventReader([[], [event]]),
        FakeKeySpendReader([Decimal("0"), Decimal("0.005")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        wait_timeout_s=5.0,
        poll_interval_s=0.5,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert summary.ok is True
    assert len(got) == 1
    assert len(clock.sleeps) >= 1


def test_reconcile_tolerance_boundary_and_exact_decimal_sum() -> None:
    # 0.1 + 0.2 == 0.3 exacto en Decimal.
    clock_ok = _FakeClock()
    sum_summary, _ = reconcile(
        FakeEventReader([[_ok_event(cost=Decimal("0.1")), _ok_event(cost=Decimal("0.2"))]]),
        FakeKeySpendReader([Decimal("0.3")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=2,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock_ok.monotonic,
        sleep=clock_ok.sleep,
    )
    assert sum_summary.ok is True

    # Frontera exacta: diferencia 1e-9 cuadra.
    clock_edge = _FakeClock()
    edge_summary, _ = reconcile(
        FakeEventReader([[_ok_event(cost=Decimal("0.100000000"))]]),
        FakeKeySpendReader([Decimal("0.100000001")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock_edge.monotonic,
        sleep=clock_edge.sleep,
    )
    assert edge_summary.ok is True

    # 2e-9 no cuadra.
    clock_over = _FakeClock()
    over_summary, _ = reconcile(
        FakeEventReader([[_ok_event(cost=Decimal("0.100000000"))]]),
        FakeKeySpendReader([Decimal("0.100000002")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock_over.monotonic,
        sleep=clock_over.sleep,
    )
    assert over_summary.ok is False
    assert "cost_mismatch" in over_summary.reasons


def test_reconcile_waits_when_events_match_but_spend_is_still_behind() -> None:
    clock = _FakeClock()
    event = _ok_event(cost=Decimal("0.005"))
    summary, _ = reconcile(
        FakeEventReader([[event]]),
        FakeKeySpendReader([Decimal("0"), Decimal("0")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert summary.ok is False
    assert "cost_mismatch" in summary.reasons
    assert clock.now >= 1.0
    assert len(clock.sleeps) >= 1


def test_reconcile_rejects_events_from_unexpected_model() -> None:
    clock = _FakeClock()
    summary, _ = reconcile(
        FakeEventReader([[_ok_event(model="intruder-model", cost=Decimal("0.005"))]]),
        FakeKeySpendReader([Decimal("0.005")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        expected_models=frozenset({"small-m", "ref-m"}),
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert summary.ok is False


def test_reconcile_retries_event_reader_error_until_timeout_and_returns_inconclusive() -> None:
    class _FailingEventReader:
        def __init__(self) -> None:
            self.calls = 0

        def fetch_events(self, since: datetime) -> list[ExperimentEvent]:
            del since
            self.calls += 1
            raise EventReadError("db_unavailable")

    clock = _FakeClock()
    reader = _FailingEventReader()
    summary, events = reconcile(
        reader,
        FakeKeySpendReader([Decimal("0")]),
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert summary.ok is False
    assert events == []
    assert reader.calls >= 2
    assert "events_count_mismatch" in summary.reasons


def test_reconcile_retries_spend_reader_error_until_timeout_and_returns_inconclusive() -> None:
    class _FailingSpendReader:
        def __init__(self) -> None:
            self.calls = 0

        def fetch_spend_usd(self, key_alias: str) -> Decimal:
            del key_alias
            self.calls += 1
            raise KeySpendError("proxy_unavailable")

    clock = _FakeClock()
    spend_reader = _FailingSpendReader()
    summary, _ = reconcile(
        FakeEventReader([[_ok_event(cost=Decimal("0.005"))]]),
        spend_reader,
        since=STARTED_AT,
        key_alias="llmgate--experiment",
        expected_attempts=1,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert summary.ok is False
    assert spend_reader.calls >= 2
    assert "cost_mismatch" in summary.reasons


def test_report_contains_no_prompt_or_response_text_and_is_deterministic() -> None:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    secret_content = json.dumps({"answer": RESPONSE_MARKER})
    client1 = FakeExperimentLlmClient(
        lambda req, idx: Response(
            content=secret_content, finish_reason="stop", reported_cost_usd=FAKE_COST_USD
        )
    )
    client2 = FakeExperimentLlmClient(
        lambda req, idx: Response(
            content=secret_content, finish_reason="stop", reported_cost_usd=FAKE_COST_USD
        )
    )
    events = _events_for(small, ref, count_per_model=3)
    report1 = run_experiment(_make_deps(client1, events, Decimal("0.033")))
    report2 = run_experiment(_make_deps(client2, events, Decimal("0.033")))

    raw1 = to_deterministic_json(report1)
    raw2 = to_deterministic_json(report2)

    assert raw1 == raw2
    assert PROMPT_MARKER not in raw1
    assert RESPONSE_MARKER not in raw1
    parsed = json.loads(raw1)
    assert parsed.get("result", {}).get("commit_sha") == COMMIT_SHA
