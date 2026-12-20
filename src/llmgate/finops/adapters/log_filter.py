"""Filtro de logs de LiteLLM para redactar texto de errores (Fase 3 · T3a.2)."""

import logging

LOGGER_NAMES: tuple[str, ...] = ("LiteLLM", "LiteLLM Proxy", "LiteLLM Router")
REDACTED_MESSAGE_PREFIX = "llmgate_redacted_error"


class RedactErrorsFilter(logging.Filter):
    """Sustituye mensajes de nivel >= ERROR por un texto fijo con la clase de excepción."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.ERROR:
            exc_info = record.exc_info
            if isinstance(exc_info, tuple) and len(exc_info) >= 1 and exc_info[0] is not None:
                exc_class = exc_info[0].__name__
            else:
                exc_class = "unknown"
            record.msg = f"{REDACTED_MESSAGE_PREFIX} class={exc_class}"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


def install() -> None:
    """Instala el filtro en los tres loggers de LiteLLM sin duplicarlo."""
    for name in LOGGER_NAMES:
        logger = logging.getLogger(name)
        if not any(isinstance(flt, RedactErrorsFilter) for flt in logger.filters):
            logger.addFilter(RedactErrorsFilter())
