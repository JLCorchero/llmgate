"""Tests unitarios de `LlmOutcome`, `LlmRequest`, `classify` y `FakeLlmClient` (T4)."""

from __future__ import annotations

import json
from dataclasses import fields
from typing import Any

import pytest
from pydantic import ValidationError

from llmgate.gate.domain.outcome import (
    ContentFiltered,
    GuardrailRejection,
    InfraError,
    LlmOutcome,
    LlmRequest,
    PromptContractError,
    Response,
    classify,
)
from llmgate.gate.fakes import FakeLlmClient


def _chat_ok_body(
    content: str | None = "ok",
    finish_reason: str = "stop",
    usage: dict[str, Any] | None = None,
) -> bytes:
    payload: dict[str, Any] = {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
    }
    if usage is not None:
        payload["usage"] = usage
    return json.dumps(payload).encode("utf-8")


@pytest.mark.parametrize(
    ("status", "body", "headers", "timed_out", "expected"),
    [
        # 200 con stop / tool_calls / length -> Response
        (
            200,
            _chat_ok_body("hola", "stop", {"prompt_tokens": 2, "completion_tokens": 1}),
            {"x-litellm-response-cost": "0.0012"},
            False,
            Response(
                content="hola",
                finish_reason="stop",
                usage={"prompt_tokens": 2, "completion_tokens": 1},
                reported_cost_usd=0.0012,
            ),
        ),
        (
            200,
            _chat_ok_body(None, "tool_calls"),
            {},
            False,
            Response(content="", finish_reason="tool_calls", usage=None, reported_cost_usd=None),
        ),
        (
            200,
            _chat_ok_body("parcial", "length"),
            {},
            False,
            Response(content="parcial", finish_reason="length", usage=None, reported_cost_usd=None),
        ),
        # 400 con códigos del guardrail en el JSON -> GuardrailRejection
        (
            400,
            json.dumps(
                {"error": {"message": "('pii_blocked', ('ES_IBAN',))", "code": "400"}}
            ).encode("utf-8"),
            {},
            False,
            GuardrailRejection("pii_blocked"),
        ),
        (
            400,
            json.dumps(
                {"error": {"message": "unsupported", "code": "pii_unsupported_call_type"}}
            ).encode("utf-8"),
            {},
            False,
            GuardrailRejection("pii_unsupported_call_type"),
        ),
        # 400 / 404 sin código del guardrail -> PromptContractError
        (
            400,
            json.dumps({"error": {"message": "invalid schema", "code": "bad_request"}}).encode(
                "utf-8"
            ),
            {},
            False,
            PromptContractError(400),
        ),
        (
            404,
            json.dumps({"error": {"message": "model not found"}}).encode("utf-8"),
            {},
            False,
            PromptContractError(404),
        ),
        # 401 / 403 -> InfraError(auth)
        (401, b'{"error": "unauthorized"}', {}, False, InfraError("auth")),
        (403, b'{"error": "forbidden"}', {}, False, InfraError("auth")),
        # 422 -> InfraError(budget)
        (422, b'{"error": "budget exceeded"}', {}, False, InfraError("budget")),
        # 429 y 5xx -> InfraError(provider)
        (429, b'{"error": "rate limit"}', {}, False, InfraError("provider")),
        (500, b'{"error": "internal"}', {}, False, InfraError("provider")),
        (503, b'{"error": "unavailable"}', {}, False, InfraError("provider")),
        (599, b"upstream error", {}, False, InfraError("provider")),
        # 200 anómalos -> InfraError(upstream)
        (200, b'{"error": {"message": "upstream fail"}}', {}, False, InfraError("upstream")),
        (200, b'{"choices": []}', {}, False, InfraError("upstream")),
        (200, _chat_ok_body("err", "error"), {}, False, InfraError("upstream")),
        (200, b"no es json", {}, False, InfraError("upstream")),
        # Red / timeout -> InfraError(network)
        (None, b"", {}, True, InfraError("network")),
        (None, b"", {}, False, InfraError("network")),
    ],
)
def test_classify_table_rows(
    status: int | None,
    body: bytes,
    headers: dict[str, str],
    timed_out: bool,
    expected: LlmOutcome,
) -> None:
    assert classify(status, body, headers, timed_out=timed_out) == expected


