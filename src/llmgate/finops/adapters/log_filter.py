"""Filtro de logs de LiteLLM para redactar texto de errores (Fase 3 · T3a.2).

Entrega 1 (ROJO): stub mínimo que no altera los registros ni instala filtros.
"""

import logging

LOGGER_NAMES: tuple[str, ...] = ("LiteLLM", "LiteLLM Proxy", "LiteLLM Router")
REDACTED_MESSAGE_PREFIX = "llmgate_redacted_error"


class RedactErrorsFilter(logging.Filter):
    """Sustituye mensajes de nivel >= ERROR por un texto fijo con la clase de excepción."""

    def filter(self, record: logging.LogRecord) -> bool:
        _ = record
        return True


def install() -> None:
    """Instala el filtro en los tres loggers de LiteLLM sin duplicarlo."""
