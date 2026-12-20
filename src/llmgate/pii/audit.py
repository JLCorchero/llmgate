"""Auditoría de eventos PII con hash salado obligatorio (ADR-002, Decisión A)."""

import hashlib
import hmac
import json
import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Literal

SALT_ENV_VAR = "PII_HASH_SALT"


class MissingSaltError(RuntimeError):
    """Error lanzado cuando falta la sal obligatoria para el hash de auditoría."""


def load_salt(environ: Mapping[str, str] | None = None) -> str:
    """Carga la sal desde el entorno; falla si está ausente, vacía o solo con espacios."""
    source = os.environ if environ is None else environ
    salt = source.get(SALT_ENV_VAR, "")
    if not salt or not salt.strip():
        raise MissingSaltError(
            f"Falta la variable de entorno obligatoria {SALT_ENV_VAR} o está vacía."
        )
    return salt


def hash_value(value: str, salt: str) -> str:
    """Calcula HMAC-SHA256(key=salt, msg=value) en hexadecimal de 64 caracteres."""
    return hmac.new(salt.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class AuditEvent:
    """Evento de auditoría PII sin texto original."""

    call_type: str
    action: Literal["mask", "block", "reject"]
    counts: dict[str, int]
    value_hashes: tuple[str, ...]

    def to_json(self) -> str:
        """Serializa el evento en JSON determinista."""
        return json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)


AuditSink = Callable[[AuditEvent], None]
RequestAuditSink = Callable[[AuditEvent, str | None, str | None], None]
_REQUEST_SINK: RequestAuditSink | None = None


def register_request_sink(sink: RequestAuditSink | None) -> None:
    """Registra o limpia el sink secundario que recibe `(event, request_id, key_alias)`."""
    global _REQUEST_SINK
    _REQUEST_SINK = sink


def current_request_sink() -> RequestAuditSink | None:
    """Devuelve el sink secundario activo, o `None` si no hay ninguno."""
    return _REQUEST_SINK


def json_logger_sink(logger: logging.Logger | None = None) -> AuditSink:
    """Devuelve un sink que registra cada evento como una línea JSON."""
    if logger is None:
        target_logger = logging.getLogger("llmgate.pii.audit")
        if target_logger.level == logging.NOTSET:
            target_logger.setLevel(logging.INFO)
        if not any(isinstance(h, logging.StreamHandler) for h in target_logger.handlers):
            target_logger.addHandler(logging.StreamHandler())
    else:
        target_logger = logger

    def _sink(event: AuditEvent) -> None:
        target_logger.info(event.to_json())

    return _sink