@pytest.mark.parametrize(
    ("status", "expected_kind"),
    [
        (499, "upstream"),
        (500, "provider"),
        (599, "provider"),
        (600, "upstream"),
        (302, "upstream"),
    ],
)
def test_classify_status_boundaries(status: int, expected_kind: str) -> None:
    outcome = classify(status, b"", {})
    assert outcome == InfraError(expected_kind)  # type: ignore[arg-type]


def test_classify_400_requires_real_json_not_raw_substring() -> None:
    # Un 400 con texto plano que contiene "pii_blocked" no es GuardrailRejection.
    assert classify(400, b"raw error: pii_blocked", {}) == PromptContractError(400)


def test_classify_400_json_without_guardrail_code() -> None:
    body = json.dumps({"error": {"message": "missing field", "type": "invalid_request"}}).encode(
        "utf-8"
    )
    assert classify(400, body, {}) == PromptContractError(400)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Invalid schema: field pii_blocked not allowed", PromptContractError(400)),
        ("('pii_blocked', ('ES_IBAN',))", GuardrailRejection("pii_blocked")),
        ("('pii_unsupported_call_type', ())", GuardrailRejection("pii_unsupported_call_type")),
    ],
)
def test_classify_400_guardrail_message_requires_exact_proxy_format(
    message: str, expected: LlmOutcome
) -> None:
    body = json.dumps({"error": {"message": message, "code": "400"}}).encode("utf-8")
    assert classify(400, body, {}) == expected


def test_classify_cost_header_case_insensitive() -> None:
    outcome = classify(200, _chat_ok_body(), {"X-LITELLM-RESPONSE-COST": "0.0025"})
    assert isinstance(outcome, Response)
    assert outcome.reported_cost_usd == pytest.approx(0.0025)


@pytest.mark.parametrize("raw_cost", ["-0.01", "nan", "NaN", "inf", "-inf", "abc", ""])
def test_classify_invalid_or_negative_cost_returns_none(raw_cost: str) -> None:
    outcome = classify(200, _chat_ok_body(), {"x-litellm-response-cost": raw_cost})
    assert isinstance(outcome, Response)
    assert outcome.reported_cost_usd is None


def test_classify_unknown_finish_reason_is_upstream_error() -> None:
    outcome = classify(200, _chat_ok_body("bloqueado", "desconocido"), {})
    assert outcome == InfraError("upstream")


def test_llm_request_validation() -> None:
    req = LlmRequest(
        model="canary-chat",
        messages=[{"role": "user", "content": "hola"}],
        max_tokens=64,
    )
    assert req.temperature == 0.0
    assert req.output_schema is None
    assert req.schema_name == "response"

    with pytest.raises(ValidationError):
        LlmRequest(
            model="canary-chat", messages=[{"role": "user", "content": "hola"}], max_tokens=0
        )


def test_fake_llm_client_script_order_and_exhaustion() -> None:
    expected = [
        Response(content="uno", finish_reason="stop"),
        InfraError("network"),
    ]
    client = FakeLlmClient(expected)
    req1 = LlmRequest(model="m", messages=[{"role": "user", "content": "1"}], max_tokens=10)
    req2 = LlmRequest(model="m", messages=[{"role": "user", "content": "2"}], max_tokens=10)

    assert client.complete(req1) == expected[0]
    assert client.complete(req2) == expected[1]
    assert client.requests == [req1, req2]

    with pytest.raises(AssertionError):
        client.complete(req1)


