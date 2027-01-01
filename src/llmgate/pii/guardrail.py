"""Guardrail de LiteLLM y núcleo puro de enmascaramiento de peticiones (ADR-002, Decisión A)."""

import contextlib
import copy
import json
import os
import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import UUID

from litellm.integrations.custom_guardrail import CustomGuardrail
from litellm.types.litellm_params import (
    PROMPT_MANAGEMENT_APPLIED_FIELD,
    STREAM_USAGE_INJECTED_FIELD,
    STREAM_USAGE_STRIPPED_FIELD,
)

from llmgate.pii.audit import (
    AuditEvent,
    AuditSink,
    MissingSaltError,
    current_request_sink,
    hash_value,
    json_logger_sink,
    load_salt,
)
from llmgate.pii.engine import DetectedSpan, PiiEngine, add_if_free, load_policy

SUPPORTED_CALL_TYPES = frozenset({"completion", "acompletion", "embedding", "aembedding"})
EMBEDDING_CALL_TYPES = frozenset({"embedding", "aembedding"})
BLOCK_ERROR_CODE = "pii_blocked"
UNSUPPORTED_ERROR_CODE = "pii_unsupported_call_type"
ALLOWED_MESSAGE_KEYS = frozenset(
    {"role", "content", "name", "tool_calls", "tool_call_id", "function_call", "refusal"}
)
ALLOWED_ROLES = frozenset({"system", "developer", "user", "assistant", "tool", "function"})
ALLOWED_TEXT_PART_KEYS = frozenset({"type", "text", "cache_control"})
ALLOWED_CACHE_CONTROL_KEYS = frozenset({"type", "ttl"})
CACHE_CONTROL_TYPE = "ephemeral"
CACHE_CONTROL_TTLS = frozenset({"5m", "1h"})
ALLOWED_TOOL_CALL_KEYS = frozenset({"id", "type", "function"})
TOOL_CALL_TYPE = "function"
ALLOWED_FUNCTION_KEYS = frozenset({"name", "arguments"})
MAX_JSON_DEPTH = 32
# ADR-006, C.1: longitud máxima de un email; un dato válido no atraviesa un tramo interior mayor.
MAX_INTERIOR_LENGTH = 320
# ADR-006, C.1: sin este tope, el coste crece con el cubo del número de partes y bloquea el proxy.
MAX_JOINED_PARTS = 6
# Primero sin separador: un dato visto de las dos formas se registra con el valor sin espacio.
PART_SEPARATORS = ("", " ")
# Prefiltro léxico (contrato §1): exacto para las 6 entidades v1 (ADR-002).
MIN_SCANNABLE_LENGTH = 6
MIN_DIGITS_WITHOUT_AT = 7
POLICY_ENV_VAR = "LLMGATE_PII_POLICY"
DEFAULT_POLICY_PATH = Path(__file__).resolve().parents[3] / "policies" / "pii.yaml"

# Contrato §2.A · Claves internas del proxy: pasan intactas (sin escanear ni copiar).
PROXY_INTERNAL_TOP_LEVEL_KEYS = frozenset(
    {
        "proxy_server_request",
        "secret_fields",
        "litellm_logging_obj",
        "litellm_call_id",
        "litellm_trace_id",
        "litellm_session_id",
        "router_settings_override",
        "guardrail_to_apply",
        "litellm_disabled_callbacks",
        "allowed_model_region",
        "disable_fallbacks",
        "enable_prompt_caching",
        "client_side_timeout",
        "client_side_stream_ttft_timeout",
        "drop_params",
        "num_retries",
        "timeout",
        "stream_timeout",
        "request_timeout",
        "keepalive_seconds",
        "priority",
        "cache",
        # Claves _litellm_* y _router_* inyectadas por LiteLLM Proxy 1.114.0 (conjunto fijo).
        STREAM_USAGE_STRIPPED_FIELD,
        STREAM_USAGE_INJECTED_FIELD,
        PROMPT_MANAGEMENT_APPLIED_FIELD,
        "_litellm_client_requested_model",
        "_litellm_skip_openai_stream_done",
        "_litellm_raw_sse_stream",
        "_router_weights",
        "_pinned_deployment_id",
    }
)

