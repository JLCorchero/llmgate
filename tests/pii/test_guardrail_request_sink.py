"""Tests del sink secundario con contexto de petición en el guardrail (Fase 3 · T3a.2 · ROJO)."""

import asyncio
import copy
import types
from pathlib import Path
from typing import Any

import pytest

from llmgate.pii.audit import (
    AuditEvent,
    current_request_sink,
    register_request_sink,
)
from llmgate.pii.engine import EntityPolicy, PiiEngine, PiiPolicy, load_policy
from llmgate.pii.guardrail import LLMGatePiiGuardrail, PiiBlockedError, redact_request

ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT / "policies" / "pii.yaml"
TEST_SALT = "unit-test-salt-value"
DNI = "12345678Z"
# UUID válido con secuencias numéricas que no deben ser alteradas ni tratadas como PII.
VALID_UUID = "12345678-1234-4567-8901-123456789012"
REQUEST_ID_KEY = "llmgate_request_id"


@pytest.fixture(autouse=True)
def _reset_request_sink() -> Any:
    register_request_sink(None)
    yield
    register_request_sink(None)


@pytest.fixture(scope="module")
def policy() -> PiiPolicy:
    return load_policy(POLICY_PATH)


@pytest.fixture(scope="module")
def engine(policy: PiiPolicy) -> PiiEngine:
    return PiiEngine(policy)


@pytest.fixture(scope="module")
def block_dni_engine(policy: PiiPolicy) -> PiiEngine:
    entities = {
        **policy.entities,
        "ES_DNI": EntityPolicy(action="block", score_threshold=0.5, placeholder="<ES_DNI>"),
    }
    return PiiEngine(policy.model_copy(update={"entities": entities}))


def _key_dict(alias: str | None) -> Any:
    return types.SimpleNamespace(key_alias=alias)


def test_register_and_clear_request_sink() -> None:
    assert current_request_sink() is None

    def _sink(event: AuditEvent, request_id: str | None, key_alias: str | None) -> None:
        _ = (event, request_id, key_alias)

    register_request_sink(_sink)
    assert current_request_sink() is _sink

    register_request_sink(None)
    assert current_request_sink() is None


def test_guardrail_calls_both_sinks_on_mask_and_preserves_uuid(engine: PiiEngine) -> None:
    primary_events: list[AuditEvent] = []
    secondary_events: list[tuple[AuditEvent, str | None, str | None]] = []

    register_request_sink(
        lambda event, req_id, alias: secondary_events.append((event, req_id, alias))
    )
    guardrail = LLMGatePiiGuardrail(
        sink=primary_events.append,
        salt=TEST_SALT,
        engine=engine,
    )
    data: dict[str, Any] = {
        "model": "mock-chat",
        "messages": [{"role": "user", "content": f"DNI {DNI}"}],
        "metadata": {REQUEST_ID_KEY: VALID_UUID},
    }
    original = copy.deepcopy(data)

    result = asyncio.run(
        guardrail.async_pre_call_hook(_key_dict("finrag--smoke"), None, data, "acompletion")
    )

    assert data == original
    assert result["metadata"][REQUEST_ID_KEY] == VALID_UUID
    assert len(primary_events) == 1
    assert primary_events[0].action == "mask"
    assert len(secondary_events) == 1
    ev, req_id, alias = secondary_events[0]
    assert ev == primary_events[0]
    assert req_id == VALID_UUID
    assert alias == "finrag--smoke"


def test_guardrail_calls_both_sinks_on_block_and_reject(
    block_dni_engine: PiiEngine,
) -> None:
    primary_events: list[AuditEvent] = []
    secondary_events: list[tuple[AuditEvent, str | None, str | None]] = []

    register_request_sink(
        lambda event, req_id, alias: secondary_events.append((event, req_id, alias))
    )
    guardrail = LLMGatePiiGuardrail(
        sink=primary_events.append,
        salt=TEST_SALT,
        engine=block_dni_engine,
    )
    blocked_data: dict[str, Any] = {
        "model": "mock-chat",
        "messages": [{"role": "user", "content": f"DNI {DNI}"}],
        "metadata": {REQUEST_ID_KEY: VALID_UUID},
    }
    with pytest.raises(PiiBlockedError):
        asyncio.run(
            guardrail.async_pre_call_hook(
                _key_dict("campaignpilot--smoke"), None, blocked_data, "acompletion"
            )
        )

    invalid_data: dict[str, Any] = {
        "model": "mock-chat",
        "messages": [{"role": "user", "content": "hola"}],
        "metadata": {REQUEST_ID_KEY: VALID_UUID},
        "extra_body": {"injected": "x"},
    }
    with pytest.raises(PiiBlockedError):
        asyncio.run(
            guardrail.async_pre_call_hook(
                _key_dict("campaignpilot--smoke"), None, invalid_data, "acompletion"
            )
        )

    assert len(primary_events) == 2
    assert [e.action for e in primary_events] == ["block", "reject"]
    assert len(secondary_events) == 2
    assert [(e.action, rid, alias) for e, rid, alias in secondary_events] == [
        ("block", VALID_UUID, "campaignpilot--smoke"),
        ("reject", VALID_UUID, "campaignpilot--smoke"),
    ]


