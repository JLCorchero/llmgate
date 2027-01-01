"""Renderizado del informe del Eval Gate a Markdown y HTML (T6): salida acotada y privacidad."""

from __future__ import annotations

import json
from typing import Any

import pytest

from llmgate.gate.adapters.render import MARKER, render_html, render_markdown
from llmgate.gate.application.run_gate import GateDeps, run_gate
from llmgate.gate.domain.canary import (
    CanaryCase,
    CanarySuite,
    CaseResult,
    JsonSchemaAssertion,
)
from llmgate.gate.domain.outcome import Response, classify
from llmgate.gate.domain.policy import GatePolicy
from llmgate.gate.domain.prompts import PromptMessage, PromptSpec
from llmgate.gate.domain.report import (
    AdversarialSummary,
    CanarySummary,
    Comparison,
    GateReport,
)
from llmgate.gate.domain.verdict import Verdict
from llmgate.gate.fakes import (
    FakeBaselineStore,
    FakeLlmClient,
    FakePiiEvaluator,
    FakePiiScanner,
    FakePromptSource,
)


def _case(case_id: str, passed: bool, failed: list[str] | None = None) -> CaseResult:
    return CaseResult(
        case_id=case_id,
        status="scored",
        passed=passed,
        failed_assertions=failed or [],
    )


def _canary(aborted: str | None = None) -> CanarySummary:
    return CanarySummary(
        results=[_case("caso-01", True), _case("caso-02", False, ["equals:answer"])],
        charged_usd=0.000123,
        aborted_reason=aborted,
    )


def _comparison(*, absolute_only: bool = False) -> Comparison:
    return Comparison(
        absolute_only=absolute_only,
        metric_deltas={} if absolute_only else {"recall.ES_DNI": 0.0, "precision.global": -1.5},
        metric_regressions=[],
        newly_failing_cases=[],
        within_tolerance=True,
    )


def _report(verdict: Verdict = Verdict.PASS, exit_code: int = 0, **overrides: Any) -> GateReport:
    fields: dict[str, Any] = {
        "verdict": verdict,
        "exit_code": exit_code,
        "prompt_versions": {"finrag.answer": "1.0.0"},
        "deterministic_failures": [],
        "canary": _canary(),
        "comparison": _comparison(),
        "cost_worst_case_usd": 0.012345,
        "reasons": [],
        "adversarial": AdversarialSummary(false_friend_fp=0, variant_recall={"dni_puntos": 0.5}),
        "pii_metrics": {"recall.ES_DNI": 1.0, "precision.global": 0.95},
    }
    fields.update(overrides)
    return GateReport(**fields)


# --- Markdown ------------------------------------------------------------------------


def test_markdown_starts_with_marker() -> None:
    assert render_markdown(_report()).startswith(MARKER)


@pytest.mark.parametrize(
    ("verdict", "exit_code", "emoji"),
    [
        (Verdict.PASS, 0, "✅"),
        (Verdict.FAIL, 1, "❌"),
        (Verdict.INCONCLUSIVE, 2, "⚠️"),
    ],
)
def test_markdown_headline_has_verdict_emoji_and_exit_code(
    verdict: Verdict, exit_code: int, emoji: str
) -> None:
    md = render_markdown(_report(verdict, exit_code, canary=None, comparison=None))
    headline = next(line for line in md.splitlines() if line.startswith("## "))
    assert emoji in headline
    assert verdict.value in headline
    assert f"código de salida {exit_code}" in headline


def test_absolute_only_comparison_says_there_is_no_baseline() -> None:
    md = render_markdown(_report(comparison=_comparison(absolute_only=True)))
    assert "sin línea base: solo umbrales absolutos" in md


def test_comparison_with_baseline_does_not_claim_absolute_only() -> None:
    md = render_markdown(_report(comparison=_comparison()))
    assert "sin línea base" not in md


def test_delta_column_shows_signed_percentage_points() -> None:
    md = render_markdown(_report())
    assert "+0,000 pp" in md
    assert "\u22121,500 pp" in md


def test_abort_reason_is_shown() -> None:
    md = render_markdown(_report(canary=_canary(aborted="budget_exceeded")))
    assert "budget_exceeded" in md


def test_no_canary_section_without_canary() -> None:
    md = render_markdown(_report(canary=None, comparison=None, adversarial=None))
    assert "Canary" not in md