# Contrato §2.A · Claves de nivel superior que siempre se rechazan (inyectan texto al proveedor
# o a `messages` después del hook de LiteLLM).
ALWAYS_REJECTED_TOP_LEVEL_KEYS = frozenset(
    {
        "litellm_system_prompt",
        "user_continue_message",
        "assistant_continue_message",
        "initial_prompt_value",
        "final_prompt_value",
        "bos_token",
        "eos_token",
        "roles",
        "prompt_variables",
        "custom_prompt_dict",
        "extra_body",
        "extra_headers",
        "extra_query",
        "headers",
        "organization",
        "litellm_metadata",
        "system",
        "prompt",
        "functions",
        "function_call",
        "prediction",
        "audio",
        "modalities",
        "web_search_options",
        "safety_identifier",
        "prompt_cache_key",
        "prompt_cache_retention",
        "tags",
    }
)

# Contrato §2.C y §2.D · Escalares sin texto libre: tipo estricto (`bool` no vale como número).
REASONING_EFFORTS = frozenset(
    {"none", "minimal", "low", "medium", "high", "xhigh", "max", "default"}
)
SERVICE_TIERS = frozenset({"auto", "default", "flex", "scale", "priority"})
VERBOSITIES = frozenset({"low", "medium", "high"})
ENCODING_FORMATS = frozenset({"float", "base64"})
ALLOWED_STREAM_OPTION_KEYS = frozenset({"include_usage"})
TOKEN_ID_PATTERN = re.compile(r"-?[0-9]+")

