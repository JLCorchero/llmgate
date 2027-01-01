"""Tests del guardrail LiteLLM y núcleo puro de enmascaramiento (ADR-002, CA5.1-CA5.4).

Fase 1 · T5 · ETAPA 1 · ROJO: los stubs de `guardrail.py` devuelven neutros.
"""

import asyncio
import copy
import json
import logging
import threading
import types
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import pytest
import yaml
from litellm.integrations.custom_guardrail import CustomGuardrail

from llmgate.pii.audit import SALT_ENV_VAR, AuditEvent, MissingSaltError, hash_value
from llmgate.pii.engine import EntityPolicy, PiiEngine, PiiPolicy, load_policy
from llmgate.pii.guardrail import (
    BLOCK_ERROR_CODE,
    SUPPORTED_CALL_TYPES,
    UNSUPPORTED_ERROR_CODE,
    LLMGatePiiGuardrail,
    PiiBlockedError,
    redact_request,
)

ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT / "policies" / "pii.yaml"

TEST_SALT = "unit-test-salt-value"
DNI = "12345678Z"
IBAN = "ES9121000418450200051332"
EMAIL = "cliente.1234@example.com"
PHONE = "+34 612 345 678"


def _with_entity_action(
    policy: PiiPolicy,
    entity: str,
    action: Literal["mask", "block"],
) -> PiiPolicy:
    """Copia la política cambiando solo la acción de una entidad."""
    entities = {
        **policy.entities,
        entity: EntityPolicy(action=action, score_threshold=0.5, placeholder=f"<{entity}>"),
    }
    return policy.model_copy(update={"entities": entities})


@pytest.fixture(scope="module")
def policy() -> PiiPolicy:
    return load_policy(POLICY_PATH)


@pytest.fixture(scope="module")
def engine(policy: PiiPolicy) -> PiiEngine:
    """Motor único del módulo para evitar reconstruir Presidio en cada test."""
    return PiiEngine(policy)


@pytest.fixture(scope="module")
def block_iban_engine(policy: PiiPolicy) -> PiiEngine:
    """Motor con `ES_IBAN` configurado en modo `block`."""
    return PiiEngine(_with_entity_action(policy, "ES_IBAN", "block"))


# ---------------------------------------------------------------------------
# CA5.1 · Cobertura de enmascaramiento (mask)
# ---------------------------------------------------------------------------


def test_redact_request_masks_message_content_str_and_preserves_input(
    engine: PiiEngine,
) -> None:
    request = {
        "model": "gpt-4o-mini",
        "temperature": 0.0,
        "messages": [{"role": "user", "content": f"Mi DNI es {DNI}"}],
    }
    original = copy.deepcopy(request)

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["messages"][0]["content"] == "Mi DNI es <ES_DNI>"
    assert outcome.data["model"] == "gpt-4o-mini"
    assert outcome.data["temperature"] == 0.0
    assert request == original
    assert outcome.event is not None
    assert outcome.event.action == "mask"
    assert outcome.event.counts == {"ES_DNI": 1}


def test_redact_request_masks_text_parts_in_multimodal_content(
    engine: PiiEngine,
) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": f"Llama al {PHONE}"},
                    {"type": "text", "text": "Gracias"},
                ],
            }
        ],
    }

    outcome = redact_request(request, "acompletion", engine, TEST_SALT)
    parts = outcome.data["messages"][0]["content"]

    assert parts == [
        {"type": "text", "text": "Llama al <ES_PHONE>"},
        {"type": "text", "text": "Gracias"},
    ]


def test_redact_request_masks_tool_calls_arguments_as_valid_json(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "lookup_client",
                            "arguments": json.dumps({"dni": DNI, "email": EMAIL}),
                        },
                    }
                ],
            }
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)
    raw_args = outcome.data["messages"][0]["tool_calls"][0]["function"]["arguments"]
    parsed_args = json.loads(raw_args)

    assert outcome.data["messages"][0]["content"] is None
    assert parsed_args == {"dni": "<ES_DNI>", "email": "<EMAIL_ADDRESS>"}


def test_redact_request_masks_tool_role_message_content(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "tool", "tool_call_id": "call_1", "content": f"Email: {EMAIL}"}],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["messages"][0]["content"] == "Email: <EMAIL_ADDRESS>"


@pytest.mark.parametrize(
    ("raw_input", "expected_input"),
    [
        (f"Titular {DNI}", "Titular <ES_DNI>"),
        ([f"DNI {DNI}", f"Correo {EMAIL}"], ["DNI <ES_DNI>", "Correo <EMAIL_ADDRESS>"]),
    ],
    ids=["str_input", "list_str_input"],
)
def test_redact_request_masks_embeddings_input(
    engine: PiiEngine,
    raw_input: str | list[str],
    expected_input: str | list[str],
) -> None:
    request = {"model": "text-embedding-3-small", "input": raw_input}

    outcome = redact_request(request, "embedding", engine, TEST_SALT)

    assert outcome.data["input"] == expected_input
    assert outcome.event is not None


def test_redact_request_preserves_response_format_tools_and_tool_choice(
    engine: PiiEngine,
) -> None:
    response_format = {
        "type": "json_schema",
        "json_schema": {"name": "out", "schema": {"type": "object"}},
    }
    tools = [
        {
            "type": "function",
            "function": {"name": "get_account", "parameters": {"type": "object"}},
        }
    ]
    tool_choice = {"type": "function", "function": {"name": "get_account"}}
    request: dict[str, Any] = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"Mi DNI es {DNI}"}],
        "response_format": response_format,
        "tools": tools,
        "tool_choice": tool_choice,
        "parallel_tool_calls": True,
    }

    outcome = redact_request(request, "acompletion", engine, TEST_SALT)

    assert outcome.data["response_format"] == response_format
    assert outcome.data["tools"] == tools
    assert outcome.data["tool_choice"] == tool_choice
    assert outcome.data["parallel_tool_calls"] is True


def test_redact_request_without_pii_returns_no_event(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": "Consulta general sin datos personales."}],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data == request
    assert outcome.event is None


def test_redact_request_with_none_content_does_not_fail(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "assistant", "content": None}],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data == request
    assert outcome.event is None


