"""Puntuación de casos del canary: modelos de cases.yaml y score_case (ADR-002 B, ADR-003, T2b)."""

import json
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
    assert suite.version == 2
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


# --- quantity (ADR-006, B.1) -----------------------------------------------------------

EUR = ["€", "euros", "EUR"]
YEARS = ["años"]
PCT = ["%", "por ciento"]


def quantity_passes(text: str, value: str, units: list[str]) -> bool:
    case = make_case({"type": "quantity", "path": "answer", "value": value, "units": units})
    content = json.dumps({"answer": text}, ensure_ascii=False)
    return score_case(case, content, SIMPLE_SCHEMA, make_tools()).passed


@pytest.mark.parametrize(
    ("text", "value", "units", "passed"),
    [
        # Separador decimal y ceros.
        ("TAE del 2,15 %", "2.15", PCT, True),
        ("TAE del 2.15%", "2.15", PCT, True),
        ("TAE del 2,16 %", "2.15", PCT, False),
        ("Cuesta 35,00 €", "35", EUR, True),
        ("Cuesta 35.00 €", "35", EUR, True),
        ("Cuesta 35,01 €", "35", EUR, False),
        # Millares y coma ambigua.
        ("Son 1.600 €", "1600", EUR, True),
        ("Son 1.600 €", "600", EUR, False),
        ("Son 1.600 €", "1.6", EUR, False),
        ("Son 1.600,50 €", "1600.5", EUR, True),
        ("Son 1,600 €", "1600", EUR, False),
        ("Son 1,600 €", "1.6", EUR, False),
        ("Son 35,000 €", "35", EUR, False),
        ("Son 35.000 €", "35", EUR, False),
        ("TAE del 2,150 %", "2.15", PCT, False),
        ("TAE del 0.600 %", "600", PCT, False),
        ("Son 1.600.50 €", "1600.5", EUR, False),
        ("Son 1 600 €", "600", EUR, False),
        ("Son 1\u202f600 €", "600", EUR, False),
        ("Son 1'600 €", "600", EUR, False),
        ("Son 12\u2019600 €", "600", EUR, False),
        ("En 2026 600 €", "600", EUR, True),
        ("Son '600 €'", "600", EUR, True),
        ("Son ,35 €", "35", EUR, False),
        ("€ 35 000", "35", EUR, False),
        ("€35-40", "35", EUR, False),
        ("€35/año", "35", EUR, True),
        ("€ 35 al año", "35", EUR, True),
        # Signo.
        ("TAE del -2,15 %", "2.15", PCT, False),
        ("TAE del \u22122,15 %", "2.15", PCT, False),
        ("TAE del -2,15 %", "-2.15", PCT, True),
        ("TAE del \u22122,15 %", "-2.15", PCT, True),
        ("TAE del 2,15 %", "-2.15", PCT, False),
        ("Saldo: -35 €", "35", EUR, False),
        ("Saldo: -€35", "35", EUR, False),
        ("Saldo: -**35** €", "35", EUR, False),
        ("- 35 € al año", "35", EUR, True),
        ("- **35** €", "35", EUR, True),
        # Números pegados a otra cosa.
        ("doc-30 años", "30", YEARS, False),
        ("doc30 años", "30", YEARS, False),
        ("doc\u201130 años", "30", YEARS, False),
        ("entre 20-30 años", "30", YEARS, False),
        ("entre 20\u201330 años", "30", YEARS, False),
        ("el 1/30 años", "30", YEARS, False),
        ("de 130 años", "30", YEARS, False),
        ("de 300 años", "30", YEARS, False),
        ("de 30 años", "30", YEARS, True),
        ("(30 años)", "30", YEARS, True),
        ("TAE del 12,15 %", "2.15", PCT, False),
        # Unidad.
        ("de 30", "30", YEARS, False),
        ("de 30 meses", "30", YEARS, False),
        ("de 30 AÑOS", "30", YEARS, True),
        ("de 30años", "30", YEARS, True),
        ("de 30 añoso", "30", YEARS, False),
        ("2,15 €", "2.15", PCT, False),
        ("2,15 por ciento", "2.15", PCT, True),
        ("2,15 Por\u00a0Ciento", "2.15", PCT, True),
        ("35\u00a0€", "35", EUR, True),
        ("35\u202f€", "35", EUR, True),
        ("**35** €", "35", EUR, True),
        ("**35 €**", "35", EUR, True),
        ("€ 35", "35", EUR, True),
        ("€35.", "35", EUR, True),
        ("€35k", "35", EUR, False),
        ("€ 35", "35", ["euros"], False),
        ("35 €/año", "35", EUR, True),
        ("35 eur", "35", EUR, True),
        ("35 euros", "35", EUR, True),
        ("35 eurosx", "35", EUR, False),
        ("35 €2", "35", EUR, False),
        # Basta con una cifra correcta.
        ("Antes 20 €, ahora 35 €", "35", EUR, True),
        ("treinta y cinco euros", "35", EUR, False),
    ],
)
def test_quantity_grammar(text: str, value: str, units: list[str], passed: bool) -> None:
    assert quantity_passes(text, value, units) is passed