# Contrato §2.B · Claves de `metadata` que inyecta LiteLLM Proxy 1.114.0 (conjunto fijo).
PROXY_METADATA_KEYS = frozenset(
    {
        "headers",
        "endpoint",
        "requester_ip_address",
        "user_agent",
        "global_max_parallel_requests",
        "queue_time_seconds",
        "used_client_oauth_token",
        "llm_api_timing_windows",
        "guardrails",
        "applied_policies",
        "inherited_tags",
        "agent_id",
        "actor_agent_id",
        "target_agent_id",
        "billing_agent_id",
        "agent_execution_mode",
        "verified_human_user_id",
        "user_api_end_user_max_budget",
        # Claves `user_api_key_*` de `litellm_pre_call_utils.py` y `carried_budget_state.py`.
        "user_api_key",
        "user_api_key_hash",
        "user_api_key_alias",
        "user_api_key_spend",
        "user_api_key_max_budget",
        "user_api_key_budget_reset_at",
        "user_api_key_budget_reservation",
        "user_api_key_model_max_budget",
        "user_api_key_user_id",
        "user_api_key_user_email",
        "user_api_key_user_alias",
        "user_api_key_user_spend",
        "user_api_key_user_max_budget",
        "user_api_key_user_table_max_budget",
        "user_api_key_user_budget_reset_at",
        "user_api_key_user_model_max_budget",
        "user_api_key_team_id",
        "user_api_key_team_alias",
        "user_api_key_team_spend",
        "user_api_key_team_max_budget",
        "user_api_key_team_table_max_budget",
        "user_api_key_team_budget_reset_at",
        "user_api_key_team_model_max_budget",
        "user_api_key_team_member_model_max_budget",
        "user_api_key_team_metadata",
        "user_api_key_team_object_permission_id",
        "user_api_key_project_id",
        "user_api_key_project_alias",
        "user_api_key_project_model_max_budgets",
        "user_api_key_org_id",
        "user_api_key_org_alias",
        "user_api_key_org_spend",
        "user_api_key_org_max_budget",
        "user_api_key_organization_model_max_budgets",
        "user_api_key_end_user_id",
        "user_api_key_end_user_model_max_budget",
        "user_api_key_tag_model_max_budgets",
        "user_api_key_customer_member_id",
        "user_api_key_customer_team_id",
        "user_api_key_customer_org_id",
        "user_api_key_customer_org_alias",
        "user_api_key_customer_team_alias",
        "user_api_key_customer_member_alias",
        "user_api_key_customer_budget_scopes",
        "user_api_key_customer_hierarchy",
        "user_api_key_customer_usage",
        "user_api_key_app_id",
        "user_api_key_app_group_id",
        "user_api_key_app_alias",
        "user_api_key_request_route",
        "user_api_key_metadata",
        "user_api_key_auth_metadata",
        "user_api_key_auth",
        "user_api_key_object_permission_id",
        "user_api_key_exact_cache_partition",
        "user_api_key_matched_model_access_groups",
        # Claves `litellm_*` inyectadas en `metadata` por `litellm_pre_call_utils.py`.
        "litellm_api_version",
        "litellm_received_at",
        "litellm_parent_otel_span",
        "litellm_roi_estimator",
        "litellm_session_id_generated",
        "litellm_session_id_omitted",
        "litellm_caller_session_id",
        "litellm_session_id_inherited",
        "litellm_previous_response_ids",
        "litellm_gateway_injected_cache",
        # Claves `_*` internas de `metadata` en LiteLLM 1.114.0.
        "_headroom_request_context",
        "_pillar_response_headers_trusted",
        "_guardrail_pipelines",
        "_pipeline_managed_guardrails",
        "_failover_excluded_ids",
        "_agentic_loop_depth",
        "_pre_call_executed_guardrails",
        "_session_deployment_affinity_ttl",
        "_session_deployment_affinity_conversation",
        "_session_deployment_affinity_declined",
        "_consumed_request_tags",
        "_routing_request_tags",
        "_baggage_mapped_tags",
        "_managed_background_response",
        "_unmanaged_batch_billed_by_cost_poller",
        "_client_output_ceiling",
        "_litellm_router_usage_counted_tokens",
        "_litellm_usage_based_routing_counted_tokens",
        "_complexity_router_child_session_id",
        "_complexity_router_return_raw_model_name",
        "_litellm_code_execution_enabled",
        # Figura aquí por contrato, pero se trata aparte: se compara contra la parte del cliente.
        "requester_metadata",
    }
)
REQUESTER_METADATA_KEY = "requester_metadata"
TEXT_LIST_METADATA_KEYS = frozenset({"tags", "caller_tags"})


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


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_bool(value: Any) -> bool:
    return isinstance(value, bool)


def _one_of(allowed: frozenset[str]) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and value in allowed


# Reglas de tipo para escalares de chat (valor `None` siempre válido: equivale a ausencia).
CHAT_SCALAR_RULES: dict[str, Callable[[Any], bool]] = {
    "temperature": _is_number,
    "top_p": _is_number,
    "presence_penalty": _is_number,
    "frequency_penalty": _is_number,
    "max_tokens": _is_int,
    "max_completion_tokens": _is_int,
    "n": _is_int,
    "seed": _is_int,
    "top_logprobs": _is_int,
    "stream": _is_bool,
    "logprobs": _is_bool,
    "parallel_tool_calls": _is_bool,
    "store": _is_bool,
    "reasoning_effort": _one_of(REASONING_EFFORTS),
    "service_tier": _one_of(SERVICE_TIERS),
    "verbosity": _one_of(VERBOSITIES),
}
EMBEDDING_SCALAR_RULES: dict[str, Callable[[Any], bool]] = {
    "dimensions": _is_int,
    "encoding_format": _one_of(ENCODING_FORMATS),
}
CHAT_TOP_LEVEL_KEYS = frozenset(
    {
        "model",
        "messages",
        "user",
        "stop",
        "tools",
        "tool_choice",
        "response_format",
        "stream_options",
        "logit_bias",
        "metadata",
    }
) | frozenset(CHAT_SCALAR_RULES)
EMBEDDING_TOP_LEVEL_KEYS = frozenset({"model", "input", "user", "metadata"}) | frozenset(
    EMBEDDING_SCALAR_RULES
)


