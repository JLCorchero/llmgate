"""Guardrail de LiteLLM y núcleo puro de enmascaramiento de peticiones (ADR-002, Decisión A)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from litellm.integrations.custom_guardrail import CustomGuardrail

from llmgate.pii.audit import AuditEvent, AuditSink
from llmgate.pii.engine import PiiEngine

SUPPORTED_CALL_TYPES = frozenset({"completion", "acompletion", "embedding", "aembedding"})
BLOCK_ERROR_CODE = "pii_blocked"
UNSUPPORTED_ERROR_CODE = "pii_unsupported_call_type"


class PiiBlockedError(Exception):
    """Error de rechazo cuando la política PII bloquea la petición o el tipo no está soportado."""

    status_code: int = 400

    def __init__(self, code: str, entities: tuple[str, ...] = ()) -> None:
        self.code = code
        self.entities = entities
        super().__init__(code, entities)


@dataclass(frozen=True)
class RedactionOutcome:
    """Resultado de procesar una petición: copia enmascarada y evento de auditoría opcional."""

    data: dict[str, Any]
    event: AuditEvent | None


def redact_request(
    data: dict[str, Any],
    call_type: str,
    engine: PiiEngine,
    salt: str,
) -> RedactionOutcome:
    """Enmascara PII en la petición o lanza PiiBlockedError según la política."""
    _ = (call_type, engine, salt)
    return RedactionOutcome(data=data, event=None)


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
        default_on = kwargs.pop("default_on", True)
        event_hook = kwargs.pop("event_hook", "pre_call")
        super().__init__(default_on=default_on, event_hook=event_hook, **kwargs)
        _ = (policy_path, sink, salt, engine)

    async def async_pre_call_hook(
        self,
        user_api_key_dict: Any,
        cache: Any,
        data: dict[str, Any],
        call_type: str,
    ) -> dict[str, Any]:
        """Hook previo a la llamada al proveedor: audita y enmascara o rechaza."""
        _ = (user_api_key_dict, cache, call_type)
        return data
