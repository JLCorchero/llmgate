"""Contratos de petición/respuesta del LLM y clasificación pura de `LlmOutcome` (ADR-003)."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

_JSON_ADAPTER: TypeAdapter[object] = TypeAdapter(object)
_GUARDRAIL_CODES: tuple[Literal["pii_blocked", "pii_unsupported_call_type"], ...] = (
    "pii_blocked",
    "pii_unsupported_call_type",
)
_GUARDRAIL_MESSAGE_RE = re.compile(r"^\('(pii_blocked|pii_unsupported_call_type)', \(.*\)\)$")
_VALID_FINISH_REASONS = frozenset({"stop", "tool_calls", "length"})
_COST_HEADER = "x-litellm-response-cost"
_DETAIL_RE = re.compile(r"[a-z0-9_]{1,40}")


class LlmRequest(BaseModel):
    """Petición normalizada al puerto `LlmClient`."""

    model_config = ConfigDict(extra="forbid")

    model: str
    messages: list[dict[str, str]]
    max_tokens: int = Field(gt=0)
    temperature: float = 0.0
    output_schema: dict[str, Any] | None = None
    schema_name: str = "response"

    @field_validator("messages")
    @classmethod
    def _validate_messages(cls, value: list[dict[str, str]]) -> list[dict[str, str]]:
        if not value:
            raise ValueError("messages no puede estar vacío")
        for msg in value:
            if "role" not in msg or "content" not in msg:
                raise ValueError("cada mensaje debe incluir role y content")
        return value


@dataclass(frozen=True)
class Response:
    """Respuesta válida del modelo (200 con `finish_reason` esperado)."""

    content: str
    finish_reason: Literal["stop", "tool_calls", "length"]
    usage: dict[str, Any] | None = None
    reported_cost_usd: float | None = None


@dataclass(frozen=True)
class GuardrailRejection:
    """Rechazo explícito del guardrail PII del proxy."""

    code: Literal["pii_blocked", "pii_unsupported_call_type"]

    def __post_init__(self) -> None:
        if self.code not in _GUARDRAIL_CODES:
            raise ValueError(f"código de guardrail desconocido: {self.code}")


@dataclass(frozen=True)
class ContentFiltered:
    """Resultado propio de `finish_reason == "content_filter"` (enmienda 2026-12-18 de ADR-003).

    No transporta contenido: el caso se marca como fallido sin puntuar la salida parcial.
    `reported_cost_usd` permite liquidar el coste real en `CostBreaker`.
    """

    usage: dict[str, Any] | None = None
    reported_cost_usd: float | None = None


@dataclass(frozen=True)
class PromptContractError:
    """Error atribuible al contrato del prompt del PR (`400`/`404` sin código del guardrail)."""

    status: int


@dataclass(frozen=True)
class InfraError:
    """Error de infraestructura o transporte (no atribuible al prompt)."""

    kind: Literal["auth", "budget", "provider", "upstream", "network"]
    # Solo diagnóstico: código normalizado propio, nunca texto del proveedor. No altera la
    # clasificación (ADR-003) ni la igualdad.
    detail: str | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if self.detail is not None and not _DETAIL_RE.fullmatch(self.detail):
            raise ValueError("detalle de InfraError no normalizado")
        if self.kind not in {"auth", "budget", "provider", "upstream", "network"}:
            raise ValueError(f"tipo de InfraError desconocido: {self.kind}")


LlmOutcome = Response | ContentFiltered | GuardrailRejection | PromptContractError | InfraError


def _parse_json_dict(body: bytes) -> dict[str, Any] | None:
    if not body:
        return None
    try:
        parsed = _JSON_ADAPTER.validate_json(body)
    except ValidationError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _match_guardrail_text(
    text: object,
) -> Literal["pii_blocked", "pii_unsupported_call_type"] | None:
    if not isinstance(text, str):
        return None
    match = _GUARDRAIL_MESSAGE_RE.fullmatch(text)
    if match is None:
        return None
    return match.group(1)  # type: ignore[return-value]


def _extract_guardrail_code(
    payload: dict[str, Any],
) -> Literal["pii_blocked", "pii_unsupported_call_type"] | None:
    candidates: list[dict[str, Any]] = []
    for key in ("error", "detail"):
        nested = payload.get(key)
        if isinstance(nested, dict):
            candidates.append(nested)
            if key == "detail" and isinstance(nested.get("error"), dict):
                candidates.append(nested["error"])
        elif key == "detail":
            matched = _match_guardrail_text(nested)
            if matched is not None:
                return matched
    candidates.append(payload)

    for obj in candidates:
        raw_code = obj.get("code")
        if raw_code in _GUARDRAIL_CODES:
            return raw_code  # type: ignore[return-value]
        matched = _match_guardrail_text(obj.get("message"))
        if matched is not None:
            return matched
    return None


def _parse_cost_header(headers: Mapping[str, str]) -> float | None:
    raw_value: str | None = None
    for key, value in headers.items():
        if key.lower() == _COST_HEADER:
            raw_value = value
            break
    if raw_value is None:
        return None
    try:
        cost = float(raw_value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(cost) or cost < 0:
        return None
    return cost


def _classify_200(body: bytes, headers: Mapping[str, str]) -> LlmOutcome:
    payload = _parse_json_dict(body)
    if payload is None:
        return InfraError("upstream", "invalid_body")
    if payload.get("error") is not None:
        return InfraError("upstream", "error_body")

    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return InfraError("upstream", "no_choices")
    first = choices[0]
    if not isinstance(first, dict):
        return InfraError("upstream", "invalid_message")

    finish_reason = first.get("finish_reason")
    raw_usage = payload.get("usage")
    usage = raw_usage if isinstance(raw_usage, dict) else None
    if finish_reason == "content_filter":
        # Antes de exigir `message`: el filtro del proveedor puede no devolver contenido.
        return ContentFiltered(usage=usage, reported_cost_usd=_parse_cost_header(headers))
    if finish_reason not in _VALID_FINISH_REASONS:
        known = finish_reason == "error"
        return InfraError("upstream", f"finish_{finish_reason}" if known else "finish_other")

    message = first.get("message")
    if not isinstance(message, dict):
        return InfraError("upstream", "invalid_message")

    raw_content = message.get("content")
    if raw_content is None:
        content = ""
    elif isinstance(raw_content, str):
        content = raw_content
    else:
        return InfraError("upstream", "invalid_message")

    return Response(
        content=content,
        finish_reason=finish_reason,  # type: ignore[arg-type]
        usage=usage,
        reported_cost_usd=_parse_cost_header(headers),
    )


def classify(
    status: int | None,
    body: bytes,
    headers: Mapping[str, str],
    *,
    timed_out: bool = False,
) -> LlmOutcome:
    """Clasifica una respuesta HTTP (o fallo de red) según la tabla cerrada de ADR-003."""
    if status is None or timed_out:
        return InfraError("network")
    if status in {401, 403}:
        return InfraError("auth", f"http_{status}")
    if status == 422:
        return InfraError("budget")
    if status == 429 or 500 <= status <= 599:
        return InfraError("provider", f"http_{status}")
    if status == 400:
        payload = _parse_json_dict(body)
        if payload is not None:
            code = _extract_guardrail_code(payload)
            if code is not None:
                return GuardrailRejection(code)
        return PromptContractError(400)
    if status == 404:
        return PromptContractError(404)
    if status == 200:
        return _classify_200(body, headers)
    return InfraError("upstream", f"http_{status}")