def _may_contain_pii(text: str) -> bool:
    """Prefiltro: falso si el texto no puede contener ninguna de las entidades v1."""
    if len(text) < MIN_SCANNABLE_LENGTH:
        return False
    if "@" in text:
        return True
    return sum(ch.isdigit() for ch in text) >= MIN_DIGITS_WITHOUT_AT


def _put_unique(target: dict[str, Any], key: str, value: Any) -> None:
    """Si dos claves quedan iguales al enmascararse, se perdería un valor: se rechaza."""
    if key in target:
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    target[key] = value


def _contains_own(span: DetectedSpan, own: list[DetectedSpan], shift: int) -> bool:
    """Si `span` contiene entero un candidato del mismo tipo de una parte que empieza en `shift`."""
    at = bisect_left(own, span.start - shift, key=lambda o: o.start)
    while at < len(own) and own[at].start + shift < span.end:
        if own[at].entity == span.entity and own[at].end + shift <= span.end:
            return True
        at += 1
    return False


def _analyze_joined_parts(
    texts: list[str], engine: PiiEngine
) -> tuple[list[list[DetectedSpan]], list[tuple[str, str]]]:
    """Analiza las partes de un `content` sueltas y unidas (ADR-006, C.1).

    Devuelve los candidatos de cada parte y los datos partidos como (entidad, valor unido).
    """

    def _candidates(text: str) -> list[DetectedSpan]:
        return engine.candidates(text) if _may_contain_pii(text) else []

    own = [sorted(_candidates(text)) for text in texts]
    seen = [{(s.start, s.end, s.entity) for s in spans} for spans in own]
    # Posiciones sobre la unión sin separador. Datos partidos con su valor y hallazgos de contexto.
    crossing: list[tuple[DetectedSpan, str]] = []
    contextual: list[tuple[int, DetectedSpan]] = []
    filled = [k for k, text in enumerate(texts) if text]
    offsets = [0]
    for k in filled:
        offsets.append(offsets[-1] + len(texts[k]))
    count = len(filled)
    for separator in PART_SEPARATORS:
        for i in range(count):
            ends = list(range(i + 2, min(i + MAX_JOINED_PARTS, count) + 1))
            if i == 0 and count > MAX_JOINED_PARTS:
                ends.append(count)  # El `content` completo se analiza siempre.
            for j in ends:
                interior = offsets[j - 1] - offsets[i + 1]
                if (i, j) != (0, count) and interior > MAX_INTERIOR_LENGTH:
                    continue
                joined = separator.join(texts[k] for k in filled[i:j])
                found = _candidates(joined)
                if not found:
                    continue
                # Inicio de cada parte del tramo dentro del texto unido.
                starts = [offsets[n] - offsets[i] + (n - i) * len(separator) for n in range(i, j)]
                for span in found:
                    # Partes que toca el candidato: de `first` a `last`.
                    first = i + bisect_right(starts, span.start) - 1
                    last = i + bisect_left(starts, span.end) - 1
                    if any(
                        _contains_own(span, own[filled[n]], starts[n - i])
                        for n in range(first, last + 1)
                    ):
                        continue
                    if first == last:
                        k, s = filled[first], starts[first - i]
                        local = replace(span, start=span.start - s, end=span.end - s)
                        if (local.start, local.end, local.entity) not in seen[k]:
                            seen[k].add((local.start, local.end, local.entity))
                            contextual.append((first, local))
                        continue
                    # Posiciones sin separadores: restar los que quedan antes de cada extremo.
                    begin = offsets[i] + span.start - (first - i) * len(separator)
                    end = offsets[i] + span.end - (last - i) * len(separator)
                    crossing.append(
                        (replace(span, start=begin, end=end), joined[span.start : span.end])
                    )

    # De los partidos que se solapan y son del mismo tipo cuenta el más largo; a igualdad, el
    # primero.
    kept: dict[str, list[DetectedSpan]] = {}
    split: list[tuple[DetectedSpan, str]] = []
    for span, value in sorted(crossing, key=lambda c: c[0].start - c[0].end):
        if add_if_free(kept.setdefault(span.entity, []), span):
            split.append((span, value))
    split.sort(key=lambda c: (c[0].start, c[0].end, c[0].entity))

    merged = [list(spans) for spans in own]
    for n, local in contextual:
        # Lo que queda entero dentro de un dato partido del mismo tipo no se cuenta otra vez.
        place = replace(local, start=offsets[n] + local.start, end=offsets[n] + local.end)
        same = kept.get(local.entity, [])
        at = bisect_right(same, place.start, key=lambda c: c.start) - 1
        if at < 0 or same[at].end < place.end:
            merged[filled[n]].append(local)
    return merged, [(span.entity, value) for span, value in split]


