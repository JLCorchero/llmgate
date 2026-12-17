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
ALLOWED_MESSAGE_KEYS = frozenset(
    {"role", "content", "name", "tool_calls", "tool_call_id", "function_call", "refusal"}
)
ALLOWED_ROLES = frozenset({"system", "developer", "user", "assistant", "tool", "function"})
ALLOWED_TEXT_PART_KEYS = frozenset({"type", "text", "cache_control"})
ALLOWED_IMAGE_PART_KEYS = frozenset({"type", "image_url"})
ALLOWED_IMAGE_URL_KEYS = frozenset({"url", "detail"})
ALLOWED_TOOL_CALL_KEYS = frozenset({"id", "type", "function"})
ALLOWED_FUNCTION_KEYS = frozenset({"name", "arguments"})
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
    """Enmascara recursivamente claves y valores cadena dentro de un JSON decodificado."""
    if isinstance(value, str):
        return scan_fn(value)
    if isinstance(value, list):
        return [_redact_json_value(item, scan_fn) for item in value]
    if isinstance(value, dict):
        return {scan_fn(k): _redact_json_value(v, scan_fn) for k, v in value.items()}
    return value


def _redact_arguments(raw_args: str, scan_fn: Callable[[str], str]) -> str:
    """Enmascara argumentos JSON manteniendo un JSON válido o texto enmascarado si falla."""
    try:
        parsed = json.loads(raw_args)
    except json.JSONDecodeError:
        return scan_fn(raw_args)
    return json.dumps(_redact_json_value(parsed, scan_fn), ensure_ascii=False)


def _redact_content(content: Any, scan_fn: Callable[[str], str]) -> Any:
    """Valida y enmascara `content` (`str`, lista de partes permitidas o `None`)."""
    if content is None:
        return None
    if isinstance(content, str):
        return scan_fn(content)
    if not isinstance(content, list):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    for part in content:
        if not isinstance(part, dict):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        part_type = part.get("type")
        if part_type == "text":
            if not set(part).issubset(ALLOWED_TEXT_PART_KEYS) or not isinstance(
                part.get("text"), str
            ):
                raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
            part["text"] = scan_fn(part["text"])
        elif part_type == "image_url":
            if not set(part).issubset(ALLOWED_IMAGE_PART_KEYS):
                raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
            _redact_image_url(part.get("image_url"), scan_fn)
        else:
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    return content


def _redact_image_url(image_url: Any, scan_fn: Callable[[str], str]) -> None:
    """Valida `image_url` y enmascara su URL salvo si es `data:` (contenido de imagen)."""
    if not isinstance(image_url, dict) or not set(image_url).issubset(ALLOWED_IMAGE_URL_KEYS):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    url = image_url.get("url")
    if not isinstance(url, str):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    # Un data URL es la imagen en base64: analizarlo daría falsos positivos y la rompería.
    if not url.startswith("data:"):
        image_url["url"] = scan_fn(url)


def _scan_optional_str(container: dict[str, Any], key: str, scan_fn: Callable[[str], str]) -> None:
    """Enmascara `container[key]` si es cadena; rechaza cualquier otro tipo que no sea None."""
    if container.get(key) is None:
        return
    if not isinstance(container[key], str):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    container[key] = scan_fn(container[key])


def _redact_function_object(fn: Any, scan_fn: Callable[[str], str]) -> None:
    """Valida por lista blanca un objeto `function` / `function_call` y enmascara `arguments`."""
    if not isinstance(fn, dict):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if not set(fn).issubset(ALLOWED_FUNCTION_KEYS):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if "name" in fn and fn["name"] is not None and not isinstance(fn["name"], str):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if "arguments" in fn and fn["arguments"] is not None:
        if not isinstance(fn["arguments"], str):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        fn["arguments"] = _redact_arguments(fn["arguments"], scan_fn)


def _redact_message(message: Any, scan_fn: Callable[[str], str]) -> None:
    """Valida por lista blanca y enmascara los campos textuales de un mensaje."""
    if not isinstance(message, dict):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if not set(message).issubset(ALLOWED_MESSAGE_KEYS):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if message.get("role") not in ALLOWED_ROLES:
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    if "content" in message:
        message["content"] = _redact_content(message["content"], scan_fn)

    for field in ("name", "refusal", "tool_call_id"):
        _scan_optional_str(message, field, scan_fn)

    if "tool_calls" in message and message["tool_calls"] is not None:
        tool_calls = message["tool_calls"]
        if not isinstance(tool_calls, list):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        for tool_call in tool_calls:
            if (
                not isinstance(tool_call, dict)
                or not set(tool_call).issubset(ALLOWED_TOOL_CALL_KEYS)
                or "function" not in tool_call
            ):
                raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
            _scan_optional_str(tool_call, "id", scan_fn)
            _redact_function_object(tool_call["function"], scan_fn)

    if "function_call" in message and message["function_call"] is not None:
        _redact_function_object(message["function_call"], scan_fn)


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
        if not isinstance(messages, list):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        for message in messages:
            _redact_message(message, _scan_text)

    if "user" in cloned and cloned["user"] is not None:
        if not isinstance(cloned["user"], str):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        cloned["user"] = _scan_text(cloned["user"])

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
