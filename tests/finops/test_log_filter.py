"""Tests del filtro de redacción de logs de LiteLLM (Fase 3 · T3a.2 · Entrega 1 ROJO)."""

import logging
import sys

import pytest

from llmgate.finops.adapters.log_filter import LOGGER_NAMES, RedactErrorsFilter, install

DNI = "12345678Z"
FREE_TEXT = "hola soy texto libre"


@pytest.fixture(autouse=True)
def _clean_litellm_loggers() -> object:
    """Retira instancias de `RedactErrorsFilter` antes y después de cada test."""
    for name in LOGGER_NAMES:
        logger = logging.getLogger(name)
        logger.filters[:] = [f for f in logger.filters if not isinstance(f, RedactErrorsFilter)]
    yield
    for name in LOGGER_NAMES:
        logger = logging.getLogger(name)
        logger.filters[:] = [f for f in logger.filters if not isinstance(f, RedactErrorsFilter)]


def test_filter_redacts_error_with_exception_class_and_clears_extras() -> None:
    flt = RedactErrorsFilter()
    try:
        raise RuntimeError(f"boom {DNI} {FREE_TEXT}")
    except RuntimeError:
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        name="LiteLLM Proxy",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Error del proveedor %s %s",
        args=(DNI, FREE_TEXT),
        exc_info=exc_info,
        sinfo=f"stack {DNI} {FREE_TEXT}",
    )
    record.exc_text = f"cached traceback {DNI}"

    assert flt.filter(record) is True
    assert record.getMessage() == "llmgate_redacted_error class=RuntimeError"
    assert record.args == ()
    assert record.exc_info is None
    assert record.exc_text is None
    assert record.stack_info is None
    assert DNI not in record.getMessage()
    assert FREE_TEXT not in record.getMessage()


def test_filter_uses_unknown_class_when_no_exc_info() -> None:
    flt = RedactErrorsFilter()
    record = logging.LogRecord(
        name="LiteLLM",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg=f"Fallo sin excepcion {DNI}",
        args=(),
        exc_info=None,
    )

    assert flt.filter(record) is True
    assert record.getMessage() == "llmgate_redacted_error class=unknown"
    assert DNI not in record.getMessage()


@pytest.mark.parametrize("level", [logging.DEBUG, logging.INFO, logging.WARNING])
def test_filter_preserves_records_below_error(level: int) -> None:
    flt = RedactErrorsFilter()
    record = logging.LogRecord(
        name="LiteLLM Router",
        level=level,
        pathname=__file__,
        lineno=1,
        msg="mensaje %s",
        args=("operativo",),
        exc_info=None,
    )

    assert flt.filter(record) is True
    assert record.getMessage() == "mensaje operativo"


def test_filter_redacts_critical_records_too() -> None:
    flt = RedactErrorsFilter()
    record = logging.LogRecord(
        name="LiteLLM",
        level=logging.CRITICAL,
        pathname=__file__,
        lineno=1,
        msg=f"critico {FREE_TEXT}",
        args=(),
        exc_info=None,
    )

    assert flt.filter(record) is True
    assert record.getMessage() == "llmgate_redacted_error class=unknown"


def test_install_attaches_filter_to_all_litellm_loggers_without_duplicates() -> None:
    install()
    install()

    assert set(LOGGER_NAMES) == {"LiteLLM", "LiteLLM Proxy", "LiteLLM Router"}
    for name in LOGGER_NAMES:
        logger = logging.getLogger(name)
        matches = [f for f in logger.filters if isinstance(f, RedactErrorsFilter)]
        assert len(matches) == 1, f"{name} debe tener exactamente un RedactErrorsFilter"