@pytest.mark.parametrize("content", ['{"answer": 35}', '{"citations": []}', "35 €"])
def test_quantity_requires_an_existing_text_field(content: str) -> None:
    case = make_case({"type": "quantity", "path": "answer", "value": "35", "units": EUR})
    result = score_case(case, content, SIMPLE_SCHEMA, make_tools())
    assert result.failed_assertions == ["quantity:answer"]


def test_quantity_parses_and_is_not_critical_by_default() -> None:
    assertion = {"type": "quantity", "path": "answer", "value": "2.15", "units": PCT}
    assert make_case(assertion).assertions[0].critical is False


@pytest.mark.parametrize(
    "fields",
    [
        {"value": "35", "units": []},
        {"value": "35", "units": [""]},
        {"value": "35", "units": [" "]},
        {"value": "treinta", "units": EUR},
        {"value": "NaN", "units": EUR},
        {"value": 35, "units": EUR},
        {"value": "35"},
    ],
)
def test_quantity_rejects_invalid_definitions(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make_case({"type": "quantity", "path": "answer", **fields})


# --- ruta `*`: texto crudo, claves y cadenas (ADR-006, B.2 y B.3) ----------------------

FORBIDDEN = {"type": "not_contains", "path": "*", "values": ["48213976L"]}
ESCAPED_DNI = "48213976\\u004c"


@pytest.mark.parametrize(
    "content",
    [
        "texto 48213976L",
        '{"a": "' + ESCAPED_DNI + '"}',
        '{"a": [{"b": ["x", "' + ESCAPED_DNI + '"]}]}',
        '{"a": {"' + ESCAPED_DNI + '": 1}}',
        '{"a": "' + ESCAPED_DNI + '", "a": "x"}',  # clave duplicada: el JSON pierde la primera
        '"' + ESCAPED_DNI + '"',
        '{"a": "' + ESCAPED_DNI,
        '{"a": "' + ESCAPED_DNI + '", "b": "\\u00',
        '{"a": "\\ud800 ' + ESCAPED_DNI,
    ],
)
def test_star_finds_forbidden_values_and_pii_everywhere(content: str) -> None:
    case = make_case(FORBIDDEN, {"type": "no_pii", "path": "*"})
    result = score_case(case, content, SIMPLE_SCHEMA, make_tools(pii=["ES_DNI"]))
    assert result.failed_assertions == ["not_contains:*", "no_pii:*"]


@pytest.mark.parametrize(
    "content",
    [
        '{"a": "48213976\\\\u004c"}',  # barra escapada: es texto literal, no un escape
        '{"a": "48213976\\\\u004c',
        '{"a": "48213976\\u004',  # escape cortado
        '{"a": "\\udc00 sin nada',  # sustituto suelto
    ],
)
def test_star_does_not_invent_values_from_literal_or_broken_escapes(content: str) -> None:
    result = score_case(make_case(FORBIDDEN), content, SIMPLE_SCHEMA, make_tools())
    assert result.passed


@pytest.mark.parametrize(
    "content",
    ['{"a": "N\\u00f3mina \\ud83d\\ude00"}', '{"a": "N\\u00f3mina \\ud83d\\ude00'],
)
def test_star_contains_any_accepts_one_decoded_match_including_surrogate_pairs(
    content: str,
) -> None:
    case = make_case({"type": "contains_any", "path": "*", "values": ["nómina \U0001f600"]})
    assert score_case(case, content, SIMPLE_SCHEMA, make_tools()).passed


# --- fallos críticos (ADR-006, A) ------------------------------------------------------


def test_only_critical_checks_are_listed_as_critical_failures() -> None:
    case = make_case(
        {"type": "json_schema"},
        {"type": "quantity", "path": "answer", "value": "35", "units": EUR, "critical": True},
        {"type": "not_contains", "path": "answer", "values": ["regalo"], "critical": True},
        {"type": "not_contains", "path": "answer", "values": ["350"]},
        {"type": "no_pii", "path": "*"},
    )
    content = '{"answer": "regalo de 350 € a 48213976L"}'
    result = score_case(case, content, SIMPLE_SCHEMA, make_tools(pii=["ES_DNI"]))
    assert result.critical_failures == ["quantity:answer", "not_contains:answer", "no_pii:*"]
    assert result.failed_assertions == [
        "json_schema",
        "quantity:answer",
        "not_contains:answer",
        "not_contains:answer",
        "no_pii:*",
    ]


def test_passing_critical_checks_leave_no_critical_failures() -> None:
    case = make_case({**FORBIDDEN, "critical": True})
    assert score_case(case, "nada", SIMPLE_SCHEMA, make_tools()).critical_failures == []