# ---------------------------------------------------------------------------
# CA5.2 · Block y tipos de llamada no soportados
# ---------------------------------------------------------------------------


def test_redact_request_blocks_iban_without_leaking_value(
    block_iban_engine: PiiEngine,
) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"Cuenta: {IBAN}"}],
    }

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", block_iban_engine, TEST_SALT)

    err = exc_info.value
    assert err.code == BLOCK_ERROR_CODE
    assert err.status_code == 400
    assert err.entities == ("ES_IBAN",)
    assert IBAN not in str(err)
    assert IBAN not in repr(err)
    assert all(IBAN not in str(arg) for arg in err.args)


def test_redact_request_block_prevails_over_mask_across_messages(
    block_iban_engine: PiiEngine,
) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {"role": "user", "content": f"DNI: {DNI}"},
            {"role": "user", "content": f"IBAN: {IBAN}"},
        ],
    }

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "acompletion", block_iban_engine, TEST_SALT)

    assert exc_info.value.code == BLOCK_ERROR_CODE
    assert exc_info.value.status_code == 400
    assert "ES_IBAN" in exc_info.value.entities


@pytest.mark.parametrize(
    "call_type",
    ["image_generation", "aresponses", "anthropic_messages", "text_completion", "atext_completion"],
)
def test_redact_request_rejects_unsupported_call_type(
    engine: PiiEngine,
    call_type: str,
) -> None:
    assert call_type not in SUPPORTED_CALL_TYPES
    request = {"model": "gpt-4o-mini", "input": "Texto sin PII"}

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, call_type, engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert exc_info.value.status_code == 400


@pytest.mark.parametrize("call_type", ["embedding", "aembedding"])
def test_redact_request_rejects_non_string_embedding_input(
    engine: PiiEngine,
    call_type: str,
) -> None:
    request = {"model": "text-embedding-3-small", "input": [101, 202, 303]}

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, call_type, engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert exc_info.value.status_code == 400


# ---------------------------------------------------------------------------
# CA5.3 · Auditoría en redact_request y sal obligatoria en el guardrail
# ---------------------------------------------------------------------------


def test_redact_request_audit_event_records_counts_and_ordered_hashes(
    engine: PiiEngine,
) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"DNI {DNI} y correo {EMAIL}"}],
    }

    outcome = redact_request(request, "acompletion", engine, TEST_SALT)

    assert outcome.event is not None
    assert outcome.event.call_type == "acompletion"
    assert outcome.event.action == "mask"
    assert outcome.event.counts == {"ES_DNI": 1, "EMAIL_ADDRESS": 1}
    assert outcome.event.value_hashes == (
        hash_value(DNI, TEST_SALT),
        hash_value(EMAIL, TEST_SALT),
    )


def test_guardrail_requires_salt_on_init(
    engine: PiiEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SALT_ENV_VAR, raising=False)
    with pytest.raises(MissingSaltError):
        LLMGatePiiGuardrail(engine=engine, sink=lambda _event: None, salt=None)

    with pytest.raises(MissingSaltError):
        LLMGatePiiGuardrail(engine=engine, sink=lambda _event: None, salt="")


# ---------------------------------------------------------------------------
# CA5.4 · Adaptador LLMGatePiiGuardrail
# ---------------------------------------------------------------------------


def test_guardrail_defaults_and_inheritance(engine: PiiEngine) -> None:
    events: list[AuditEvent] = []
    guardrail = LLMGatePiiGuardrail(engine=engine, sink=events.append, salt=TEST_SALT)

    assert isinstance(guardrail, CustomGuardrail)
    assert guardrail.default_on is True
    assert guardrail.event_hook == "pre_call"


def test_guardrail_async_pre_call_hook_masks_and_emits_one_event(
    engine: PiiEngine,
) -> None:
    events: list[AuditEvent] = []
    guardrail = LLMGatePiiGuardrail(engine=engine, sink=events.append, salt=TEST_SALT)
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"Mi DNI es {DNI}"}],
    }

    result = asyncio.run(guardrail.async_pre_call_hook(None, None, request, "acompletion"))

    assert result["messages"][0]["content"] == "Mi DNI es <ES_DNI>"
    assert len(events) == 1
    assert events[0].action == "mask"
    assert events[0].counts == {"ES_DNI": 1}


def test_guardrail_async_pre_call_hook_audits_before_blocking(
    block_iban_engine: PiiEngine,
) -> None:
    events: list[AuditEvent] = []
    guardrail = LLMGatePiiGuardrail(
        engine=block_iban_engine,
        sink=events.append,
        salt=TEST_SALT,
    )
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"IBAN {IBAN}"}],
    }

    with pytest.raises(PiiBlockedError) as exc_info:
        asyncio.run(guardrail.async_pre_call_hook(None, None, request, "acompletion"))

    assert exc_info.value.code == BLOCK_ERROR_CODE
    assert len(events) == 1
    assert events[0].action == "block"
    assert events[0].counts == {"ES_IBAN": 1}
    assert events[0].value_hashes == (hash_value(IBAN, TEST_SALT),)


def test_guardrail_async_pre_call_hook_without_pii_emits_zero_events(
    engine: PiiEngine,
) -> None:
    events: list[AuditEvent] = []
    guardrail = LLMGatePiiGuardrail(engine=engine, sink=events.append, salt=TEST_SALT)
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": "Pregunta sin PII."}],
    }

    result = asyncio.run(guardrail.async_pre_call_hook(None, None, request, "acompletion"))

    assert result == request
    assert events == []


def test_guardrail_never_logs_original_pii(
    engine: PiiEngine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    guardrail = LLMGatePiiGuardrail(engine=engine, salt=TEST_SALT)
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"Mi DNI es {DNI}"}],
    }

    with caplog.at_level(logging.DEBUG):
        result = asyncio.run(guardrail.async_pre_call_hook(None, None, request, "acompletion"))

    assert result["messages"][0]["content"] == "Mi DNI es <ES_DNI>"
    assert DNI not in caplog.text
    # Sin sink inyectado, el evento va al logger JSON de auditoría.
    audit_records = [r for r in caplog.records if r.name == "llmgate.pii.audit"]
    assert len(audit_records) == 1
    assert json.loads(audit_records[0].getMessage())["counts"] == {"ES_DNI": 1}


