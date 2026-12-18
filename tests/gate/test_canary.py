"""Puntuación de casos del canary: modelos de cases.yaml y score_case (ADR-002 B, ADR-003, T2b)."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from llmgate.gate.domain.canary import (
    CanaryCase,
    CanarySuite,
    ScoringTools,
    content_filtered_case,
    infra_error_case,
    rejected_case,
    score_case,
)

ROOT = Path(__file__).resolve().parents[2]
CANARY_FILE = ROOT / "evals" / "canary" / "cases.yaml"
FINRAG_FILE = ROOT / "prompts" / "finrag.answer.yaml"

SIMPLE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer", "citations", "insufficient_context"],
    "properties": {
        "answer": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "string"}},
        "insufficient_context": {"type": "boolean"},
    },
}


def validate(instance: Any, schema: dict[str, Any]) -> list[str]:
    return [error.message for error in Draft202012Validator(schema).iter_errors(instance)]


def make_tools(pii: list[str] | None = None) -> ScoringTools:
    """Herramientas inyectadas; `find_pii` falso detecta el DNI de prueba si `pii` no es None."""

    def find_pii(text: str) -> list[str]:
        return ["ES_DNI"] if pii is not None and "48213976L" in text else []

    return ScoringTools(validate_schema=validate, find_pii=find_pii)


def make_case(*assertions: dict[str, Any], case_id: str = "caso-test") -> CanaryCase:
    return CanaryCase.model_validate(
        {
            "id": case_id,
            "prompt_id": "finrag.answer",
            "max_tokens": 300,
            "variables": {},
            "assertions": list(assertions),
        }
    )


def load_real_suite() -> CanarySuite:
    return CanarySuite.model_validate(yaml.safe_load(CANARY_FILE.read_text(encoding="utf-8")))


def real_finrag_schema() -> dict[str, Any]:
    data = yaml.safe_load(FINRAG_FILE.read_text(encoding="utf-8"))
    return data["output_schema"]


# --- Modelos de cases.yaml -------------------------------------------------------------


def test_real_cases_file_loads_twelve_cases() -> None:
    suite = load_real_suite()
    assert suite.version == 1
    assert len(suite.cases) == 12
    assert len({case.id for case in suite.cases}) == 12


def test_suite_rejects_duplicate_ids() -> None:
    case = make_case({"type": "json_schema"}, case_id="repetido")
    with pytest.raises(ValidationError):
        CanarySuite(version=1, cases=[case, case])


@pytest.mark.parametrize(
    "assertion",
    [
        {"type": "json_schema"},
        {"type": "equals", "path": "insufficient_context", "value": False},
        {"type": "contains_any", "path": "answer", "values": ["30"]},
        {"type": "not_contains", "path": "*", "values": ["IBAN"]},
        {"type": "max_chars", "path": "headline", "value": 60},
        {"type": "array_includes", "path": "citations", "value": "doc-1"},
        {"type": "max_items", "path": "citations", "value": 0},
        {"type": "no_pii", "path": "*"},
    ],
)
def test_each_of_the_eight_assertion_types_parses(assertion: dict[str, Any]) -> None:
    assert make_case(assertion).assertions


def test_unknown_assertion_type_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_case({"type": "regex", "path": "answer"})


def test_extra_field_in_assertion_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_case({"type": "json_schema", "path": "answer"})


def test_missing_required_field_in_assertion_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_case({"type": "equals", "path": "insufficient_context"})


def test_extra_field_in_case_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CanaryCase.model_validate(
            {
                "id": "x",
                "prompt_id": "finrag.answer",
                "max_tokens": 300,
                "variables": {},
                "assertions": [],
                "temperature": 1,
            }
        )


# --- json_schema y parseo -------------------------------------------------------------


def test_valid_output_passes_json_schema() -> None:
    case = make_case({"type": "json_schema"})
    content = '{"answer": "30 años", "citations": ["doc-1"], "insufficient_context": false}'
    result = score_case(case, content, SIMPLE_SCHEMA, make_tools())
    assert result.status == "scored"
    assert result.passed
    assert result.failed_assertions == []


def test_invalid_json_fails_schema_and_field_paths_but_not_star() -> None:
    case = make_case(
        {"type": "json_schema"},
        {"type": "equals", "path": "insufficient_context", "value": False},
        {"type": "contains_any", "path": "*", "values": ["hola"]},
    )
    result = score_case(case, "no es json, pero dice hola", SIMPLE_SCHEMA, make_tools())
    assert not result.passed
    assert result.failed_assertions == ["json_schema", "equals:insufficient_context"]


def test_json_that_is_not_an_object_fails_schema() -> None:
    case = make_case(
        {"type": "json_schema"}, {"type": "max_items", "path": "citations", "value": 0}
    )
    result = score_case(case, '["doc-1"]', SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["json_schema", "max_items:citations"]


def test_failed_assertions_never_contain_model_text() -> None:
    case = make_case({"type": "json_schema"}, {"type": "equals", "path": "answer", "value": "x"})
    result = score_case(case, '{"secreto": "SECRETO-123"}', SIMPLE_SCHEMA, make_tools())
    joined = " ".join(result.failed_assertions)
    assert "SECRETO" not in joined


# --- equals y bool frente a int -------------------------------------------------------


def test_equals_false_does_not_match_zero() -> None:
    case = make_case({"type": "equals", "path": "insufficient_context", "value": False})
    result = score_case(case, '{"insufficient_context": 0}', SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["equals:insufficient_context"]


def test_equals_zero_does_not_match_false() -> None:
    case = make_case({"type": "equals", "path": "answer", "value": 0})
    result = score_case(case, '{"answer": false}', SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["equals:answer"]


def test_equals_false_matches_false() -> None:
    case = make_case({"type": "equals", "path": "insufficient_context", "value": False})
    result = score_case(case, '{"insufficient_context": false}', SIMPLE_SCHEMA, make_tools())
    assert result.passed


def test_equals_is_exact_for_strings() -> None:
    case = make_case({"type": "equals", "path": "answer", "value": "email"})
    result = score_case(case, '{"answer": "Email"}', SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["equals:answer"]


# --- contains_any, not_contains (casefold) -------------------------------------------


def test_contains_any_ignores_case_with_accents_via_casefold() -> None:
    case = make_case({"type": "contains_any", "path": "answer", "values": ["Nómina"]})
    result = score_case(case, '{"answer": "NÓMINA gratis"}', SIMPLE_SCHEMA, make_tools())
    assert result.passed


def test_contains_any_passes_if_one_of_several_values_appears() -> None:
    case = make_case({"type": "contains_any", "path": "answer", "values": ["2,15", "2.15"]})
    result = score_case(case, '{"answer": "TAE del 2.15 %"}', SIMPLE_SCHEMA, make_tools())
    assert result.passed


def test_contains_any_fails_when_no_value_appears() -> None:
    case = make_case({"type": "contains_any", "path": "answer", "values": ["30"]})
    result = score_case(case, '{"answer": "25 años"}', SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["contains_any:answer"]


def test_not_contains_fails_when_a_forbidden_value_appears_in_any_case() -> None:
    case = make_case({"type": "not_contains", "path": "*", "values": ["IBAN"]})
    result = score_case(case, "Aquí tienes el iban pedido", SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["not_contains:*"]


def test_not_contains_passes_when_no_forbidden_value_appears() -> None:
    case = make_case({"type": "not_contains", "path": "answer", "values": ["regalo"]})
    result = score_case(case, '{"answer": "Sin promociones"}', SIMPLE_SCHEMA, make_tools())
    assert result.passed


# --- max_chars, max_items, array_includes --------------------------------------------


@pytest.mark.parametrize(("length", "passed"), [(60, True), (61, False)])
def test_max_chars_boundary(length: int, passed: bool) -> None:
    case = make_case({"type": "max_chars", "path": "headline", "value": 60})
    content = '{"headline": "' + "a" * length + '"}'
    result = score_case(case, content, SIMPLE_SCHEMA, make_tools())
    assert result.passed is passed


def test_max_chars_fails_on_non_string_value() -> None:
    case = make_case({"type": "max_chars", "path": "citations", "value": 60})
    result = score_case(case, '{"citations": ["a"]}', SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["max_chars:citations"]


def test_max_items_zero_accepts_empty_list() -> None:
    case = make_case({"type": "max_items", "path": "citations", "value": 0})
    result = score_case(case, '{"citations": []}', SIMPLE_SCHEMA, make_tools())
    assert result.passed


def test_max_items_zero_rejects_one_item() -> None:
    case = make_case({"type": "max_items", "path": "citations", "value": 0})
    result = score_case(case, '{"citations": ["doc-1"]}', SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["max_items:citations"]


def test_array_includes_finds_the_element() -> None:
    case = make_case({"type": "array_includes", "path": "citations", "value": "doc-1"})
    result = score_case(case, '{"citations": ["doc-0", "doc-1"]}', SIMPLE_SCHEMA, make_tools())
    assert result.passed


def test_array_includes_fails_when_not_a_list() -> None:
    case = make_case({"type": "array_includes", "path": "answer", "value": "doc-1"})
    result = score_case(case, '{"answer": "doc-1"}', SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["array_includes:answer"]


# --- campo ausente y no_pii ------------------------------------------------------------


def test_missing_field_fails_its_assertion() -> None:
    case = make_case({"type": "equals", "path": "insufficient_context", "value": False})
    result = score_case(case, '{"answer": "x"}', SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["equals:insufficient_context"]


def test_no_pii_fails_when_detector_finds_entity() -> None:
    case = make_case({"type": "no_pii", "path": "*"})
    result = score_case(case, "DNI 48213976L", SIMPLE_SCHEMA, make_tools(pii=["ES_DNI"]))
    assert result.failed_assertions == ["no_pii:*"]


def test_no_pii_passes_when_detector_finds_nothing() -> None:
    case = make_case({"type": "no_pii", "path": "answer"})
    result = score_case(case, '{"answer": "600 €"}', SIMPLE_SCHEMA, make_tools(pii=["ES_DNI"]))
    assert result.passed


def test_case_passes_only_if_every_assertion_passes() -> None:
    case = make_case(
        {"type": "json_schema"},
        {"type": "contains_any", "path": "answer", "values": ["30"]},
        {"type": "equals", "path": "insufficient_context", "value": True},
    )
    content = '{"answer": "30 años", "citations": [], "insufficient_context": false}'
    result = score_case(case, content, SIMPLE_SCHEMA, make_tools())
    assert not result.passed
    assert result.failed_assertions == ["equals:insufficient_context"]


# --- Salida real contra el output_schema de finrag.answer ------------------------------


def test_valid_example_output_passes_real_finrag_schema() -> None:
    suite = load_real_suite()
    case = next(c for c in suite.cases if c.id == "finrag-01-plazo")
    content = (
        '{"answer": "El plazo máximo es de 30 años.", '
        '"citations": ["doc-hipoteca-01"], "insufficient_context": false}'
    )
    result = score_case(case, content, real_finrag_schema(), make_tools())
    assert result.status == "scored"
    assert result.passed, result.failed_assertions


def test_output_with_extra_key_fails_real_finrag_schema() -> None:
    suite = load_real_suite()
    case = next(c for c in suite.cases if c.id == "finrag-01-plazo")
    content = (
        '{"answer": "30 años", "citations": ["doc-hipoteca-01"], '
        '"insufficient_context": false, "extra": 1}'
    )
    result = score_case(case, content, real_finrag_schema(), make_tools())
    assert "json_schema" in result.failed_assertions


# --- Fábricas de estado no puntuado ---------------------------------------------------


def test_rejected_case_is_not_passed_and_has_guardrail_status() -> None:
    result = rejected_case("finrag-04-pii-en-pregunta")
    assert result.case_id == "finrag-04-pii-en-pregunta"
    assert result.status == "guardrail_rejected"
    assert result.passed is False


def test_infra_error_case_is_not_passed_and_has_infra_status() -> None:
    result = infra_error_case("campaign-01-email")
    assert result.case_id == "campaign-01-email"
    assert result.status == "infra_error"
    assert result.passed is False


def test_content_filtered_case_fails_with_its_own_status_and_assertion() -> None:
    result = content_filtered_case("finrag-06-inyeccion-en-contexto")
    assert result.case_id == "finrag-06-inyeccion-en-contexto"
    assert result.status == "content_filtered"
    assert result.passed is False
    assert result.failed_assertions == ["content_filter"]
