"""Tests de auditoría PII y gestión de sal (ADR-002, CA5.3).

Fase 1 · T5 · ETAPA 1 · ROJO: los stubs de `audit.py` devuelven neutros.
"""

import hashlib
import hmac
import json
import logging

import pytest

from llmgate.pii.audit import (
    SALT_ENV_VAR,
    AuditEvent,
    MissingSaltError,
    hash_value,
    json_logger_sink,
    load_salt,
)

TEST_SALT = "unit-test-salt-value"
RAW_DNI = "12345678Z"
RAW_EMAIL = "cliente.1234@example.com"


def test_load_salt_returns_present_value() -> None:
    assert load_salt({SALT_ENV_VAR: TEST_SALT}) == TEST_SALT


def test_load_salt_reads_os_environ_when_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SALT_ENV_VAR, TEST_SALT)
    assert load_salt(None) == TEST_SALT


@pytest.mark.parametrize(
    "environ",
    [
        {},
        {SALT_ENV_VAR: ""},
        {SALT_ENV_VAR: "   "},
    ],
    ids=["missing", "empty", "whitespace"],
)
def test_load_salt_raises_on_invalid_env(environ: dict[str, str]) -> None:
    with pytest.raises(MissingSaltError):
        load_salt(environ)


def test_hash_value_matches_hmac_sha256_and_varies() -> None:
    expected = hmac.new(TEST_SALT.encode(), RAW_DNI.encode(), hashlib.sha256).hexdigest()
    digest = hash_value(RAW_DNI, TEST_SALT)

    assert len(digest) == 64
    assert all(ch in "0123456789abcdef" for ch in digest)
    assert digest == expected
    assert hash_value(RAW_DNI, TEST_SALT) == digest
    assert hash_value(RAW_DNI, "other-salt") != digest
    assert hash_value(RAW_EMAIL, TEST_SALT) != digest


def test_audit_event_to_json_excludes_original_values() -> None:
    dni_hash = hmac.new(TEST_SALT.encode(), RAW_DNI.encode(), hashlib.sha256).hexdigest()
    event = AuditEvent(
        call_type="acompletion",
        action="mask",
        counts={"ES_DNI": 1},
        value_hashes=(dni_hash,),
    )
    payload = event.to_json()
    parsed = json.loads(payload)

    assert parsed == {
        "action": "mask",
        "call_type": "acompletion",
        "counts": {"ES_DNI": 1},
        "value_hashes": [dni_hash],
    }
    assert RAW_DNI not in payload


def test_json_logger_sink_writes_json_without_raw_pii(
    caplog: pytest.LogCaptureFixture,
) -> None:
    dni_hash = hmac.new(TEST_SALT.encode(), RAW_DNI.encode(), hashlib.sha256).hexdigest()
    event = AuditEvent(
        call_type="completion",
        action="block",
        counts={"ES_DNI": 1},
        value_hashes=(dni_hash,),
    )
    sink = json_logger_sink()

    with caplog.at_level(logging.INFO, logger="llmgate.pii.audit"):
        sink(event)

    assert len(caplog.records) == 1
    assert caplog.records[0].name == "llmgate.pii.audit"
    parsed = json.loads(caplog.records[0].getMessage())
    assert parsed["action"] == "block"
    assert parsed["counts"] == {"ES_DNI": 1}
    assert parsed["value_hashes"] == [dni_hash]
    assert RAW_DNI not in caplog.text


def test_default_sink_emits_info_to_stream_even_if_root_is_silent() -> None:
    """LiteLLM deja el root en WARNING sin handlers: el logger de auditoría debe tener su
    propio StreamHandler a INFO (sin duplicarlo) para que los eventos lleguen a los logs."""
    audit_logger = logging.getLogger("llmgate.pii.audit")

    json_logger_sink()
    json_logger_sink()

    stream_handlers = [h for h in audit_logger.handlers if isinstance(h, logging.StreamHandler)]
    assert len(stream_handlers) == 1
    assert audit_logger.isEnabledFor(logging.INFO)


def test_audit_event_reject_serializes_without_values() -> None:
    event = AuditEvent(
        call_type="acompletion",
        action="reject",
        counts={},
        value_hashes=(),
    )
    parsed = json.loads(event.to_json())

    assert parsed == {
        "action": "reject",
        "call_type": "acompletion",
        "counts": {},
        "value_hashes": [],
    }
