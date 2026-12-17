"""Guardrail de LiteLLM y núcleo puro de enmascaramiento de peticiones (ADR-002, Decisión A)."""

import copy
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from litellm.integrations.custom_guardrail import CustomGuardrail

from llmgate.pii.audit import (
    AuditEvent,
    AuditSink,
    MissingSaltError,
    hash_value,
    json_logger_sink,
    load_salt,
)
from llmgate.pii.engine import PiiEngine, load_policy

SUPPORTED_CALL_TYPES = frozenset({"completion", "acompletion", "embedding", "aembedding"})
BLOCK_ERROR_CODE = "pii_blocked"
UNSUPPORTED_ERROR_CODE = "pii_unsupported_call_type"
# Partes de `content` que se dejan pasar sin analizar porque no contienen texto.
ALLOWED_NON_TEXT_PARTS = frozenset({"image_url"})
POLICY_ENV_VAR = "LLMGATE_PII_POLICY"
DEFAULT_POLICY_PATH = Path(__file__).resolve().parents[3] / "policies" / "pii.yaml"


class PiiBlockedError(Exception):
    """Error de rechazo cuando la política PII bloquea la petición o el tipo no está soportado."""

    status_code: int = 400

    def __init__(
        self,
        code: str,
        entities: tuple[str, ...] = (),
        event: AuditEvent | None = None,
    ) -> None:
        self.code = code
        self.entities = entities
        self.event = event
        super().__init__(code, entities)


@dataclass(frozen=True)
class RedactionOutcome:
    """Resultado de procesar una petición: copia enmascarada y evento de auditoría opcional."""

    data: dict[str, Any]
    event: AuditEvent | None


def _redact_json_value(value: Any, scan_fn: Callable[[str], str]) -> Any:
    """Enmascara recursivamente cadenas dentro de una estructura JSON decodificada."""
    if isinstance(value, str):
        return scan_fn(value)
    if isinstance(value, list):
        return [_redact_json_value(item, scan_fn) for item in value]
    if isinstance(value, dict):
        return {k: _redact_json_value(v, scan_fn) for k, v in value.items()}
    return value


def _redact_arguments(raw_args: str, scan_fn: Callable[[str], str]) -> str:
    """Enmascara argumentos JSON manteniendo un JSON válido o texto enmascarado si falla."""
    try:
        parsed = json.loads(raw_args)
    except json.JSONDecodeError:
        return scan_fn(raw_args)
    return json.dumps(_redact_json_value(parsed, scan_fn), ensure_ascii=False)


def _redact_message(message: dict[str, Any], scan_fn: Callable[[str], str]) -> None:
    """Enmascara `content` (str o partes `text`) y `tool_calls[].function.arguments`."""
    content = message.get("content")
    if isinstance(content, str):
        message["content"] = scan_fn(content)
    elif isinstance(content, list):
        for part in content:
            # Fail-closed: lo que no es texto analizable ni imagen (file, input_audio,
            # tipos desconocidos) podría llevar PII que no sabemos inspeccionar.
            part_type = part.get("type") if isinstance(part, dict) else None
            if part_type == "text" and isinstance(part.get("text"), str):
                part["text"] = scan_fn(part["text"])
            elif part_type not in ALLOWED_NON_TEXT_PARTS:
                raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    tool_calls = message.get("tool_calls")
    if isinstance(tool_calls, list):
        for tool_call in tool_calls:
            if isinstance(tool_call, dict):
                fn = tool_call.get("function")
                if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                    fn["arguments"] = _redact_arguments(fn["arguments"], scan_fn)


def redact_request(
    data: dict[str, Any],
    call_type: str,
    engine: PiiEngine,
    salt: str,
) -> RedactionOutcome:
    """Enmascara PII en la petición o lanza PiiBlockedError según la política."""
    if call_type not in SUPPORTED_CALL_TYPES:
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    is_embedding = call_type in {"embedding", "aembedding"}
    if is_embedding and "input" in data and data["input"] is not None:
        raw_input = data["input"]
        valid_str_list = isinstance(raw_input, list) and all(
            isinstance(item, str) for item in raw_input
        )
        if not isinstance(raw_input, str) and not valid_str_list:
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    cloned = copy.deepcopy(data)
    counts: dict[str, int] = {}
    value_hashes: list[str] = []
    blocked_entities: set[str] = set()

    def _scan_text(text: str) -> str:
        spans = engine.analyze(text)
        if not spans:
            return text
        for span in spans:
            value_hashes.append(hash_value(text[span.start : span.end], salt))
            if engine.policy.entities[span.entity].action == "block":
                blocked_entities.add(span.entity)
        result = engine.apply_policy(text, spans)
        for entity, count in result.counts.items():
            counts[entity] = counts.get(entity, 0) + count
        return text if result.text is None else result.text

    if is_embedding:
        raw_input = cloned.get("input")
        if isinstance(raw_input, str):
            cloned["input"] = _scan_text(raw_input)
        elif isinstance(raw_input, list):
            cloned["input"] = [_scan_text(item) for item in raw_input]
    else:
        messages = cloned.get("messages")
        if isinstance(messages, list):
            for message in messages:
                if isinstance(message, dict):
                    _redact_message(message, _scan_text)

    if blocked_entities:
        event = AuditEvent(
            call_type=call_type,
            action="block",
            counts=counts,
            value_hashes=tuple(value_hashes),
        )
        raise PiiBlockedError(
            BLOCK_ERROR_CODE,
            tuple(sorted(blocked_entities)),
            event=event,
        )

    if not counts:
        return RedactionOutcome(data=cloned, event=None)

    event = AuditEvent(
        call_type=call_type,
        action="mask",
        counts=counts,
        value_hashes=tuple(value_hashes),
    )
    return RedactionOutcome(data=cloned, event=event)


class LLMGatePiiGuardrail(CustomGuardrail):
    """Adaptador fino de LiteLLM para aplicar el motor PII en `pre_call`."""

    def __init__(
        self,
        policy_path: str | Path | None = None,
        sink: AuditSink | None = None,
        salt: str | None = None,
        engine: PiiEngine | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("guardrail_name", "llmgate-pii")
        kwargs.setdefault("event_hook", "pre_call")
        kwargs.setdefault("default_on", True)
        super().__init__(**kwargs)
        if salt is None:
            self._salt = load_salt()
        elif not salt.strip():
            raise MissingSaltError("La sal de auditoría PII no puede estar vacía.")
        else:
            self._salt = salt
        resolved_policy_path = policy_path or os.environ.get(POLICY_ENV_VAR) or DEFAULT_POLICY_PATH
        self._engine = engine or PiiEngine(load_policy(resolved_policy_path))
        self._sink = sink or json_logger_sink()

    async def async_pre_call_hook(
        self,
        user_api_key_dict: Any,
        cache: Any,
        data: dict[str, Any],
        call_type: str,
    ) -> dict[str, Any]:
        """Hook previo a la llamada al proveedor: audita y enmascara o rechaza."""
        _ = (user_api_key_dict, cache)
        try:
            outcome = redact_request(data, call_type, self._engine, self._salt)
        except PiiBlockedError as exc:
            if exc.event is not None:
                self._sink(exc.event)
            raise
        if outcome.event is not None:
            self._sink(outcome.event)
        return outcome.data
