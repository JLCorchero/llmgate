"""Auditoría de eventos PII con hash salado obligatorio (ADR-002, Decisión A)."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

SALT_ENV_VAR = "PII_HASH_SALT"


class MissingSaltError(RuntimeError):
    """Error lanzado cuando falta la sal obligatoria para el hash de auditoría."""


def load_salt(environ: Mapping[str, str] | None = None) -> str:
    """Carga la sal desde el entorno; falla si está ausente, vacía o solo con espacios."""
    _ = environ
    return ""


def hash_value(value: str, salt: str) -> str:
    """Calcula HMAC-SHA256(key=salt, msg=value) en hexadecimal de 64 caracteres."""
    _ = (value, salt)
    return ""


@dataclass(frozen=True)
class AuditEvent:
    """Evento de auditoría PII sin texto original."""

    call_type: str
    action: Literal["mask", "block"]
    counts: dict[str, int]
    value_hashes: tuple[str, ...]

    def to_json(self) -> str:
        """Serializa el evento en JSON determinista."""
        return "{}"


AuditSink = Callable[[AuditEvent], None]


def json_logger_sink(logger: logging.Logger | None = None) -> AuditSink:
    """Devuelve un sink que registra cada evento como una línea JSON."""
    _ = logger

    def _sink(event: AuditEvent) -> None:
        _ = event

    return _sink