def test_deterministic_failures_are_listed_or_reported_as_none() -> None:
    with_failure = render_markdown(
        _report(
            deterministic_failures=["version_not_bumped:finrag.answer"],
            canary=None,
            comparison=None,
            adversarial=None,
        )
    )
    assert "version_not_bumped:finrag.answer" in with_failure

    without_failure = render_markdown(_report(canary=None, comparison=None, adversarial=None))
    assert "sin fallos" in without_failure


def test_markdown_neutralizes_special_characters_in_cells() -> None:
    hostile = CanarySummary(
        results=[_case("caso|`<b>\nx", False, ["equals:a|b"])],
        charged_usd=0.0,
        aborted_reason=None,
    )
    md = render_markdown(_report(canary=hostile, comparison=None))
    assert "<b>" not in md
    assert "caso|" not in md
    assert "\nx" not in md
    assert "caso&#124;" in md


# --- HTML ----------------------------------------------------------------------------


def test_html_is_self_contained_document() -> None:
    html = render_html(_report())
    assert html.startswith("<!DOCTYPE html>")
    assert '<meta charset="utf-8">' in html


def test_html_escapes_hostile_case_id() -> None:
    hostile = '<script>alert(1)</script>"&'
    report = _report(
        canary=CanarySummary(results=[_case(hostile, True)], charged_usd=0.0, aborted_reason=None),
        comparison=None,
    )
    html = render_html(report)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&quot;" in html
    assert "&amp;" in html


@pytest.mark.parametrize("forbidden", ["http://", "https://", "<script", "src="])
def test_html_has_no_external_resources_or_scripts(forbidden: str) -> None:
    assert forbidden not in render_html(_report())


def test_html_states_absolute_only_like_markdown() -> None:
    html = render_html(_report(comparison=_comparison(absolute_only=True)))
    assert "sin línea base: solo umbrales absolutos" in html


# --- Privacidad ----------------------------------------------------------------------

PII_CASE = "caso-12345678Z"
PII_ASSERTION = "equals:ES9121000418450200051332"
SECRET_LIKE = "sk-test-abc123"  # noqa: S105 - valor ficticio de test


def test_renderers_show_exactly_the_text_fields_of_the_report() -> None:
    report = _report(
        canary=CanarySummary(
            results=[
                _case(PII_CASE, False, [PII_ASSERTION, f"contains_any:{SECRET_LIKE}"]),
            ],
            charged_usd=0.0,
            aborted_reason=None,
        ),
        comparison=None,
        pii_metrics={"recall.ES_12345678Z": 1.0, f"precision.{SECRET_LIKE}": 0.5},
    )
    md = render_markdown(report)
    html = render_html(report)
    for value in (PII_CASE, PII_ASSERTION, SECRET_LIKE, "12345678Z"):
        assert value in md
        assert value in html


RESPONSE_MARKER = "MARCADOR-RESPUESTA-9f3a"
PROMPT_MARKER = "MARCADOR-PROMPT-7c1d"


def _policy() -> GatePolicy:
    return GatePolicy.model_validate(
        {
            "exit_codes": {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2},
            "canary": {
                "max_cost_usd_per_run": 0.10,
                "max_cases_total": 12,
                "min_cases_pass": 1,
                "max_tokens_per_case": 400,
                "input_token_estimate": {
                    "bytes_per_token": 2,
                    "overhead_tokens_per_message": 8,
                    "overhead_tokens_per_schema": 64,
                },
                "cost_safety_factor": 1.25,
                "price_drift_abort": 1.5,
                "model_pricing": {
                    "canary-chat": {"input_usd_per_token": 1.0e-7, "output_usd_per_token": 4.0e-7}
                },
                "temperature": 0.0,
            },
            "regression_tolerance": {"pii_metrics_pp": 0, "canary_cases": 1},
            "adversarial": {"max_false_positives_false_friends": 0},
        }
    )