def test_guardrail_ignores_secondary_sink_failure(engine: PiiEngine) -> None:
    primary_events: list[AuditEvent] = []

    def _boom(event: AuditEvent, request_id: str | None, key_alias: str | None) -> None:
        _ = (event, request_id, key_alias)
        raise RuntimeError("sink roto")

    register_request_sink(_boom)
    guardrail = LLMGatePiiGuardrail(
        sink=primary_events.append,
        salt=TEST_SALT,
        engine=engine,
    )
    data: dict[str, Any] = {
        "model": "mock-chat",
        "messages": [{"role": "user", "content": f"DNI {DNI}"}],
        "metadata": {REQUEST_ID_KEY: VALID_UUID},
    }

    result = asyncio.run(
        guardrail.async_pre_call_hook(_key_dict("finrag--smoke"), None, data, "acompletion")
    )

    assert result["messages"][0]["content"] == "DNI <ES_DNI>"
    assert result["metadata"][REQUEST_ID_KEY] == VALID_UUID
    assert len(primary_events) == 1


def test_guardrail_without_request_sink_behaves_normally(engine: PiiEngine) -> None:
    primary_events: list[AuditEvent] = []
    guardrail = LLMGatePiiGuardrail(
        sink=primary_events.append,
        salt=TEST_SALT,
        engine=engine,
    )
    data: dict[str, Any] = {
        "model": "mock-chat",
        "messages": [{"role": "user", "content": f"DNI {DNI}"}],
    }

    result = asyncio.run(
        guardrail.async_pre_call_hook(_key_dict("finrag"), None, data, "completion")
    )

    assert result["messages"][0]["content"] == "DNI <ES_DNI>"
    assert len(primary_events) == 1
    assert primary_events[0].action == "mask"


def test_guardrail_sets_aside_only_valid_uuid_not_arbitrary_text(engine: PiiEngine) -> None:
    secondary_events: list[tuple[AuditEvent, str | None, str | None]] = []
    register_request_sink(
        lambda event, req_id, alias: secondary_events.append((event, req_id, alias))
    )
    guardrail = LLMGatePiiGuardrail(
        sink=lambda _ev: None,
        salt=TEST_SALT,
        engine=engine,
    )
    data: dict[str, Any] = {
        "model": "mock-chat",
        "messages": [{"role": "user", "content": "hola"}],
        "metadata": {REQUEST_ID_KEY: f"no-es-uuid {DNI}"},
    }
    original = copy.deepcopy(data)

    result = asyncio.run(
        guardrail.async_pre_call_hook(_key_dict("finrag--smoke"), None, data, "acompletion")
    )

    assert data == original
    assert result["metadata"][REQUEST_ID_KEY] == "no-es-uuid <ES_DNI>"
    assert len(secondary_events) == 1
    assert secondary_events[0][0].counts == {"ES_DNI": 1}
    assert secondary_events[0][1] is None


def test_redact_request_does_not_skip_invalid_uuid_in_metadata(engine: PiiEngine) -> None:
    data: dict[str, Any] = {
        "model": "mock-chat",
        "messages": [{"role": "user", "content": "hola"}],
        "metadata": {REQUEST_ID_KEY: f"dni {DNI}"},
    }

    outcome = redact_request(data, "acompletion", engine, TEST_SALT)

    assert outcome.data["metadata"][REQUEST_ID_KEY] == "dni <ES_DNI>"
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


def test_request_id_does_not_cause_double_count_with_requester_metadata(
    engine: PiiEngine,
) -> None:
    """El proxy copia los metadatos del cliente: nuestro id no debe hacer que difieran."""
    events: list[AuditEvent] = []
    guardrail = LLMGatePiiGuardrail(sink=events.append, salt=TEST_SALT, engine=engine)
    data: dict[str, Any] = {
        "model": "mock-chat",
        "messages": [{"role": "user", "content": "hola"}],
        "metadata": {
            "nota": DNI,
            "requester_metadata": {"nota": DNI},
            REQUEST_ID_KEY: VALID_UUID,
        },
    }

    result = asyncio.run(
        guardrail.async_pre_call_hook(_key_dict("finrag"), None, data, "acompletion")
    )

    assert [event.counts for event in events] == [{"ES_DNI": 1}]
    assert result["metadata"][REQUEST_ID_KEY] == VALID_UUID
    assert result["metadata"]["requester_metadata"] == {"nota": "<ES_DNI>"}