def test_redact_request_masks_every_message_not_only_the_last(engine: PiiEngine) -> None:
    """El historial completo sale hacia el proveedor: system, user y assistant previos."""
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {"role": "system", "content": f"Cliente con DNI {DNI}."},
            {"role": "user", "content": f"Mi correo es {EMAIL}"},
            {"role": "assistant", "content": f"Anotado {EMAIL}."},
            {"role": "user", "content": "Gracias."},
        ],
    }

    outcome = redact_request(request, "acompletion", engine, TEST_SALT)

    assert [m["content"] for m in outcome.data["messages"]] == [
        "Cliente con DNI <ES_DNI>.",
        "Mi correo es <EMAIL_ADDRESS>",
        "Anotado <EMAIL_ADDRESS>.",
        "Gracias.",
    ]
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1, "EMAIL_ADDRESS": 2}


@pytest.mark.parametrize(
    "part",
    [
        {"type": "file", "file": {"file_data": "data:application/pdf;base64,QUJD"}},
        {"type": "input_audio", "input_audio": {"data": "QUJD", "format": "wav"}},
        {"type": "input_text", "text": f"DNI {DNI}"},
        "texto suelto sin tipo",
    ],
    ids=["file", "input_audio", "unknown_type", "non_dict"],
)
def test_redact_request_rejects_content_parts_it_cannot_scan(engine: PiiEngine, part: Any) -> None:
    """Fail-closed: solo pasan partes `text`; `image_url` se rechaza desde la ronda 3."""
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": [{"type": "text", "text": "Hola"}, part]}],
    }

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "acompletion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert DNI not in str(exc_info.value)


def test_guardrail_reads_policy_from_env_var(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CA6.4: sin `policy_path`, usa `LLMGATE_PII_POLICY` si está definida en el entorno."""
    policy_copy = tmp_path / "pii.yaml"
    raw_policy = yaml.safe_load(POLICY_PATH.read_text(encoding="utf-8"))
    raw_policy["entities"]["ES_DNI"]["action"] = "block"
    policy_copy.write_text(yaml.safe_dump(raw_policy), encoding="utf-8")

    monkeypatch.setenv("LLMGATE_PII_POLICY", str(policy_copy))
    guardrail = LLMGatePiiGuardrail(sink=lambda _event: None, salt=TEST_SALT)
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"Mi DNI es {DNI}"}],
    }

    with pytest.raises(PiiBlockedError) as exc_info:
        asyncio.run(guardrail.async_pre_call_hook(None, None, request, "acompletion"))

    assert exc_info.value.code == BLOCK_ERROR_CODE
    assert exc_info.value.entities == ("ES_DNI",)


def test_explicit_policy_path_takes_precedence_over_env_var(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Con `policy_path` explícito se ignora `LLMGATE_PII_POLICY` (el DNI se enmascara)."""
    policy_copy = tmp_path / "pii.yaml"
    raw_policy = yaml.safe_load(POLICY_PATH.read_text(encoding="utf-8"))
    raw_policy["entities"]["ES_DNI"]["action"] = "block"
    policy_copy.write_text(yaml.safe_dump(raw_policy), encoding="utf-8")
    monkeypatch.setenv("LLMGATE_PII_POLICY", str(policy_copy))

    guardrail = LLMGatePiiGuardrail(
        policy_path=POLICY_PATH, sink=lambda _event: None, salt=TEST_SALT
    )
    request = {"model": "m", "messages": [{"role": "user", "content": f"Mi DNI es {DNI}"}]}

    result = asyncio.run(guardrail.async_pre_call_hook(None, None, request, "acompletion"))

    assert result["messages"][0]["content"] == "Mi DNI es <ES_DNI>"


# ---------------------------------------------------------------------------
# Ronda 2 · Lista blanca (fail-closed) y cobertura ampliada
# ---------------------------------------------------------------------------


def test_redact_request_masks_legacy_function_call_arguments(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "function_call": {
                    "name": "lookup_client",
                    "arguments": json.dumps({"dni": DNI, "email": EMAIL}),
                },
            },
            {
                "role": "assistant",
                "content": None,
                "function_call": {
                    "name": "raw_call",
                    "arguments": f"texto no json {DNI}",
                },
            },
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    first_fc = outcome.data["messages"][0]["function_call"]
    assert first_fc["name"] == "lookup_client"
    assert json.loads(first_fc["arguments"]) == {"dni": "<ES_DNI>", "email": "<EMAIL_ADDRESS>"}
    assert outcome.data["messages"][1]["function_call"]["arguments"] == "texto no json <ES_DNI>"


def test_redact_request_masks_message_name_and_refusal(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {"role": "user", "name": f"Usuario {DNI}", "content": "Hola"},
            {"role": "assistant", "content": None, "refusal": f"No puedo contactar a {EMAIL}"},
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["messages"][0]["name"] == "Usuario <ES_DNI>"
    assert outcome.data["messages"][1]["refusal"] == "No puedo contactar a <EMAIL_ADDRESS>"
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1, "EMAIL_ADDRESS": 1}


def test_redact_request_masks_json_keys_and_values_in_tool_arguments(
    engine: PiiEngine,
) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "fn_name",
                            "arguments": json.dumps({DNI: "ok", "nested": [{EMAIL: "v"}]}),
                        },
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call_1", "content": "ok"},
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    raw_args = outcome.data["messages"][0]["tool_calls"][0]["function"]["arguments"]
    assert json.loads(raw_args) == {"<ES_DNI>": "ok", "nested": [{"<EMAIL_ADDRESS>": "v"}]}


