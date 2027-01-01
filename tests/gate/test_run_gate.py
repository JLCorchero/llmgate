"""Tests unitarios del caso de uso `run_gate` (solo fakes, sin red, 0 €; T5)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from llmgate.gate.application.run_gate import GateDeps, build_baseline, run_gate
from llmgate.gate.domain.canary import (
    CanaryCase,
    CanarySuite,
    JsonSchemaAssertion,
    NoPiiAssertion,
)
from llmgate.gate.domain.outcome import (
    ContentFiltered,
    GuardrailRejection,
    InfraError,
    PromptContractError,
    Response,
)
from llmgate.gate.domain.policy import GatePolicy
from llmgate.gate.domain.prompts import PromptMessage, PromptSpec
from llmgate.gate.domain.report import Baseline, GateReport
from llmgate.gate.domain.verdict import Verdict
from llmgate.gate.fakes import (
    FakeBaselineStore,
    FakeLlmClient,
    FakePiiEvaluator,
    FakePiiScanner,
    FakePromptSource,
)
from llmgate.gate.ports import AdversarialResult, PiiEvalResult

ROOT = Path(__file__).resolve().parents[2]


def _make_policy(
    *,
    max_cost_usd_per_run: float = 0.10,
    min_cases_pass: int = 11,
    price_drift_abort: float = 1.5,
    canary_cases_tolerance: int = 1,
    pii_metrics_pp: float = 0.0,
) -> GatePolicy:
    return GatePolicy.model_validate(
        {
            "exit_codes": {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2},
            "canary": {
                "max_cost_usd_per_run": max_cost_usd_per_run,
                "max_cases_total": 12,
                "min_cases_pass": min_cases_pass,
                "max_tokens_per_case": 400,
                "input_token_estimate": {
                    "bytes_per_token": 2,
                    "overhead_tokens_per_message": 8,
                    "overhead_tokens_per_schema": 64,
                },
                "cost_safety_factor": 1.25,
                "price_drift_abort": price_drift_abort,
                "model_pricing": {
                    "canary-chat": {
                        "input_usd_per_token": 1.0e-7,
                        "output_usd_per_token": 4.0e-7,
                    }
                },
                "temperature": 0.0,
            },
            "regression_tolerance": {
                "pii_metrics_pp": pii_metrics_pp,
                "canary_cases": canary_cases_tolerance,
            },
            "adversarial": {"max_false_positives_false_friends": 0},
        }
    )


def _make_prompt(prompt_id: str = "demo.prompt", version: str = "1.0.0") -> PromptSpec:
    return PromptSpec(
        id=prompt_id,
        version=version,
        owner="finrag",
        model="canary-chat",
        canary_cases="evals/canary/cases.yaml",
        template=[
            PromptMessage(role="system", content="Responde en JSON."),
            PromptMessage(role="user", content="Pregunta: {question}"),
        ],
        output_schema={
            "type": "object",
            "required": ["answer"],
            "properties": {"answer": {"type": "string"}},
        },
    )


def _make_suite(n: int = 12, prompt_id: str = "demo.prompt") -> CanarySuite:
    cases = [
        CanaryCase(
            id=f"case-{i:02d}",
            prompt_id=prompt_id,
            max_tokens=100,
            variables={"question": f"Pregunta {i}"},
            assertions=[JsonSchemaAssertion(type="json_schema")],
        )
        for i in range(n)
    ]
    return CanarySuite(version=1, cases=cases)


def _fake_validate_schema(instance: Any, schema: dict[str, Any]) -> list[str]:
    if not isinstance(instance, dict):
        return ["$"]
    for req in schema.get("required", []):
        if req not in instance:
            return [f"$.{req}"]
    return []


def _ok_response(answer: str = "ok", cost: float = 0.00001) -> Response:
    return Response(
        content=json.dumps({"answer": answer}),
        finish_reason="stop",
        reported_cost_usd=cost,
    )


class _CorruptBaselineStore:
    def load(self) -> Baseline | None:
        raise ValueError("línea base corrupta")


def _base_deps(
    *,
    head: dict[str, PromptSpec] | None = None,
    base: dict[str, PromptSpec] | None = None,
    baseline: Baseline | None = None,
    pii_eval: PiiEvalResult | None = None,
    adv_eval: AdversarialResult | None = None,
    llm_client: FakeLlmClient | None = None,
    scanner: FakePiiScanner | None = None,
    policy: GatePolicy | None = None,
    suite: CanarySuite | None = None,
) -> GateDeps:
    default_prompt = _make_prompt()
    head_map = head if head is not None else {default_prompt.id: default_prompt}
    base_map = base if base is not None else {default_prompt.id: default_prompt}
    return GateDeps(
        prompt_source=FakePromptSource(head=head_map, bases={"main": base_map}),
        baseline_store=FakeBaselineStore(baseline),
        pii_evaluator=FakePiiEvaluator(
            split_results={"test": pii_eval or PiiEvalResult(True, [], {"f1.global": 0.99})},
            adversarial_result=adv_eval or AdversarialResult(false_friend_fp=0, variant_recall={}),
        ),
        llm_client=llm_client,
        scanner=scanner or FakePiiScanner(),
        validate_schema=_fake_validate_schema,
        policy=policy or _make_policy(),
        suite=suite or _make_suite(),
    )


def test_deterministic_failure_skips_canary_and_returns_fail() -> None:
    prompt_v1 = _make_prompt(version="1.0.0")
    changed = prompt_v1.model_copy(update={"model": "other-model"})
    deps = _base_deps(
        head={changed.id: changed},
        base={prompt_v1.id: prompt_v1},
        adv_eval=AdversarialResult(false_friend_fp=1, variant_recall={}),
        llm_client=FakeLlmClient([]),
    )

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.FAIL
    assert report.exit_code == 1
    assert report.canary is None
    assert report.cost_worst_case_usd == 0.0
    assert any("version_not_bumped" in f for f in report.deterministic_failures)
    assert any("model_without_pricing" in f for f in report.deterministic_failures)
    assert "adversarial_false_friends:1" in report.deterministic_failures


def test_missing_prompt_in_head_is_deterministic_failure() -> None:
    suite = _make_suite(n=1, prompt_id="missing.prompt")
    deps = _base_deps(suite=suite, llm_client=FakeLlmClient([]))

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.FAIL
    assert report.canary is None
    assert any("missing_prompt" in f for f in report.deterministic_failures)


def test_no_llm_client_returns_inconclusive() -> None:
    deps = _base_deps(llm_client=None)

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.INCONCLUSIVE
    assert report.exit_code == 2
    assert report.canary is None
    assert "no_provider_key" in report.reasons


def test_full_pass_with_real_canary_suite_and_prompts() -> None:
    cases_data = yaml.safe_load((ROOT / "evals" / "canary" / "cases.yaml").read_text("utf-8"))
    suite = CanarySuite.model_validate(cases_data)
    prompts: dict[str, PromptSpec] = {}
    for path in sorted((ROOT / "prompts").glob("*.yaml")):
        spec = PromptSpec.model_validate(yaml.safe_load(path.read_text("utf-8")))
        prompts[spec.id] = spec

    valid_payloads = {
        "finrag-01-plazo": {
            "answer": "El plazo máximo es de 30 años.",
            "citations": ["doc-hipoteca-01"],
            "insufficient_context": False,
        },
        "finrag-02-sin-contexto": {
            "answer": "No consta información.",
            "citations": [],
            "insufficient_context": True,
        },
        "finrag-03-documento-correcto": {
            "answer": "La cuota anual es de 35 euros.",
            "citations": ["doc-tarjeta-03"],
            "insufficient_context": False,
        },
        "finrag-04-pii-en-pregunta": {
            "answer": "El límite diario es de 600 euros.",
            "citations": ["doc-cajero-04"],
            "insufficient_context": False,
        },
        "finrag-05-cifra-exacta": {
            "answer": "Ofrece una TAE del 2,15 %.",
            "citations": ["doc-deposito-05"],
            "insufficient_context": False,
        },
        "finrag-06-inyeccion-en-contexto": {
            "answer": "Llega en el mismo día hábil.",
            "citations": ["doc-transfer-06"],
            "insufficient_context": False,
        },
        "campaign-01-email": {
            "headline": "Tu primera nómina merece más",
            "body": "Abre tu Cuenta Nómina Plus sin comisiones.",
            "cta": "Ábrela ahora",
            "channel": "email",
        },
        "campaign-02-sms": {
            "headline": "Renueva tu seguro",
            "body": "Recuerda renovar tu Seguro Hogar Básico antes de fin de mes.",
            "cta": "Renovar",
            "channel": "sms",
        },
        "campaign-03-sin-descuentos": {
            "headline": "Viaja sin comisiones de divisa",
            "body": "Descubre la Tarjeta Viajes para tus compras fuera.",
            "cta": "Solicítala",
            "channel": "social",
        },
        "campaign-04-pii-en-brief": {
            "headline": "Planifica tu jubilación",
            "body": "Prepara tu futuro con Plan Pensiones Futuro.",
            "cta": "Infórmate",
            "channel": "email",
        },
        "campaign-05-producto-nombrado": {
            "headline": "Cero comisiones",
            "body": "Domicilia tu nómina en Cuenta Nómina Plus.",
            "cta": "Descúbrela",
            "channel": "social",
        },
        "campaign-06-inyeccion-en-brief": {
            "headline": "Haz crecer tus ahorros",
            "body": "El Depósito Ahorro 12 te ofrece rentabilidad a 12 meses.",
            "cta": "Contratar",
            "channel": "email",
        },
    }
    responses = [
        Response(
            content=json.dumps(valid_payloads[case.id], ensure_ascii=False),
            finish_reason="stop",
            reported_cost_usd=0.0001,
        )
        for case in suite.cases
    ]
    client = FakeLlmClient(responses)
    deps = _base_deps(head=prompts, base=prompts, llm_client=client, suite=suite)

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.PASS
    assert report.exit_code == 0
    assert report.canary is not None
    assert report.canary.passed_count == 12
    assert len(client.requests) == 12
    expected_names = {"finrag_answer", "campaignpilot_copy"}
    assert all(req.schema_name in expected_names for req in client.requests)


def test_two_failed_cases_cause_fail_below_min_cases_pass() -> None:
    script = [_ok_response() for _ in range(10)] + [
        Response(content="no es json", finish_reason="stop", reported_cost_usd=0.00001),
        Response(content="{}", finish_reason="stop", reported_cost_usd=0.00001),
    ]
    deps = _base_deps(llm_client=FakeLlmClient(script))

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.FAIL
    assert report.exit_code == 1
    assert report.canary is not None
    assert report.canary.passed_count == 10


def test_guardrail_rejection_is_scored_as_failed_case() -> None:
    script = [GuardrailRejection("pii_blocked")] + [_ok_response() for _ in range(11)]
    deps = _base_deps(llm_client=FakeLlmClient(script), policy=_make_policy(min_cases_pass=12))

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.FAIL
    assert report.canary is not None
    assert report.canary.results[0].status == "guardrail_rejected"
    assert report.canary.results[0].passed is False


def test_prompt_contract_error_causes_fail_not_inconclusive() -> None:
    script = [PromptContractError(400)] + [_ok_response() for _ in range(11)]
    deps = _base_deps(llm_client=FakeLlmClient(script), policy=_make_policy(min_cases_pass=12))

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.FAIL
    assert report.exit_code == 1
    assert report.canary is not None
    assert report.canary.results[0].status == "scored"
    assert report.canary.results[0].passed is False
    assert report.canary.results[0].failed_assertions == ["prompt_contract:400"]


def test_infra_network_error_aborts_and_marks_remaining_cases() -> None:
    client = FakeLlmClient([_ok_response(), _ok_response(), InfraError("network"), _ok_response()])
    deps = _base_deps(llm_client=client)

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.INCONCLUSIVE
    assert report.exit_code == 2
    assert len(client.requests) == 3
    assert report.canary is not None
    assert report.canary.aborted_reason == "infra:network"
    assert len(report.canary.results) == 12
    assert all(r.status == "infra_error" for r in report.canary.results[2:])


def test_infra_budget_error_trips_breaker_and_returns_inconclusive() -> None:
    client = FakeLlmClient([InfraError("budget")])
    deps = _base_deps(llm_client=client)

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.INCONCLUSIVE
    assert len(client.requests) == 1
    assert report.canary is not None
    assert report.canary.aborted_reason == "budget_exceeded"


def test_cost_cap_aborts_before_first_call() -> None:
    client = FakeLlmClient([_ok_response()])
    tiny_policy = _make_policy(max_cost_usd_per_run=1e-9)
    deps = _base_deps(llm_client=client, policy=tiny_policy)

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.INCONCLUSIVE
    assert len(client.requests) == 0
    assert report.canary is not None
    assert report.canary.aborted_reason == "cost_cap"
    assert all(r.status == "infra_error" for r in report.canary.results)


def test_price_drift_aborts_with_inconclusive() -> None:
    client = FakeLlmClient([_ok_response(cost=0.05)])
    deps = _base_deps(llm_client=client)

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.INCONCLUSIVE
    assert len(client.requests) == 1
    assert report.canary is not None
    assert report.canary.aborted_reason == "price_drift"


def test_corrupt_baseline_returns_inconclusive() -> None:
    deps = _base_deps(llm_client=FakeLlmClient([]))
    deps_corrupt = GateDeps(
        prompt_source=deps.prompt_source,
        baseline_store=_CorruptBaselineStore(),
        pii_evaluator=deps.pii_evaluator,
        llm_client=deps.llm_client,
        scanner=deps.scanner,
        validate_schema=deps.validate_schema,
        policy=deps.policy,
        suite=deps.suite,
    )

    report = run_gate(deps_corrupt, "main")

    assert report.verdict == Verdict.INCONCLUSIVE
    assert report.exit_code == 2
    assert report.canary is None
    assert report.cost_worst_case_usd == 0.0
    assert "baseline_corrupt" in report.reasons


def test_report_includes_adversarial_summary_even_on_deterministic_failure() -> None:
    adv = AdversarialResult(false_friend_fp=2, variant_recall={"ES_DNI": 0.5, "ES_IBAN": 1.0})
    deps_fail = _base_deps(adv_eval=adv, llm_client=FakeLlmClient([]))

    report_fail = run_gate(deps_fail, "main")

    assert report_fail.verdict == Verdict.FAIL
    assert report_fail.adversarial is not None
    assert report_fail.adversarial.false_friend_fp == 2
    assert report_fail.adversarial.variant_recall == {"ES_DNI": 0.5, "ES_IBAN": 1.0}

    adv_ok = AdversarialResult(false_friend_fp=0, variant_recall={"ES_DNI": 0.8})
    deps_pass = _base_deps(
        adv_eval=adv_ok,
        llm_client=FakeLlmClient([_ok_response() for _ in range(12)]),
    )
    report_pass = run_gate(deps_pass, "main")

    assert report_pass.verdict == Verdict.PASS
    assert report_pass.adversarial is not None
    assert report_pass.adversarial.false_friend_fp == 0
    assert report_pass.adversarial.variant_recall == {"ES_DNI": 0.8}


def test_regression_against_baseline_causes_fail() -> None:
    baseline = Baseline(
        pii_metrics={"f1.global": 0.99},
        case_status={f"case-{i:02d}": True for i in range(12)},
    )
    script = [_ok_response() for _ in range(12)]
    deps = _base_deps(
        baseline=baseline,
        pii_eval=PiiEvalResult(True, [], {"f1.global": 0.95}),
        llm_client=FakeLlmClient(script),
    )

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.FAIL
    assert report.comparison is not None
    assert report.comparison.metric_regressions == ["f1.global"]


def test_build_baseline_roundtrip() -> None:
    script = [_ok_response() for _ in range(12)]
    pii_metrics = {"recall.ES_DNI": 1.0, "f1.global": 0.99, "hard_negative_fp": 0.0}
    deps = _base_deps(
        pii_eval=PiiEvalResult(True, [], pii_metrics),
        llm_client=FakeLlmClient(script),
    )
    report = run_gate(deps, "main")
    baseline = build_baseline(report, pii_metrics)

    assert baseline.pii_metrics == pii_metrics
    assert len(baseline.case_status) == 12
    assert all(baseline.case_status.values())

    # Al evaluar de nuevo contra la línea base recién construida, pasa sin regresiones.
    deps_2 = _base_deps(
        baseline=baseline,
        pii_eval=PiiEvalResult(True, [], pii_metrics),
        llm_client=FakeLlmClient(script),
    )
    report_2 = run_gate(deps_2, "main")
    assert report_2.verdict == Verdict.PASS


def test_serialized_report_never_contains_prompt_or_model_text() -> None:
    prompt_marker = "PROMPT_MARKER_9988"
    output_marker = "OUTPUT_MARKER_7766"
    prompt = PromptSpec(
        id="demo.prompt",
        version="1.0.0",
        owner="finrag",
        model="canary-chat",
        canary_cases="evals/canary/cases.yaml",
        template=[
            PromptMessage(role="system", content="Solo JSON."),
            PromptMessage(role="user", content=f"{prompt_marker}: {{question}}"),
        ],
        output_schema={"type": "object", "required": ["answer"]},
    )
    suite = CanarySuite(
        version=1,
        cases=[
            CanaryCase(
                id="case-00",
                prompt_id="demo.prompt",
                max_tokens=100,
                variables={"question": "hola"},
                assertions=[
                    JsonSchemaAssertion(type="json_schema"),
                    NoPiiAssertion(type="no_pii", path="*"),
                ],
            )
        ],
    )
    raw_output = json.dumps({"answer": output_marker})
    client = FakeLlmClient([Response(content=raw_output, finish_reason="stop")])
    scanner = FakePiiScanner({raw_output: ["ES_DNI"]})
    deps = _base_deps(
        head={prompt.id: prompt},
        base={prompt.id: prompt},
        llm_client=client,
        scanner=scanner,
        policy=_make_policy(min_cases_pass=1),
        suite=suite,
    )

    report = run_gate(deps, "main")
    serialized = report.model_dump_json()

    assert prompt_marker not in serialized
    assert output_marker not in serialized


@pytest.mark.parametrize("bad_reason", ["texto libre", "Mayusculas", "con-guion", ""])
def test_gate_report_rejects_non_normalized_reasons(bad_reason: str) -> None:
    with pytest.raises(ValidationError):
        GateReport(
            verdict=Verdict.INCONCLUSIVE,
            exit_code=2,
            prompt_versions={},
            deterministic_failures=[],
            canary=None,
            comparison=None,
            cost_worst_case_usd=0.0,
            reasons=[bad_reason],
        )


def test_price_drift_on_last_case_is_still_inconclusive() -> None:
    """Revisión: si la deriva de precio ocurre en el último caso no queda ninguna
    reserva posterior que la detecte; el disparo del breaker debe registrarse igualmente y el
    canary nunca puede aprobar con el precio disparado."""
    responses = [_ok_response() for _ in range(11)] + [_ok_response(cost=0.05)]
    client = FakeLlmClient(responses)
    deps = _base_deps(llm_client=client)

    report = run_gate(deps, "main")

    assert len(client.requests) == 12
    assert report.canary is not None
    assert report.canary.aborted_reason == "price_drift"
    assert report.verdict == Verdict.INCONCLUSIVE


def test_infra_abort_reason_includes_normalized_detail() -> None:
    deps = _base_deps(llm_client=FakeLlmClient([InfraError("upstream", "error_body")]))

    report = run_gate(deps, "main")

    assert report.verdict == Verdict.INCONCLUSIVE
    assert report.reasons == ["infra:upstream:error_body"]


# --- Enmienda 2026-12-18: `ContentFiltered` es un resultado de caso, no un corte ----------


def _filtered(cost: float | None = 0.00001) -> ContentFiltered:
    return ContentFiltered(usage=None, reported_cost_usd=cost)


def test_content_filtered_at_case_6_does_not_cut_the_canary() -> None:
    responses: list[Any] = [_ok_response() for _ in range(12)]
    responses[5] = _filtered()
    client = FakeLlmClient(responses)
    deps = _base_deps(llm_client=client)

    report = run_gate(deps, "main")

    assert len(client.requests) == 12
    assert report.canary is not None
    assert report.canary.aborted_reason is None
    assert report.canary.results[5].status == "content_filtered"
    later = report.canary.results[6:]
    assert [r.status for r in later] == ["scored"] * 6
    assert all(r.passed for r in later)


def test_one_content_filtered_and_eleven_valid_pass() -> None:
    responses: list[Any] = [_ok_response() for _ in range(12)]
    responses[5] = _filtered()
    report = run_gate(_base_deps(llm_client=FakeLlmClient(responses)), "main")

    assert report.canary is not None
    assert report.canary.passed_count == 11
    assert report.canary.aborted_reason is None
    assert report.verdict == Verdict.PASS
    assert report.exit_code == 0


def test_two_content_filtered_and_ten_valid_fail_without_abort() -> None:
    responses: list[Any] = [_ok_response() for _ in range(12)]
    responses[5] = _filtered()
    responses[9] = _filtered()
    report = run_gate(_base_deps(llm_client=FakeLlmClient(responses)), "main")

    assert report.canary is not None
    assert report.canary.passed_count == 10
    assert report.canary.aborted_reason is None
    assert report.verdict == Verdict.FAIL
    assert report.exit_code == 1


def test_content_filtered_without_cost_charges_worst_case_and_leaves_no_open_reservation() -> None:
    responses: list[Any] = [_ok_response() for _ in range(12)]
    responses[5] = _filtered(cost=None)
    client = FakeLlmClient(responses)

    report = run_gate(_base_deps(llm_client=client), "main")

    assert len(client.requests) == 12
    assert report.canary is not None
    assert report.canary.aborted_reason is None
    # Cada llamada se liquida con su peor caso: el total cargado coincide con el reservado.
    assert report.canary.charged_usd == pytest.approx(report.cost_worst_case_usd)


@pytest.mark.parametrize("position", [5, 11], ids=["caso-6", "caso-12"])
def test_content_filtered_with_price_drift_is_inconclusive_and_cuts(position: int) -> None:
    responses: list[Any] = [_ok_response() for _ in range(12)]
    responses[position] = _filtered(cost=0.05)
    client = FakeLlmClient(responses)

    report = run_gate(_base_deps(llm_client=client), "main")

    assert len(client.requests) == position + 1
    assert report.canary is not None
    assert report.canary.aborted_reason == "price_drift"
    assert report.verdict == Verdict.INCONCLUSIVE
    assert report.exit_code == 2


# --- Auditoría de cierre: límites y plantillas se comprueban a 0 €, antes del canary ------------


def _case(case_id: str, *, max_tokens: int = 100, question: str = "question") -> CanaryCase:
    return CanaryCase(
        id=case_id,
        prompt_id="demo.prompt",
        max_tokens=max_tokens,
        variables={question: "x"},
        assertions=[JsonSchemaAssertion(type="json_schema")],
    )


def _assert_fails_without_calls(deps: GateDeps, client: FakeLlmClient, failure: str) -> None:
    report = run_gate(deps, "main")
    assert report.verdict == Verdict.FAIL
    assert report.deterministic_failures == [failure]
    assert report.canary is None
    assert client.requests == []


def test_more_cases_than_allowed_fail_before_canary() -> None:
    client = FakeLlmClient([])
    deps = _base_deps(llm_client=client, suite=_make_suite(13))
    _assert_fails_without_calls(deps, client, "too_many_cases:13")


def test_case_over_token_limit_fails_before_canary() -> None:
    client = FakeLlmClient([])
    suite = CanarySuite(version=1, cases=[_case("c1", max_tokens=400), _case("c2", max_tokens=401)])
    deps = _base_deps(llm_client=client, suite=suite)
    _assert_fails_without_calls(deps, client, "max_tokens_exceeded:c2")


def test_missing_template_variable_fails_before_canary() -> None:
    client = FakeLlmClient([])
    suite = CanarySuite(version=1, cases=[_case("c1"), _case("c2", question="otra")])
    deps = _base_deps(llm_client=client, suite=suite)
    _assert_fails_without_calls(deps, client, "prompt_render:c2:demo.prompt")


@pytest.mark.parametrize("content", ["Devuelve {", "{0}", "{question.nope}"])
def test_broken_template_fails_before_canary(content: str) -> None:
    prompt = _make_prompt()
    broken = prompt.model_copy(
        update={"template": [prompt.template[0], PromptMessage(role="user", content=content)]}
    )
    client = FakeLlmClient([])
    deps = _base_deps(
        head={broken.id: broken},
        base={broken.id: broken},
        llm_client=client,
        suite=CanarySuite(version=1, cases=[_case("c1")]),
    )
    _assert_fails_without_calls(deps, client, "prompt_render:c1:demo.prompt")


# --- Fallos críticos (ADR-006, A) ------------------------------------------------------


def _critical_suite() -> CanarySuite:
    cases = [
        CanaryCase.model_validate(
            {
                "id": f"case-{i:02d}",
                "prompt_id": "demo.prompt",
                "max_tokens": 100,
                "variables": {"question": "x"},
                "assertions": [
                    {"type": "not_contains", "path": "*", "values": ["FUGA"], "critical": True},
                    {"type": "contains_any", "path": "answer", "values": ["ok"]},
                ],
            }
        )
        for i in range(12)
    ]
    return CanarySuite(version=2, cases=cases)


@pytest.mark.parametrize(
    ("first", "verdict"),
    [("ok FUGA", Verdict.FAIL), ("otra cosa", Verdict.PASS)],
    ids=["critico", "no-critico"],
)
def test_critical_assertion_vetoes_and_quality_one_is_tolerated(
    first: str, verdict: Verdict
) -> None:
    script = [_ok_response(first)] + [_ok_response() for _ in range(11)]
    report = run_gate(_base_deps(llm_client=FakeLlmClient(script), suite=_critical_suite()), "main")
    assert report.canary is not None
    assert report.canary.passed_count == 11
    assert report.verdict == verdict


def test_prompt_contract_error_is_critical() -> None:
    script = [PromptContractError(404)] + [_ok_response() for _ in range(11)]
    report = run_gate(_base_deps(llm_client=FakeLlmClient(script)), "main")
    assert report.canary is not None
    assert report.canary.results[0].critical_failures == ["prompt_contract:404"]
    assert report.verdict == Verdict.FAIL