@pytest.mark.parametrize(
    ("status", "body", "expected_kind", "expected_detail"),
    [
        (200, _chat_ok_body("x", "error"), "upstream", "finish_error"),
        (200, _chat_ok_body("x", "TEXTO del proveedor"), "upstream", "finish_other"),
        (200, b'{"error": {"message": "12345678Z"}}', "upstream", "error_body"),
        (200, b"no es json", "upstream", "invalid_body"),
        (200, b'{"choices": []}', "upstream", "no_choices"),
        (401, b"{}", "auth", "http_401"),
        (403, b"{}", "auth", "http_403"),
        (402, b"{}", "upstream", "http_402"),
        (503, b"{}", "provider", "http_503"),
    ],
)
def test_infra_error_detail_is_a_normalized_code(
    status: int, body: bytes, expected_kind: str, expected_detail: str
) -> None:
    """Regresión de la primera ejecución real: `infra:upstream` no permitía saber la causa."""
    outcome = classify(status, body, {})

    assert isinstance(outcome, InfraError)
    assert (outcome.kind, outcome.detail) == (expected_kind, expected_detail)


def test_infra_error_rejects_free_text_detail() -> None:
    with pytest.raises(ValueError, match="no normalizado"):
        InfraError("upstream", "texto libre 12345678Z")


# --- Enmienda 2026-12-18: `content_filter` es resultado propio (ContentFiltered) -------


def _choice_body(choice: dict[str, Any], usage: dict[str, Any] | None = None) -> bytes:
    payload: dict[str, Any] = {"id": "chatcmpl-2", "choices": [choice]}
    if usage is not None:
        payload["usage"] = usage
    return json.dumps(payload).encode("utf-8")


@pytest.mark.parametrize(
    "choice",
    [
        {"message": {"role": "assistant", "content": ""}, "finish_reason": "content_filter"},
        {"message": {"role": "assistant", "content": None}, "finish_reason": "content_filter"},
        {
            "message": {"role": "assistant", "content": '{"answer": "parcial"}'},
            "finish_reason": "content_filter",
        },
        {"finish_reason": "content_filter"},
        {"message": None, "finish_reason": "content_filter"},
    ],
)
def test_content_filter_is_content_filtered_with_usage_and_cost(choice: dict[str, Any]) -> None:
    usage = {"prompt_tokens": 9, "completion_tokens": 0}
    outcome = classify(200, _choice_body(choice, usage), {"X-LiteLLM-Response-Cost": "0.0007"})
    assert outcome == ContentFiltered(usage=usage, reported_cost_usd=pytest.approx(0.0007))


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"x-litellm-response-cost": "-0.01"},
        {"x-litellm-response-cost": "nan"},
        {"x-litellm-response-cost": "abc"},
    ],
)
def test_content_filter_with_invalid_or_missing_cost_has_no_cost(headers: dict[str, str]) -> None:
    body = _choice_body({"message": {"content": ""}, "finish_reason": "content_filter"})
    outcome = classify(200, body, headers)
    assert isinstance(outcome, ContentFiltered)
    assert outcome.reported_cost_usd is None


def test_error_finish_reason_stays_finish_error() -> None:
    body = _choice_body({"message": {"content": ""}, "finish_reason": "error"})
    assert classify(200, body, {}) == InfraError("upstream", "finish_error")


@pytest.mark.parametrize("finish_reason", ["desconocido", None])
def test_unknown_or_null_finish_reason_stays_finish_other(finish_reason: str | None) -> None:
    body = _choice_body({"message": {"content": "x"}, "finish_reason": finish_reason})
    assert classify(200, body, {}) == InfraError("upstream", "finish_other")


def test_error_body_wins_over_content_filter() -> None:
    body = json.dumps(
        {
            "error": {"message": "fallo del proveedor"},
            "choices": [{"message": {"content": ""}, "finish_reason": "content_filter"}],
        }
    ).encode("utf-8")
    assert classify(200, body, {}) == InfraError("upstream", "error_body")


def test_content_filtered_carries_no_content_field() -> None:
    names = {f.name for f in fields(ContentFiltered)}
    assert names == {"usage", "reported_cost_usd"}
    outcome = ContentFiltered()
    assert not hasattr(outcome, "content")