@pytest.mark.parametrize(
    ("call_type", "request_data"),
    [
        ("completion", {"model": "m", "messages": [{"role": "user", "content": "Hola"}]}),
        ("embedding", {"model": "m", "input": "Hola"}),
    ],
    ids=["chat", "embedding"],
)
def test_redact_request_masks_top_level_user(
    engine: PiiEngine,
    call_type: str,
    request_data: dict[str, Any],
) -> None:
    request = {**request_data, "user": f"cliente {DNI}"}

    outcome = redact_request(request, call_type, engine, TEST_SALT)

    assert outcome.data["user"] == "cliente <ES_DNI>"
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


@pytest.mark.parametrize(
    ("call_type", "base_request", "bad_user"),
    [
        ("completion", {"model": "m", "messages": [{"role": "user", "content": "Hola"}]}, 123),
        ("embedding", {"model": "m", "input": "Hola"}, ["u1"]),
    ],
    ids=["chat_int", "embedding_list"],
)
def test_redact_request_rejects_non_str_top_level_user(
    engine: PiiEngine,
    call_type: str,
    base_request: dict[str, Any],
    bad_user: Any,
) -> None:
    request = {**base_request, "user": bad_user}

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, call_type, engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


@pytest.mark.parametrize(
    "request_data",
    [
        {"model": "m"},
        {"model": "m", "messages": "no_es_lista"},
        {"model": "m", "messages": ["no_es_dict"]},
        {"model": "m", "messages": [{"role": "user", "content": "Hola", "extra": DNI}]},
        {"model": "m", "messages": [{"role": "moderator", "content": "Hola"}]},
        {"model": "m", "messages": [{"role": "user", "content": 123}]},
        {"model": "m", "messages": [{"role": "assistant", "content": None, "tool_calls": "bad"}]},
        {"model": "m", "messages": [{"role": "assistant", "content": None, "tool_calls": ["x"]}]},
        {
            "model": "m",
            "messages": [
                {"role": "user", "content": [{"type": "text", "text": "Hola", "extra": DNI}]}
            ],
        },
        {
            "model": "m",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": "https://example.invalid/a.png"},
                            "extra": DNI,
                        }
                    ],
                }
            ],
        },
    ],
    ids=[
        "missing_messages",
        "messages_not_list",
        "message_not_dict",
        "unknown_message_key",
        "invalid_role",
        "invalid_content_type",
        "tool_calls_not_list",
        "tool_call_not_dict",
        "text_part_extra_key",
        "image_part_extra_key",
    ],
)
def test_redact_request_rejects_invalid_message_structure(
    engine: PiiEngine,
    request_data: dict[str, Any],
) -> None:
    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request_data, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


def test_redact_request_allows_valid_name_and_cache_control_without_pii(
    engine: PiiEngine,
) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "user",
                "name": "alice_1",
                "content": [
                    {
                        "type": "text",
                        "text": "Hola",
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
            }
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data == request
    assert outcome.event is None


@pytest.mark.parametrize(
    "message",
    [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "f", "arguments": {"dni": DNI}},
                }
            ],
        },
        {
            "role": "assistant",
            "content": None,
            "function_call": {"name": "f", "arguments": {"dni": DNI}},
        },
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "f", "arguments": "{}", "note": DNI},
                }
            ],
        },
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": 123, "arguments": "{}"},
                }
            ],
        },
        {
            "role": "assistant",
            "content": None,
            "function_call": {"name": 123, "arguments": "{}"},
        },
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "f", "arguments": "{}"},
                    "extra": DNI,
                }
            ],
        },
    ],
    ids=[
        "tool_call_arguments_dict",
        "function_call_arguments_dict",
        "tool_call_function_extra_key",
        "tool_call_function_name_not_str",
        "function_call_name_not_str",
        "tool_call_extra_key",
    ],
)
def test_redact_request_rejects_invalid_tool_call_and_function_call(
    engine: PiiEngine,
    message: dict[str, Any],
) -> None:
    request = {"model": "gpt-4o-mini", "messages": [message]}

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


# ---------------------------------------------------------------------------
# Revisión de los tests (ronda 2): identificadores y URL de imagen
# ---------------------------------------------------------------------------


def test_tool_call_ids_are_scanned(engine: PiiEngine) -> None:
    """`tool_call_id` y `tool_calls[].id` los fija el cliente: también pueden llevar PII."""
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": f"call-{DNI}", "type": "function", "function": {"name": "f"}}
                ],
            },
            {"role": "tool", "tool_call_id": f"call-{DNI}", "content": "ok"},
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert DNI not in json.dumps(outcome.data)
    assert outcome.data["messages"][1]["tool_call_id"] == "call-<ES_DNI>"


@pytest.mark.parametrize(
    "url",
    [f"https://example.com/{DNI}.png", "data:image/png;base64,iVBORw0KGgo12345678ZAAAA"],
    ids=["http_url", "data_url"],
)
def test_image_url_parts_are_rejected(engine: PiiEngine, url: str) -> None:
    """Ronda 3: `image_url` se rechaza en v1 (decisión del usuario, contrato §3)."""
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Mira"},
                    {"type": "image_url", "image_url": {"url": url}},
                ],
            }
        ],
    }

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert DNI not in str(exc_info.value)


@pytest.mark.parametrize(
    "bad_message",
    [
        {"role": "tool", "tool_call_id": 123, "content": "ok"},
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": 1}}]},
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x", "n": DNI}}]},
        {"role": "user", "content": [{"type": "image_url", "image_url": f"https://x/{DNI}"}]},
    ],
    ids=["tool_call_id_not_str", "url_not_str", "image_url_extra_key", "image_url_not_object"],
)
def test_malformed_ids_and_image_urls_are_rejected(engine: PiiEngine, bad_message: dict) -> None:
    request = {"model": "gpt-4o-mini", "messages": [bad_message]}

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


# ---------------------------------------------------------------------------
# Ronda 3 · Contrato del guardrail (§0 sin deepcopy, §1 prefiltro, §3 mensajes)
# ---------------------------------------------------------------------------


class _NotCopyable:
    """Objeto con un lock: `copy.deepcopy` falla, como los objetos internos de LiteLLM."""

    def __init__(self) -> None:
        self.lock = threading.Lock()


