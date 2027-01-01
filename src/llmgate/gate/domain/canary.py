"""Canary del Eval Gate: modelos de cases.yaml y puntuación de casos (dominio puro, ADR-002 B, T2b).

Sin E/S: el YAML lo carga la capa de aplicación; la validación de JSON Schema y la detección
de PII se inyectan como funciones en `ScoringTools`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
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
    critical: bool = False


class QuantityAssertion(_Strict):
    """El campo es texto y contiene la cifra completa, con su signo y una de sus unidades."""

    type: Literal["quantity"]
    path: str
    value: str
    units: list[Annotated[str, Field(pattern=r"\S")]] = Field(min_length=1)
    critical: bool = False

    @field_validator("value")
    @classmethod
    def _decimal(cls, value: str) -> str:
        try:
            finite = Decimal(value).is_finite()
        except InvalidOperation:
            finite = False
        if not finite:
            raise ValueError("el valor de quantity debe ser un decimal finito")
        return value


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
    | NoPiiAssertion
    | QuantityAssertion,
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
    # Etiquetas que vetan el gate (ADR-006, A). Los informes guardados no traen el campo.
    critical_failures: list[str] = Field(default_factory=list)


def score_case(
    case: CanaryCase, content: str, schema: dict[str, Any], tools: ScoringTools
) -> CaseResult:
    """Puntúa la salida de un caso frente a sus aserciones. Pasa solo si pasan todas."""
    parsed_ok, parsed = _parse(content)
    failed: list[str] = []
    critical: list[str] = []
    for assertion in case.assertions:
        if isinstance(assertion, JsonSchemaAssertion):
            ok = parsed_ok and not tools.validate_schema(parsed, schema)
            label = "json_schema"
        else:
            present, value = _resolve(assertion.path, content, parsed_ok, parsed)
            texts = _targets(assertion.path, value, parsed_ok, parsed) if present else []
            ok = _passes(assertion, present, value, texts, tools)
            label = f"{assertion.type}:{assertion.path}"
        if not ok:
            failed.append(label)
            if isinstance(assertion, NoPiiAssertion) or getattr(assertion, "critical", False):
                critical.append(label)
    return CaseResult(
        case_id=case.id,
        status="scored",
        passed=not failed,
        failed_assertions=failed,
        critical_failures=critical,
    )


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


# Un par sustituto, un escape \uXXXX o cualquier otra barra (así `\\\\u0041` sigue siendo literal).
_ESCAPE_RE = re.compile(
    r"\\(?:u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|(.))"
)
# Los de separación importan: sin resolverlos, `\\n48213976L` deja la `n` pegada al DNI.
_SIMPLE_ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "b": "\b",
    "f": "\f",
    '"': '"',
    "/": "/",
    "\\": "\\",
}


def _unescape(match: re.Match[str]) -> str:
    high, low, single, simple = match.groups()
    if simple:
        return _SIMPLE_ESCAPES.get(simple, match.group(0))
    if high:
        return chr(0x10000 + ((int(high, 16) - 0xD800) << 10) + int(low, 16) - 0xDC00)
    if single and not 0xD800 <= int(single, 16) <= 0xDFFF:
        return chr(int(single, 16))
    return match.group(0)


def _strings(value: Any) -> Iterator[str]:
    """Todas las claves y cadenas de un JSON interpretado, a cualquier profundidad."""
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, dict):
            yield from item
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def _targets(path: str, value: Any, parsed_ok: bool, parsed: Any) -> list[str]:
    """Textos en los que se busca. Con `*`: crudo, sin escapes e interpretado (ADR-006, B.2-B.3).

    El crudo sin escapes cubre lo que el JSON interpretado pierde: claves duplicadas y cortes.
    """
    if path != "*":
        return [_text(value)]
    texts = [value, _ESCAPE_RE.sub(_unescape, value)]
    return [*texts, *_strings(parsed)] if parsed_ok else texts


# Cifra completa: dígitos con puntos o comas intermedios.
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
# Punto de millares con coma decimal opcional, o entero con decimal opcional.
_AMOUNT_RE = re.compile(r"([1-9]\d{0,2}(?:\.\d{3})+|\d+(?=,|$))(?:,(\d+))?|(\d+)\.(\d+)")
_SPACES = " \t\u00a0\u2000-\u200a\u202f\u205f\u3000"
_SPACE_RE = re.compile(f"[{_SPACES}]")
_MINUS = "-\u2212\u2011"
_GLUE = _MINUS + "/\u2013.,"
# Millares separados con espacio o apóstrofo: el `600` de `1 600` o de `1'600` no es la cifra.
_THOUSANDS = f"(?:[{_SPACES}]+|['\u2019])"
_GROUP_BEFORE_RE = re.compile(r"(?<!\d)\d{1,3}$")
# Tras `€ 35` no puede seguir otra palabra, un rango ni un grupo de millares.
_AFTER_EURO_RE = re.compile(rf"(?![^\W_]|[{_MINUS}\u2013/]\d|{_THOUSANDS}\d{{3}}(?!\d))")


def _amount(token: str) -> str | None:
    """Cifra en notación decimal, o None si está mal formada o es ambigua (`35,000`)."""
    match = _AMOUNT_RE.fullmatch(token)
    if match is None:
        return None
    grouped, comma_decimals, whole, point_decimals = match.groups()
    if grouped is None:
        return f"{whole}.{point_decimals}"
    if comma_decimals is None:
        return grouped.replace(".", "")
    if len(comma_decimals) == 3:
        return None
    return f"{grouped.replace('.', '')}.{comma_decimals}"


def _glued(text: str, index: int) -> bool:
    """El carácter en `index` une lo que le sigue a una palabra, un número o un rango."""
    return index >= 0 and (text[index].isalnum() or text[index] in _GLUE)


def _skip_spaces_back(text: str, end: int) -> int:
    """Posición tras retroceder los espacios que hay justo antes de `end`."""
    while end and _SPACE_RE.match(text[end - 1]):
        end -= 1
    return end


def _continues_thousands(text: str, start: int) -> bool:
    """Las tres cifras en `start` siguen a otro grupo de millares: `1 600` o `1'600`."""
    end = _skip_spaces_back(text, start)
    if end == start and start and text[start - 1] in "'\u2019":
        end = start - 1
    return end < start and _GROUP_BEFORE_RE.search(text[max(0, end - 4) : end]) is not None


def _has_quantity(text: str, expected: Decimal, units: list[str]) -> bool:
    """Gramática de ADR-006, B.1. Lineal: cada recorrido se limita a lo que rodea a una cifra."""
    alternatives = "|".join(
        f"[{_SPACES}]+".join(re.escape(word) for word in unit.split()) for unit in units
    )
    after = re.compile(rf"[{_SPACES}*]*(?:{alternatives})(?![^\W_])", re.IGNORECASE)
    for match in _NUMBER_RE.finditer(text):
        amount = _amount(match.group())
        if amount is None:
            continue
        first = match.start()
        if re.match(r"\d{3}(?!\d)", match.group()) and _continues_thousands(text, first):
            continue
        # Hacia atrás: se saltan la negrita y el `€` antepuesto, y después se mira el signo.
        start = match.start()
        euro = False
        while start:
            index = _skip_spaces_back(text, start) - 1
            if index >= 0 and text[index] == "€":
                euro, start = True, index
            elif text[start - 1] == "*":
                start -= 1
            else:
                break
        sign = ""
        if start and text[start - 1] in _MINUS:
            sign, start = "-", start - 1
        elif (before := _skip_spaces_back(text, start)) and text[before - 1] == "\u2212":
            # El menos matemático es signo aunque lleve espacio; el guion normal sería una viñeta.
            sign, start = "-", before - 1
        if _glued(text, start - 1) or Decimal(sign + amount) != expected:
            continue
        end = match.end()
        if after.match(text, end):
            return True
        if euro and "€" in units and _AFTER_EURO_RE.match(text, end):
            return True
    return False


def _same(actual: Any, expected: Any) -> bool:
    """Igualdad exacta que no confunde `bool` con `int` (False no es 0)."""
    if isinstance(actual, bool) or isinstance(expected, bool):
        return isinstance(actual, bool) and isinstance(expected, bool) and actual == expected
    return bool(actual == expected)


def _passes(
    assertion: Any, present: bool, value: Any, texts: list[str], tools: ScoringTools
) -> bool:
    """Evalúa una aserción que no es `json_schema`. Un campo ausente siempre falla."""
    if not present:
        return False
    if isinstance(assertion, EqualsAssertion):
        return _same(value, assertion.value)
    if isinstance(assertion, ContainsAnyAssertion):
        folded = [text.casefold() for text in texts]
        return any(item.casefold() in text for item in assertion.values for text in folded)
    if isinstance(assertion, NotContainsAssertion):
        folded = [text.casefold() for text in texts]
        return not any(item.casefold() in text for item in assertion.values for text in folded)
    if isinstance(assertion, QuantityAssertion):
        expected = Decimal(assertion.value)
        return isinstance(value, str) and any(
            _has_quantity(text, expected, assertion.units) for text in texts
        )
    if isinstance(assertion, MaxCharsAssertion):
        return isinstance(value, str) and len(value) <= assertion.value
    if isinstance(assertion, ArrayIncludesAssertion):
        return isinstance(value, list) and any(_same(item, assertion.value) for item in value)
    if isinstance(assertion, MaxItemsAssertion):
        return isinstance(value, list) and len(value) <= assertion.value
    if isinstance(assertion, NoPiiAssertion):
        return not any(tools.find_pii(text) for text in texts)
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