def _redact_json_value(value: Any, scan_fn: Callable[[str], str], depth: int = 1) -> Any:
    """Enmascara recursivamente claves y valores de un JSON puro (devuelve estructuras nuevas).

    Rechaza (sin `RecursionError`) cualquier contenedor más profundo que `MAX_JSON_DEPTH`,
    claves no cadena y tipos que no son JSON.
    """
    if isinstance(value, str):
        return scan_fn(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if not isinstance(value, (list, dict)) or depth > MAX_JSON_DEPTH:
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if isinstance(value, list):
        return [_redact_json_value(item, scan_fn, depth + 1) for item in value]
    redacted: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        _put_unique(redacted, scan_fn(key), _redact_json_value(item, scan_fn, depth + 1))
    return redacted


def _redact_text_list(value: Any, scan_fn: Callable[[str], str]) -> list[str]:
    """Enmascara una lista (o tupla) de cadenas; cualquier otro tipo se rechaza."""
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    return [scan_fn(item) for item in value]


def _redact_stop(value: Any, scan_fn: Callable[[str], str]) -> Any:
    """`stop` es `None`, una cadena o una lista de cadenas."""
    if value is None:
        return None
    if isinstance(value, str):
        return scan_fn(value)
    return _redact_text_list(value, scan_fn)


def _is_json_like(value: Any) -> bool:
    """Devuelve True si el valor es JSON-like (`str`, número, `bool`, `None`, `list`, `dict`)."""
    return value is None or isinstance(value, (str, bool, int, float, list, dict))


def _is_proxy_metadata_key(key: str) -> bool:
    return key in PROXY_METADATA_KEYS


def _scan_metadata_value(key: str, value: Any, scan_fn: Callable[[str], str]) -> Any:
    """Escanea un valor de `metadata` si es JSON-like; los objetos no JSON-like quedan intactos."""
    if key in TEXT_LIST_METADATA_KEYS:
        return _redact_text_list(value, scan_fn)
    if _is_json_like(value):
        return _redact_json_value(value, scan_fn)
    return value


def _redact_requester_metadata(
    value: Any,
    client_metadata: dict[str, Any],
    masked_client_metadata: dict[str, Any],
    scan_fn: Callable[[str], str],
) -> Any:
    """Sin doble conteo si es igual a la parte del cliente; si difiere, se escanea por separado."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if value == client_metadata:
        return dict(masked_client_metadata)
    merged: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        _put_unique(merged, scan_fn(key), _scan_metadata_value(key, item, scan_fn))
    return merged


def _redact_metadata(metadata: Any, scan_fn: Callable[[str], str]) -> Any:
    """Contrato §2.B: claves fijas del proxy intactas; resto escaneadas."""
    if metadata is None:
        return None
    if not isinstance(metadata, dict):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    redacted: dict[str, Any] = {}
    client_metadata: dict[str, Any] = {}
    masked_client_metadata: dict[str, Any] = {}
    for key, value in metadata.items():
        if not isinstance(key, str):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        if key == REQUESTER_METADATA_KEY or _is_proxy_metadata_key(key):
            continue
        masked_value = _scan_metadata_value(key, value, scan_fn)
        masked_key = scan_fn(key)
        client_metadata[key] = value
        _put_unique(redacted, masked_key, masked_value)
        masked_client_metadata[masked_key] = masked_value

    for key, value in metadata.items():
        if key == REQUESTER_METADATA_KEY:
            redacted[key] = _redact_requester_metadata(
                value, client_metadata, masked_client_metadata, scan_fn
            )
        elif _is_proxy_metadata_key(key):
            redacted[key] = value
    return redacted


def _redact_arguments(raw_args: str, scan_fn: Callable[[str], str]) -> str:
    """Enmascara argumentos JSON manteniendo un JSON válido o texto enmascarado si falla."""
    try:
        parsed = json.loads(raw_args)
    except json.JSONDecodeError:
        return scan_fn(raw_args)
    except RecursionError as exc:
        # Anidación extrema: rechazo limpio del contrato, nunca un error no controlado.
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE) from exc
    return json.dumps(_redact_json_value(parsed, scan_fn), ensure_ascii=False)


def _validate_cache_control(cache_control: Any) -> None:
    """Acepta `None` o `{"type": "ephemeral"}` con `ttl` opcional en `5m`/`1h`; resto, rechazo."""
    if cache_control is None:
        return
    if not isinstance(cache_control, dict) or not set(cache_control).issubset(
        ALLOWED_CACHE_CONTROL_KEYS
    ):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if cache_control.get("type") != CACHE_CONTROL_TYPE:
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if "ttl" in cache_control:
        ttl = cache_control["ttl"]
        if not isinstance(ttl, str) or ttl not in CACHE_CONTROL_TTLS:
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)


def _redact_content(
    content: Any, scan_fn: Callable[[str], str], scan_parts: Callable[[list[str]], list[str]]
) -> Any:
    """Valida y enmascara `content` (`str`, lista de partes `text` o `None`).

    `image_url` y cualquier otra parte se rechazan en v1 (contrato §3).
    """
    if content is None:
        return None
    if isinstance(content, str):
        return scan_fn(content)
    if not isinstance(content, list):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    for part in content:
        if not isinstance(part, dict) or part.get("type") != "text":
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        if not set(part).issubset(ALLOWED_TEXT_PART_KEYS) or not isinstance(part.get("text"), str):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        _validate_cache_control(part.get("cache_control"))
    redacted = scan_parts([part["text"] for part in content])
    for part, text in zip(content, redacted, strict=True):
        part["text"] = text
    return content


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
    if not isinstance(fn.get("name"), str):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    fn["name"] = scan_fn(fn["name"])
    if "arguments" in fn and fn["arguments"] is not None:
        if not isinstance(fn["arguments"], str):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        fn["arguments"] = _redact_arguments(fn["arguments"], scan_fn)


def _redact_message(
    message: Any, scan_fn: Callable[[str], str], scan_parts: Callable[[list[str]], list[str]]
) -> None:
    """Valida por lista blanca y enmascara los campos textuales de un mensaje."""
    if not isinstance(message, dict):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if not set(message).issubset(ALLOWED_MESSAGE_KEYS):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if message.get("role") not in ALLOWED_ROLES:
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    if "content" in message:
        message["content"] = _redact_content(message["content"], scan_fn, scan_parts)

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
                or tool_call.get("type") != TOOL_CALL_TYPE
                or "function" not in tool_call
            ):
                raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
            _scan_optional_str(tool_call, "id", scan_fn)
            _redact_function_object(tool_call["function"], scan_fn)

    if "function_call" in message and message["function_call"] is not None:
        _redact_function_object(message["function_call"], scan_fn)


def _check_top_level_keys(data: dict[str, Any], allowed: frozenset[str]) -> None:
    """Contrato §2.E: cualquier clave de nivel superior fuera de la lista blanca se rechaza."""
    for key in data:
        if not isinstance(key, str) or key in ALWAYS_REJECTED_TOP_LEVEL_KEYS:
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        if key in allowed or key in PROXY_INTERNAL_TOP_LEVEL_KEYS:
            continue
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)


def _check_scalar_fields(data: dict[str, Any], rules: dict[str, Callable[[Any], bool]]) -> None:
    """Tipo estricto de escalares; `None` equivale a ausencia."""
    for key, is_valid in rules.items():
        value = data.get(key)
        if value is not None and not is_valid(value):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)


def _check_chat_extras(data: dict[str, Any]) -> None:
    """Validación de `stream_options` y `logit_bias` (contrato §2.C)."""
    stream_options = data.get("stream_options")
    if stream_options is not None:
        if not isinstance(stream_options, dict) or not set(stream_options).issubset(
            ALLOWED_STREAM_OPTION_KEYS
        ):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        if "include_usage" in stream_options and not _is_bool(stream_options["include_usage"]):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    logit_bias = data.get("logit_bias")
    if logit_bias is not None:
        if not isinstance(logit_bias, dict):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
        for token, bias in logit_bias.items():
            if (
                not isinstance(token, str)
                or TOKEN_ID_PATTERN.fullmatch(token) is None
                or not _is_number(bias)
            ):
                raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)


def _check_embedding_input(data: dict[str, Any]) -> None:
    """`input` es obligatorio: `str` o lista de `str` (contrato §2.D)."""
    raw_input = data.get("input")
    if raw_input is None:
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if isinstance(raw_input, str):
        return
    if not isinstance(raw_input, list) or not all(isinstance(item, str) for item in raw_input):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)


def _check_common_fields(data: dict[str, Any]) -> None:
    """`model` obligatorio (`str`), `user` opcional (`str|None`) y `num_retries` en `{0, None}`."""
    if not isinstance(data.get("model"), str):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    user = data.get("user")
    if user is not None and not isinstance(user, str):
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    if "num_retries" in data:
        num_retries = data["num_retries"]
        if num_retries is not None and (not _is_int(num_retries) or num_retries != 0):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)


def redact_request(
    data: dict[str, Any],
    call_type: str,
    engine: PiiEngine,
    salt: str,
) -> RedactionOutcome:
    """Enmascara PII en la petición o lanza PiiBlockedError según la política."""
    try:
        return _redact_request_impl(data, call_type, engine, salt)
    except PiiBlockedError as exc:
        if exc.event is None:
            event = AuditEvent(
                call_type=call_type,
                action="reject",
                counts={},
                value_hashes=(),
            )
            raise PiiBlockedError(exc.code, exc.entities, event=event) from exc
        raise


def _redact_request_impl(
    data: dict[str, Any],
    call_type: str,
    engine: PiiEngine,
    salt: str,
) -> RedactionOutcome:
    if call_type not in SUPPORTED_CALL_TYPES:
        raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)

    is_embedding = call_type in EMBEDDING_CALL_TYPES
    if is_embedding:
        _check_top_level_keys(data, EMBEDDING_TOP_LEVEL_KEYS)
        _check_scalar_fields(data, EMBEDDING_SCALAR_RULES)
        _check_embedding_input(data)
    else:
        _check_top_level_keys(data, CHAT_TOP_LEVEL_KEYS)
        _check_scalar_fields(data, CHAT_SCALAR_RULES)
        _check_chat_extras(data)
        if not isinstance(data.get("messages"), list):
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE)
    _check_common_fields(data)

    # Copia superficial: las claves internas del proxy conservan su identidad (no son copiables).
    # Solo se copian en profundidad las estructuras del cliente que se mutan en sitio.
    cloned = dict(data)
    if not is_embedding:
        try:
            cloned["messages"] = copy.deepcopy(data["messages"])
        except RecursionError as exc:
            raise PiiBlockedError(UNSUPPORTED_ERROR_CODE) from exc
    counts: dict[str, int] = {}
    value_hashes: list[str] = []
    blocked_entities: set[str] = set()

    def _audit(entity: str, value: str) -> None:
        value_hashes.append(hash_value(value, salt))
        counts[entity] = counts.get(entity, 0) + 1

    def _apply(text: str, candidates: list[DetectedSpan]) -> str:
        if not candidates:
            return text
        for span in engine.audited_spans(candidates):
            _audit(span.entity, text[span.start : span.end])
            if engine.blocks(span.entity):
                blocked_entities.add(span.entity)
        result = engine.apply_policy(text, candidates)
        return text if result.text is None else result.text

    def _scan_text(text: str) -> str:
        if not _may_contain_pii(text):
            return text
        return _apply(text, engine.candidates(text))

    def _scan_parts(texts: list[str]) -> list[str]:
        candidates, split_values = _analyze_joined_parts(texts, engine)
        redacted = [_apply(text, spans) for text, spans in zip(texts, candidates, strict=True)]
        for entity, value in split_values:
            # Un dato partido rechaza la petición aunque la acción de la entidad sea `mask`.
            _audit(entity, value)
            blocked_entities.add(entity)
        return redacted

    if is_embedding:
        raw_input = data["input"]
        if isinstance(raw_input, str):
            cloned["input"] = _scan_text(raw_input)
        else:
            cloned["input"] = [_scan_text(item) for item in raw_input]
    else:
        for message in cloned["messages"]:
            _redact_message(message, _scan_text, _scan_parts)
        if "stop" in data:
            cloned["stop"] = _redact_stop(data["stop"], _scan_text)
        for key in ("tools", "tool_choice", "response_format"):
            if key in data:
                cloned[key] = _redact_json_value(data[key], _scan_text)

    cloned["model"] = _scan_text(data["model"])
    if data.get("user") is not None:
        cloned["user"] = _scan_text(data["user"])
    if "metadata" in data:
        cloned["metadata"] = _redact_metadata(data["metadata"], _scan_text)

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

    @staticmethod
    def _extract_valid_request_id(data: dict[str, Any]) -> str | None:
        metadata = data.get("metadata")
        if not isinstance(metadata, dict):
            return None
        raw_id = metadata.get("llmgate_request_id")
        if not isinstance(raw_id, str):
            return None
        try:
            UUID(raw_id)
        except ValueError:
            return None
        return raw_id

    def _emit_audit_event(
        self,
        event: AuditEvent,
        request_id: str | None,
        user_api_key_dict: Any,
    ) -> None:
        self._sink(event)
        request_sink = current_request_sink()
        if request_sink is None:
            return
        raw_alias = getattr(user_api_key_dict, "key_alias", None)
        key_alias = raw_alias if isinstance(raw_alias, str) else None
        with contextlib.suppress(Exception):
            request_sink(event, request_id, key_alias)

    async def async_pre_call_hook(
        self,
        user_api_key_dict: Any,
        cache: Any,
        data: dict[str, Any],
        call_type: str,
    ) -> dict[str, Any]:
        """Hook previo a la llamada al proveedor: audita y enmascara o rechaza."""
        _ = cache
        saved_request_id = self._extract_valid_request_id(data)
        scan_data = data
        if saved_request_id is not None:
            scan_data = dict(data)
            scan_metadata = dict(data["metadata"])
            scan_metadata.pop("llmgate_request_id", None)
            scan_data["metadata"] = scan_metadata
        try:
            outcome = redact_request(scan_data, call_type, self._engine, self._salt)
        except PiiBlockedError as exc:
            if exc.event is not None:
                self._emit_audit_event(exc.event, saved_request_id, user_api_key_dict)
            raise
        if outcome.event is not None:
            self._emit_audit_event(outcome.event, saved_request_id, user_api_key_dict)
        result_data = outcome.data
        if saved_request_id is not None and isinstance(result_data.get("metadata"), dict):
            restored_metadata = dict(result_data["metadata"])
            restored_metadata["llmgate_request_id"] = saved_request_id
            result_data["metadata"] = restored_metadata
        return result_data