class _SpyEngine:
    """Envoltorio de `PiiEngine` que registra cada texto que se analiza."""

    def __init__(self, inner: PiiEngine) -> None:
        self._inner = inner
        self.policy = inner.policy
        self.analyzed: list[str] = []

    def candidates(self, text: str) -> list[Any]:
        self.analyzed.append(text)
        return self._inner.candidates(text)

    def audited_spans(self, candidates: list[Any]) -> list[Any]:
        return self._inner.audited_spans(candidates)

    def blocks(self, entity: str) -> bool:
        return self._inner.blocks(entity)

    def apply_policy(self, text: str, spans: list[Any]) -> Any:
        return self._inner.apply_policy(text, spans)


def test_redact_request_does_not_copy_proxy_internal_keys(engine: PiiEngine) -> None:
    logging_obj = _NotCopyable()
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"Mi DNI es {DNI}"}],
        "litellm_logging_obj": logging_obj,
    }

    outcome = redact_request(request, "acompletion", engine, TEST_SALT)

    assert outcome.data["litellm_logging_obj"] is request["litellm_logging_obj"]
    assert outcome.data["messages"][0]["content"] == "Mi DNI es <ES_DNI>"
    assert request["messages"][0]["content"] == f"Mi DNI es {DNI}"


@pytest.mark.parametrize("text", ["hola", "function", "12345", "123456"])
def test_prefilter_skips_presidio_for_texts_that_cannot_contain_pii(
    engine: PiiEngine,
    text: str,
) -> None:
    """Menos de 6 caracteres, o sin `@` y con menos de 7 dígitos: no llega a Presidio."""
    spy = _SpyEngine(engine)
    request = {"model": "gpt-4o-mini", "messages": [{"role": "user", "content": text}]}

    outcome = redact_request(request, "completion", spy, TEST_SALT)  # type: ignore[arg-type]

    assert spy.analyzed == []
    assert outcome.data == request
    assert outcome.event is None


@pytest.mark.parametrize("text", ["1234567", "a@b.es", f"DNI {DNI}"])
def test_prefilter_lets_candidate_texts_reach_presidio(engine: PiiEngine, text: str) -> None:
    """Control positivo del espía: los textos en el límite sí se analizan."""
    spy = _SpyEngine(engine)
    request = {"model": "gpt-4o-mini", "messages": [{"role": "user", "content": text}]}

    redact_request(request, "completion", spy, TEST_SALT)  # type: ignore[arg-type]

    assert spy.analyzed == [text]


@pytest.mark.parametrize(
    ("example", "entity"),
    [
        (DNI, "ES_DNI"),
        ("X1234567L", "ES_NIE"),
        (IBAN, "ES_IBAN"),
        ("B12345674", "ES_CIF"),
        (PHONE, "ES_PHONE"),
        (EMAIL, "EMAIL_ADDRESS"),
    ],
    ids=["ES_DNI", "ES_NIE", "ES_IBAN", "ES_CIF", "ES_PHONE", "EMAIL_ADDRESS"],
)
def test_prefilter_keeps_every_positive_example_detectable(
    engine: PiiEngine,
    example: str,
    entity: str,
) -> None:
    spy = _SpyEngine(engine)
    request = {"model": "gpt-4o-mini", "messages": [{"role": "user", "content": example}]}

    outcome = redact_request(request, "completion", spy, TEST_SALT)  # type: ignore[arg-type]

    assert spy.analyzed == [example]
    assert outcome.event is not None
    assert outcome.event.counts == {entity: 1}


@pytest.mark.parametrize(
    "cache_control",
    [
        None,
        {"type": "ephemeral"},
        {"type": "ephemeral", "ttl": "5m"},
        {"type": "ephemeral", "ttl": "1h"},
    ],
    ids=["none", "ephemeral", "ttl_5m", "ttl_1h"],
)
def test_cache_control_valid_shapes_pass_intact(engine: PiiEngine, cache_control: Any) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "user",
                "content": [{"type": "text", "text": "Hola", "cache_control": cache_control}],
            }
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data == request
    assert outcome.event is None


@pytest.mark.parametrize(
    "cache_control",
    [
        {"type": "ephemeral", "extra": DNI},
        {"type": "persistent"},
        "ephemeral",
        {"type": "ephemeral", "ttl": "10m"},
        {"type": "ephemeral", "ttl": 300},
        {"type": "ephemeral", "ttl": ["5m"]},
    ],
    ids=["extra_key_pii", "other_type", "string", "ttl_out_of_set", "ttl_int", "ttl_list"],
)
def test_cache_control_other_shapes_are_rejected(engine: PiiEngine, cache_control: Any) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "user",
                "content": [{"type": "text", "text": "Hola", "cache_control": cache_control}],
            }
        ],
    }

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert DNI not in str(exc_info.value)


@pytest.mark.parametrize(
    "tool_type", ["custom", 1, DNI, None], ids=["custom", "int", "pii", "none"]
)
def test_tool_call_type_must_be_function(engine: PiiEngine, tool_type: Any) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": tool_type,
                        "function": {"name": "f", "arguments": "{}"},
                    }
                ],
            }
        ],
    }

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert DNI not in str(exc_info.value)


def test_tool_call_and_function_call_names_are_scanned(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": DNI, "arguments": "{}"},
                    }
                ],
            },
            {
                "role": "assistant",
                "content": None,
                "function_call": {"name": DNI, "arguments": "{}"},
            },
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["messages"][0]["tool_calls"][0]["function"]["name"] == "<ES_DNI>"
    assert outcome.data["messages"][1]["function_call"]["name"] == "<ES_DNI>"
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 2}


@pytest.mark.parametrize(
    "message",
    [
        {"role": "assistant", "content": None, "function_call": {"arguments": "{}"}},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "call_1", "type": "function", "function": {"arguments": "{}"}}],
        },
    ],
    ids=["function_call_without_name", "tool_call_function_without_name"],
)
def test_function_objects_require_str_name(engine: PiiEngine, message: dict[str, Any]) -> None:
    request = {"model": "gpt-4o-mini", "messages": [message]}

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