def test_run_gate_output_never_contains_model_response_or_rendered_prompt() -> None:
    prompt = PromptSpec(
        id="demo.prompt",
        version="1.0.0",
        owner="finrag",
        model="canary-chat",
        canary_cases="evals/canary/cases.yaml",
        template=[PromptMessage(role="user", content="Pregunta: {question}")],
        output_schema={"type": "object", "required": ["answer"]},
    )
    suite = CanarySuite(
        version=1,
        cases=[
            CanaryCase(
                id="c1",
                prompt_id="demo.prompt",
                max_tokens=100,
                variables={"question": PROMPT_MARKER},
                assertions=[JsonSchemaAssertion(type="json_schema")],
            )
        ],
    )
    client = FakeLlmClient(
        [
            Response(
                content=json.dumps({"otro": RESPONSE_MARKER}),
                finish_reason="stop",
                reported_cost_usd=0.0001,
            )
        ]
    )
    deps = GateDeps(
        prompt_source=FakePromptSource({prompt.id: prompt}, {"main": {prompt.id: prompt}}),
        baseline_store=FakeBaselineStore(None),
        pii_evaluator=FakePiiEvaluator(),
        llm_client=client,
        scanner=FakePiiScanner(),
        validate_schema=lambda inst, schema: (
            [] if isinstance(inst, dict) and "answer" in inst else ["$.answer"]
        ),
        policy=_policy(),
        suite=suite,
    )

    report = run_gate(deps, "main")

    assert report.canary is not None
    assert report.canary.results[0].passed is False
    assert PROMPT_MARKER in client.requests[0].messages[-1]["content"]
    for rendered in (report.model_dump_json(), render_markdown(report), render_html(report)):
        assert RESPONSE_MARKER not in rendered
        assert PROMPT_MARKER not in rendered


def test_content_filter_partial_content_never_reaches_the_report() -> None:
    """Enmienda 2026-12-18: el contenido parcial de un `content_filter` (con PII y un secreto
    sintéticos) no debe aparecer en ningún formato; el estado sí debe verse."""
    prompt = PromptSpec(
        id="demo.prompt",
        version="1.0.0",
        owner="finrag",
        model="canary-chat",
        canary_cases="evals/canary/cases.yaml",
        template=[PromptMessage(role="user", content="Pregunta: {question}")],
        output_schema={"type": "object", "required": ["answer"]},
    )
    suite = CanarySuite(
        version=1,
        cases=[
            CanaryCase(
                id="c1",
                prompt_id="demo.prompt",
                max_tokens=100,
                variables={"question": "hola"},
                assertions=[JsonSchemaAssertion(type="json_schema")],
            )
        ],
    )
    leaked_body = json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": '{"answer": "DNI 48213976L sk-secret123',
                    },
                    "finish_reason": "content_filter",
                }
            ]
        }
    ).encode("utf-8")
    outcome = classify(200, leaked_body, {"x-litellm-response-cost": "0.0001"})
    client = FakeLlmClient([outcome])
    deps = GateDeps(
        prompt_source=FakePromptSource({prompt.id: prompt}, {"main": {prompt.id: prompt}}),
        baseline_store=FakeBaselineStore(None),
        pii_evaluator=FakePiiEvaluator(),
        llm_client=client,
        scanner=FakePiiScanner(),
        validate_schema=lambda inst, schema: [],
        policy=_policy(),
        suite=suite,
    )

    report = run_gate(deps, "main")

    assert report.canary is not None
    assert report.canary.results[0].status == "content_filtered"
    rendered = (report.model_dump_json(), render_markdown(report), render_html(report))
    for text in rendered:
        assert "48213976L" not in text
        assert "sk-secret123" not in text
    assert "content_filter" in rendered[1]
    assert "content_filter" in rendered[2]


def test_marker_literal_is_fixed() -> None:
    """Revisión: el workflow de CI busca este literal para actualizar el comentario
    único del PR; si cambia (o queda vacío), se duplicarían comentarios."""
    from llmgate.gate.adapters.render import MARKER

    assert MARKER == "<!-- llmgate-eval-gate -->"


# --- Fallos críticos (ADR-006) ---------------------------------------------------------


@pytest.mark.parametrize("render", [render_markdown, render_html])
def test_critical_failures_have_their_own_paragraph(render: Any) -> None:
    leak = CaseResult(
        case_id="caso-03",
        status="scored",
        passed=False,
        failed_assertions=["max_chars:body", "no_pii:*"],
        critical_failures=["no_pii:*"],
    )
    canary = CanarySummary(results=[leak], charged_usd=0.0, aborted_reason=None)
    out = render(_report(canary=canary))
    expected = "Fallos críticos, suspenden el gate por sí solos: caso-03 (no_pii:*)."
    assert expected in out
    assert "Fallos críticos" not in render(_report())
