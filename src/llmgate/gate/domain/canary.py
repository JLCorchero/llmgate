"""Canary del Eval Gate: modelos de cases.yaml y puntuación de casos (dominio puro, ADR-002 B, T2b).

Sin E/S: el YAML lo carga la capa de aplicación; la validación de JSON Schema y la detección
de PII se inyectan como funciones en `ScoringTools`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class JsonSchemaAssertion(_Strict):
    """La salida valida el `output_schema` del prompt."""

    type: Literal["json_schema"]


class EqualsAssertion(_Strict):
    """El campo es igual al valor (bool no se confunde con int)."""

    type: Literal["equals"]
    path: str
    value: str | int | float | bool


class ContainsAnyAssertion(_Strict):
    """El campo contiene al menos uno de los valores (sin distinguir mayúsculas)."""

    type: Literal["contains_any"]
    path: str
    values: list[str]


class NotContainsAssertion(_Strict):
    """El campo no contiene ninguno de los valores (sin distinguir mayúsculas)."""

    type: Literal["not_contains"]
    path: str
    values: list[str]


class MaxCharsAssertion(_Strict):
    """El campo es texto de longitud máxima `value`."""

    type: Literal["max_chars"]
    path: str
    value: int


class ArrayIncludesAssertion(_Strict):
    """La lista del campo incluye el valor."""

    type: Literal["array_includes"]
    path: str
    value: str


class MaxItemsAssertion(_Strict):
    """La lista del campo tiene como mucho `value` elementos."""

    type: Literal["max_items"]
    path: str
    value: int


class NoPiiAssertion(_Strict):
    """El campo no contiene PII detectada por el motor."""

    type: Literal["no_pii"]
    path: str


Assertion = Annotated[
    JsonSchemaAssertion
    | EqualsAssertion
    | ContainsAnyAssertion
    | NotContainsAssertion
    | MaxCharsAssertion
    | ArrayIncludesAssertion
    | MaxItemsAssertion
    | NoPiiAssertion,
    Field(discriminator="type"),
]


class CanaryCase(_Strict):
    """Un caso del canary tal y como figura en `evals/canary/cases.yaml`."""

    id: str
    prompt_id: str
    max_tokens: int
    variables: dict[str, str]
    assertions: list[Assertion]


class CanarySuite(_Strict):
    """Conjunto completo del canary; los ids de caso son únicos."""

    version: int
    cases: list[CanaryCase]

    @field_validator("cases")
    @classmethod
    def _unique_ids(cls, cases: list[CanaryCase]) -> list[CanaryCase]:
        ids = [case.id for case in cases]
        if len(ids) != len(set(ids)):
            raise ValueError("ids de caso duplicados en el canary")
        return cases


@dataclass(frozen=True)
class ScoringTools:
    """Funciones inyectadas: validación de JSON Schema y detección de PII."""

    validate_schema: Callable[[Any, dict[str, Any]], list[str]]
    find_pii: Callable[[str], list[str]]


CaseStatus = Literal["scored", "guardrail_rejected", "content_filtered", "infra_error"]

# TypeAdapter en lugar de `json`: el dominio solo importa stdlib pura (test_architecture).
_ANY: TypeAdapter[Any] = TypeAdapter(Any)


class CaseResult(_Strict):
    """Resultado de un caso. Nunca contiene texto de la salida del modelo."""

    case_id: str
    status: CaseStatus
    passed: bool
    failed_assertions: list[str]


def score_case(
    case: CanaryCase, content: str, schema: dict[str, Any], tools: ScoringTools
) -> CaseResult:
    """Puntúa la salida de un caso frente a sus aserciones. Pasa solo si pasan todas."""
    parsed_ok, parsed = _parse(content)
    failed: list[str] = []
    for assertion in case.assertions:
        if isinstance(assertion, JsonSchemaAssertion):
            ok = parsed_ok and not tools.validate_schema(parsed, schema)
            label = "json_schema"
        else:
            present, value = _resolve(assertion.path, content, parsed_ok, parsed)
            ok = _passes(assertion, present, value, tools)
            label = f"{assertion.type}:{assertion.path}"
        if not ok:
            failed.append(label)
    return CaseResult(case_id=case.id, status="scored", passed=not failed, failed_assertions=failed)


def _parse(content: str) -> tuple[bool, Any]:
    """Devuelve (es JSON válido, valor). Un JSON inválido no lanza: se marca como no parseado."""
    try:
        return True, _ANY.validate_json(content)
    except ValidationError:
        return False, None


def _resolve(path: str, content: str, parsed_ok: bool, parsed: Any) -> tuple[bool, Any]:
    """Valor de un path: `*` es la salida completa cruda; un campo de primer nivel, si existe."""
    if path == "*":
        return True, content
    if not parsed_ok or not isinstance(parsed, dict) or path not in parsed:
        return False, None
    return True, parsed[path]


def _text(value: Any) -> str:
    """Texto de un valor para buscar: los `str` tal cual; el resto como JSON sin escapar."""
    if isinstance(value, str):
        return value
    return _ANY.dump_json(value).decode("utf-8")


def _same(actual: Any, expected: Any) -> bool:
    """Igualdad exacta que no confunde `bool` con `int` (False no es 0)."""
    if isinstance(actual, bool) or isinstance(expected, bool):
        return isinstance(actual, bool) and isinstance(expected, bool) and actual == expected
    return bool(actual == expected)


def _passes(assertion: Any, present: bool, value: Any, tools: ScoringTools) -> bool:
    """Evalúa una aserción que no es `json_schema`. Un campo ausente siempre falla."""
    if not present:
        return False
    if isinstance(assertion, EqualsAssertion):
        return _same(value, assertion.value)
    if isinstance(assertion, ContainsAnyAssertion):
        text = _text(value).casefold()
        return any(item.casefold() in text for item in assertion.values)
    if isinstance(assertion, NotContainsAssertion):
        text = _text(value).casefold()
        return not any(item.casefold() in text for item in assertion.values)
    if isinstance(assertion, MaxCharsAssertion):
        return isinstance(value, str) and len(value) <= assertion.value
    if isinstance(assertion, ArrayIncludesAssertion):
        return isinstance(value, list) and any(_same(item, assertion.value) for item in value)
    if isinstance(assertion, MaxItemsAssertion):
        return isinstance(value, list) and len(value) <= assertion.value
    if isinstance(assertion, NoPiiAssertion):
        return tools.find_pii(_text(value)) == []
    raise TypeError(f"aserción no soportada: {type(assertion).__name__}")


def rejected_case(case_id: str) -> CaseResult:
    """Caso rechazado por el guardrail: no pasa y no se puntúa."""
    return CaseResult(
        case_id=case_id, status="guardrail_rejected", passed=False, failed_assertions=[]
    )


def infra_error_case(case_id: str) -> CaseResult:
    """Caso con error de infraestructura: no pasa y no se puntúa."""
    return CaseResult(case_id=case_id, status="infra_error", passed=False, failed_assertions=[])


def content_filtered_case(case_id: str) -> CaseResult:
    """Caso bloqueado por el filtro de contenido del proveedor: fallido, sin puntuar la salida."""
    return CaseResult(
        case_id=case_id,
        status="content_filtered",
        passed=False,
        failed_assertions=["content_filter"],
    )