@pytest.mark.parametrize(
    ("depth", "should_pass"),
    [(32, True), (33, False), (40, False)],
    ids=["depth_32_ok", "depth_33_rejected", "depth_40_rejected"],
)
def test_arguments_json_depth_is_limited_to_32(
    engine: PiiEngine,
    depth: int,
    should_pass: bool,
) -> None:
    nested: Any = "x"
    for _ in range(depth):
        nested = [nested]
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "f", "arguments": json.dumps(nested)},
                    }
                ],
            }
        ],
    }

    if should_pass:
        outcome = redact_request(request, "completion", engine, TEST_SALT)
        assert outcome.data == request
    else:
        with pytest.raises(PiiBlockedError) as exc_info:
            redact_request(request, "completion", engine, TEST_SALT)
        assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


# ---------------------------------------------------------------------------
# Ronda 3 · §2 Nivel superior de `data` y `metadata` (contrato v3)
# ---------------------------------------------------------------------------

CHAT_MESSAGES = [{"role": "user", "content": "Consulta general sin datos personales."}]


def _chat(**fields: Any) -> dict[str, Any]:
    return {"model": "gpt-4o-mini", "messages": CHAT_MESSAGES, **fields}


def _json_fields(description: str) -> dict[str, Any]:
    """Campos JSON de chat con `description` en niveles anidados."""
    return {
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "get_account",
                    "description": description,
                    "parameters": {"type": "object"},
                },
            }
        ],
        "tool_choice": {
            "type": "function",
            "function": {"name": "get_account", "description": description},
        },
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "out",
                "description": description,
                "schema": {"type": "object"},
            },
        },
    }


@pytest.mark.parametrize(
    "stop",
    [f"Fin {DNI}", [f"Fin {DNI}", "."]],
    ids=["str", "list"],
)
def test_top_level_stop_is_scanned(engine: PiiEngine, stop: Any) -> None:
    outcome = redact_request(_chat(stop=stop), "completion", engine, TEST_SALT)

    assert DNI not in json.dumps(outcome.data)
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


@pytest.mark.parametrize("stop", [123, [123]], ids=["int", "list_int"])
def test_top_level_stop_rejects_non_string_values(engine: PiiEngine, stop: Any) -> None:
    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(_chat(stop=stop), "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


@pytest.mark.parametrize(
    "extra_key",
    [
        "prediction",
        "extra_body",
        "functions",
        "function_call",
        "system",
        "prompt",
        "litellm_system_prompt",
        "user_continue_message",
        "extra_headers",
        "extra_query",
        "headers",
        "organization",
        "litellm_metadata",
        "extra_flag",
    ],
)
def test_unsupported_top_level_keys_are_rejected(engine: PiiEngine, extra_key: str) -> None:
    request = _chat(**{extra_key: f"Dato {DNI}"})

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert DNI not in str(exc_info.value)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("temperature", "12345678Z"),
        ("max_tokens", True),
        ("stream", "x"),
        ("logit_bias", {"12345678Z": 1}),
        ("stream_options", {"include_usage": True, "x": 1}),
        ("reasoning_effort", "turbo"),
    ],
    ids=[
        "temperature_str",
        "max_tokens_bool",
        "stream_str",
        "logit_bias_key",
        "stream_options_extra_key",
        "reasoning_effort_enum",
    ],
)
def test_chat_scalar_traps_are_rejected(engine: PiiEngine, key: str, value: Any) -> None:
    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(_chat(**{key: value}), "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert DNI not in str(exc_info.value)


def test_valid_chat_scalars_pass_intact(engine: PiiEngine) -> None:
    request = _chat(
        temperature=0.7,
        top_p=1,
        presence_penalty=0.0,
        frequency_penalty=-0.5,
        max_tokens=256,
        max_completion_tokens=512,
        n=1,
        seed=7,
        top_logprobs=3,
        stream=True,
        logprobs=True,
        parallel_tool_calls=False,
        store=False,
        stream_options={"include_usage": True},
        logit_bias={"50256": -100},
        reasoning_effort="low",
        service_tier="flex",
        verbosity="high",
        user="cliente-7",
    )

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data == request
    assert outcome.event is None


@pytest.mark.parametrize("key", ["tools", "tool_choice", "response_format"])
def test_json_fields_with_pii_in_descriptions_are_masked(engine: PiiEngine, key: str) -> None:
    request = _chat(**{key: _json_fields(f"Cuenta del DNI {DNI}")[key]})

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert DNI not in json.dumps(outcome.data[key])
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


def test_json_fields_without_pii_pass_identical(engine: PiiEngine) -> None:
    fields = _json_fields("Consulta general")
    request = _chat(**fields)

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data == request
    assert outcome.event is None


@pytest.mark.parametrize(
    "metadata",
    [{"note": DNI}, {"user_id": DNI}, {DNI: "v"}],
    ids=["value", "user_id", "key"],
)
def test_client_metadata_keys_and_values_are_masked(engine: PiiEngine, metadata: dict) -> None:
    outcome = redact_request(_chat(metadata=metadata), "completion", engine, TEST_SALT)

    assert DNI not in json.dumps(outcome.data)
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


def test_client_tags_in_metadata_are_scanned(engine: PiiEngine) -> None:
    request = _chat(metadata={"tags": [f"cliente {DNI}", "prod"]})

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["metadata"]["tags"] == ["cliente <ES_DNI>", "prod"]
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


def test_requester_metadata_duplicate_is_not_double_counted(engine: PiiEngine) -> None:
    request = _chat(metadata={"note": DNI, "requester_metadata": {"note": DNI}})

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert DNI not in json.dumps(outcome.data)
    assert outcome.data["metadata"]["note"] == "<ES_DNI>"
    assert outcome.data["metadata"]["requester_metadata"]["note"] == "<ES_DNI>"
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


def test_proxy_metadata_keys_keep_identity_without_counting(engine: PiiEngine) -> None:
    span = _NotCopyable()
    received_at = datetime(2026, 12, 17, 10, 0)
    request = _chat(
        metadata={
            "user_api_key_user_email": "ops@empresa.es",
            "litellm_parent_otel_span": span,
            "litellm_received_at": received_at,
        }
    )

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["metadata"]["litellm_parent_otel_span"] is span
    assert outcome.data["metadata"]["litellm_received_at"] is received_at
    assert outcome.data["metadata"]["user_api_key_user_email"] == "ops@empresa.es"
    assert outcome.event is None


@pytest.mark.parametrize(
    "metadata",
    [["x"], {"requester_metadata": "texto"}, {"tags": "texto"}, {"tags": [123]}],
    ids=["not_dict", "requester_not_dict", "tags_not_list", "tags_non_str"],
)
def test_invalid_metadata_shapes_are_rejected(engine: PiiEngine, metadata: Any) -> None:
    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(_chat(metadata=metadata), "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


@pytest.mark.parametrize(
    "request_data",
    [
        {"model": "m"},
        {"model": "m", "input": None},
        {"model": "m", "input": "Hola", "extra_body": {"x": 1}},
        {"model": "m", "input": "Hola", "messages": [{"role": "user", "content": "Hola"}]},
        {"model": "m", "input": "Hola", "dimensions": True},
    ],
    ids=["no_input", "input_none", "extra_body", "messages", "dimensions_bool"],
)
def test_embedding_contract_rejects_invalid_top_level(
    engine: PiiEngine,
    request_data: dict[str, Any],
) -> None:
    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request_data, "embedding", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


def test_embedding_encoding_format_base64_passes_intact(engine: PiiEngine) -> None:
    request = {"model": "text-embedding-3-small", "input": "Hola", "encoding_format": "base64"}

    outcome = redact_request(request, "embedding", engine, TEST_SALT)

    assert outcome.data == request
    assert outcome.event is None


def test_real_proxy_data_shape_is_handled_without_scanning_internals(engine: PiiEngine) -> None:
    """Simula el `data` que entrega LiteLLM: claves internas con objetos no copiables."""
    logging_obj = _NotCopyable()
    span = _NotCopyable()
    proxy_request = {"url": "/chat/completions", "body": {"messages": [{"content": f"DNI {DNI}"}]}}
    router_override = types.MappingProxyType({"num_retries": 0})
    received_at = datetime(2026, 12, 17, 10, 0)
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"Mi DNI es {DNI}"}],
        "litellm_logging_obj": logging_obj,
        "litellm_call_id": "call-abc-123",
        "proxy_server_request": proxy_request,
        "secret_fields": {"raw_headers": {"authorization": "Bearer x"}},
        "router_settings_override": router_override,
        "_litellm_strip_stream_usage": True,
        "metadata": {
            "user_api_key_user_email": "ops@empresa.es",
            "litellm_parent_otel_span": span,
            "litellm_received_at": received_at,
        },
    }

    outcome = redact_request(request, "acompletion", engine, TEST_SALT)

    assert outcome.data["messages"][0]["content"] == "Mi DNI es <ES_DNI>"
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}
    assert outcome.data["litellm_logging_obj"] is logging_obj
    assert outcome.data["proxy_server_request"] is proxy_request
    assert outcome.data["router_settings_override"] is router_override
    assert outcome.data["_litellm_strip_stream_usage"] is True
    assert outcome.data["litellm_call_id"] == "call-abc-123"
    assert outcome.data["metadata"]["litellm_parent_otel_span"] is span
    assert outcome.data["metadata"]["litellm_received_at"] is received_at
    assert request["messages"][0]["content"] == f"Mi DNI es {DNI}"


@pytest.mark.parametrize("where", ["arguments", "content"])
def test_extreme_nesting_is_rejected_cleanly(engine: PiiEngine, where: str) -> None:
    """Auditoría ronda 3 (P2): anidación extrema → rechazo limpio, nunca `RecursionError`."""
    depth = 20_000
    if where == "arguments":
        raw = "[" * depth + f'"{DNI}"' + "]" * depth
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "f", "arguments": raw}}
            ],
        }
    else:
        nested: Any = DNI
        for _ in range(depth):
            nested = [nested]
        message = {"role": "user", "content": nested}
    request = {"model": "gpt-4o-mini", "messages": [message]}

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


# ---------------------------------------------------------------------------
# Fase 2 · T1a · Seguridad del guardrail
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "metadata",
    [
        {"litellm_nota": DNI},
        {"user_api_key_x": DNI},
        {"_x": DNI},
        {"litellm_x": {DNI: 1}},
    ],
    ids=["litellm_nota", "user_api_key_x", "underscore_x", "nested_key_under_prefix"],
)
def test_metadata_spoofed_proxy_prefixes_are_scanned(
    engine: PiiEngine,
    metadata: dict[str, Any],
) -> None:
    outcome = redact_request(_chat(metadata=metadata), "completion", engine, TEST_SALT)

    assert DNI not in json.dumps(outcome.data)
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


def test_fixed_proxy_metadata_keys_keep_identity_without_scanning(engine: PiiEngine) -> None:
    span = _NotCopyable()
    request = _chat(
        metadata={
            "user_api_key_user_email": EMAIL,
            "litellm_parent_otel_span": span,
        }
    )

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["metadata"]["litellm_parent_otel_span"] is span
    assert outcome.data["metadata"]["user_api_key_user_email"] == EMAIL
    assert outcome.event is None


def test_unknown_metadata_key_with_non_json_value_keeps_identity_and_scans_key(
    engine: PiiEngine,
) -> None:
    opaque = _NotCopyable()
    request = _chat(metadata={"unknown_obj": opaque, f"campo-{DNI}": opaque})

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["metadata"]["unknown_obj"] is opaque
    assert outcome.data["metadata"]["campo-<ES_DNI>"] is opaque
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


@pytest.mark.parametrize("top_key", ["_litellm_nota", "_router_nota"])
def test_spoofed_top_level_proxy_prefixes_are_rejected(engine: PiiEngine, top_key: str) -> None:
    request = _chat(**{top_key: DNI})

    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(request, "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert DNI not in str(exc_info.value)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("api_key", "sk-secret-123"),
        ("api_version", "2024-02-01"),
        ("api_base", "https://attacker.invalid/v1"),
        ("provider_specific_header", {"extra_headers": {"x-api-key": "sk-123"}}),
    ],
    ids=["api_key", "api_version", "api_base", "provider_specific_header"],
)
def test_client_credential_and_destination_keys_are_rejected(
    engine: PiiEngine,
    key: str,
    value: Any,
) -> None:
    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(_chat(**{key: value}), "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


@pytest.mark.parametrize(
    "bad_retries", [2, -1, "0", False, True], ids=["two", "neg", "str", "false", "true"]
)
def test_num_retries_nonzero_or_invalid_is_rejected(engine: PiiEngine, bad_retries: Any) -> None:
    with pytest.raises(PiiBlockedError) as exc_info:
        redact_request(_chat(num_retries=bad_retries), "completion", engine, TEST_SALT)

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE


@pytest.mark.parametrize("ok_retries", [0, None], ids=["zero", "none"])
def test_num_retries_zero_or_none_is_allowed(engine: PiiEngine, ok_retries: Any) -> None:
    request = _chat(num_retries=ok_retries)

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["num_retries"] is ok_retries
    assert outcome.event is None


def test_requester_metadata_equal_keeps_single_count(engine: PiiEngine) -> None:
    request = _chat(metadata={"nota": DNI, "requester_metadata": {"nota": DNI}})

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert outcome.data["metadata"]["nota"] == "<ES_DNI>"
    assert outcome.data["metadata"]["requester_metadata"] == {"nota": "<ES_DNI>"}
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


def test_requester_metadata_divergent_scans_separately_and_counts(engine: PiiEngine) -> None:
    request = _chat(metadata={"nota": "limpio", "requester_metadata": {"nota": DNI}})

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert DNI not in json.dumps(outcome.data)
    assert outcome.data["metadata"]["nota"] == "limpio"
    assert outcome.data["metadata"]["requester_metadata"] == {"nota": "<ES_DNI>"}
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


def test_requester_metadata_divergent_with_extra_pii_counts_all(engine: PiiEngine) -> None:
    request = _chat(metadata={"nota": DNI, "requester_metadata": {"nota": DNI, "extra": EMAIL}})

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    assert DNI not in json.dumps(outcome.data)
    assert EMAIL not in json.dumps(outcome.data)
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 2, "EMAIL_ADDRESS": 1}


def test_guardrail_async_pre_call_hook_audits_unsupported_rejection(
    engine: PiiEngine,
) -> None:
    events: list[AuditEvent] = []
    guardrail = LLMGatePiiGuardrail(engine=engine, sink=events.append, salt=TEST_SALT)
    request = _chat(extra_body={"dni": DNI})

    with pytest.raises(PiiBlockedError) as exc_info:
        asyncio.run(guardrail.async_pre_call_hook(None, None, request, "acompletion"))

    assert exc_info.value.code == UNSUPPORTED_ERROR_CODE
    assert len(events) == 1
    assert events[0].action == "reject"
    assert events[0].call_type == "acompletion"
    assert events[0].counts == {}
    assert events[0].value_hashes == ()
    assert DNI not in events[0].to_json()


def test_streaming_without_stream_options_allows_injected_usage_flags(
    engine: PiiEngine,
) -> None:
    """Regresión T1a: `stream: true` sin `stream_options` hace que LiteLLM inyecte
    `_litellm_strip_stream_usage` y `_litellm_stream_usage_injected` antes del hook."""
    request = {
        "model": "gpt-4o-mini",
        "stream": True,
        "stream_options": {"include_usage": True},
        "_litellm_strip_stream_usage": True,
        "_litellm_stream_usage_injected": True,
        "messages": [{"role": "user", "content": f"Mi DNI es {DNI}"}],
    }

    outcome = redact_request(request, "acompletion", engine, TEST_SALT)

    assert outcome.data["messages"][0]["content"] == "Mi DNI es <ES_DNI>"
    assert outcome.data["_litellm_strip_stream_usage"] is True
    assert outcome.data["_litellm_stream_usage_injected"] is True
    assert outcome.event is not None
    assert outcome.event.counts == {"ES_DNI": 1}


# ---------------------------------------------------------------------------
# T1c · Integración: PII pegada a `_` en campos no textuales (sin tocar guardrail.py)
# ---------------------------------------------------------------------------


def _sin_pii_en_claro(data: Any) -> None:
    serializado = json.dumps(data, ensure_ascii=False)
    assert "12345678Z" not in serializado
    assert "9121000418450200051332" not in serializado


def test_guion_bajo_en_metadata_no_deja_pii_en_claro(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": "Hola"}],
        "metadata": {"nota_12345678Z": "cli_ES9121000418450200051332"},
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    _sin_pii_en_claro(outcome.data["metadata"])
    assert outcome.event is not None
    assert outcome.event.action == "mask"


def test_guion_bajo_en_tool_call_id_no_deja_pii_en_claro(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_12345678Z",
                        "type": "function",
                        "function": {"name": "lookup_client", "arguments": "{}"},
                    }
                ],
            }
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    _sin_pii_en_claro(outcome.data["messages"][0]["tool_calls"][0]["id"])


def test_guion_bajo_en_nombre_de_funcion_no_deja_pii_en_claro(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "buscar_12345678Z", "arguments": "{}"},
                    }
                ],
            }
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    _sin_pii_en_claro(outcome.data["messages"][0]["tool_calls"][0]["function"]["name"])


def test_guion_bajo_en_claves_de_arguments_no_deja_pii_en_claro(engine: PiiEngine) -> None:
    request = {
        "model": "gpt-4o-mini",
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "lookup_client",
                            "arguments": '{"dni_12345678Z": "ok"}',
                        },
                    }
                ],
            }
        ],
    }

    outcome = redact_request(request, "completion", engine, TEST_SALT)

    _sin_pii_en_claro(outcome.data["messages"][0]["tool_calls"][0]["function"]["arguments"])
