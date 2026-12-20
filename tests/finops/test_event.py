"""Evento FinOps desde lista blanca: rechazos con código fijo y nulos sin ceros (T2)."""

import re
from dataclasses import fields
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from llmgate.finops.adapters.tables import llm_events
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.event import (
    CALL_TYPES,
    ERROR_CATEGORIES,
    STATUSES,
    EventRejected,
    LlmEvent,
    build_event,
)

CATALOG = ModelCatalog(
    {
        "mock-primary": "simulated",
        "mock-secondary": "simulated",
        "real-chat-model": "real",
    }
)
REQUEST_ID = "3f2a9c1e-7b4d-4e8a-9c2f-1a2b3c4d5e6f"
OCCURRED = datetime(2026, 12, 19, 10, 30, 15, tzinfo=UTC)
MAX_INT4 = 2147483647


def raw_event(**overrides: Any) -> dict[str, Any]:
    """Evento válido con las 13 claves admitidas; `overrides` sustituye o añade claves."""
    raw: dict[str, Any] = {
        "request_id": REQUEST_ID,
        "occurred_at": OCCURRED,
        "key_alias": "finrag--eval_gate",
        "call_type": "chat",
        "model_requested": "mock-primary",
        "model_served": "mock-primary",
        "status": "success",
        "input_tokens": 412,
        "output_tokens": 97,
        "cost_usd": 0.0001234,
        "latency_ms": 842,
        "fallback_used": False,
        "error_category": None,
    }
    raw.update(overrides)
    return raw


def _assert_absent(obj: object, *texts: str) -> None:
    for text in texts:
        assert text not in repr(obj)
        assert text not in str(obj)


def _assert_rejected(raw: dict[str, Any], code: str) -> EventRejected:
    with pytest.raises(EventRejected) as info:
        build_event(raw, CATALOG)
    assert info.value.code == code
    return info.value


def test_all_admitted_fields_build_the_full_event() -> None:
    event = build_event(raw_event(), CATALOG)
    assert event == LlmEvent(
        origin="simulated",
        provenance="eval_gate",
        request_id=UUID(REQUEST_ID),
        occurred_at=OCCURRED,
        project="finrag",
        call_type="chat",
        model_requested="mock-primary",
        model_served="mock-primary",
        status="success",
        input_tokens=412,
        output_tokens=97,
        cost_usd=Decimal("0.0001234"),
        latency_ms=842,
        fallback_used=False,
        error_category=None,
    )


def test_event_fields_are_the_table_columns_without_id() -> None:
    assert {f.name for f in fields(LlmEvent)} == set(llm_events.columns.keys()) - {"id"}


def test_unknown_key_is_rejected_without_echoing_name_or_value() -> None:
    raw = raw_event()
    raw["12345678Z"] = "hola soy texto libre"
    error = _assert_rejected(raw, "unknown_field")
    _assert_absent(error, "12345678Z", "hola soy texto libre")


@pytest.mark.parametrize("derived_key", ["origin", "project", "provenance"])
def test_derived_fields_cannot_be_sent_by_the_client(derived_key: str) -> None:
    _assert_rejected(raw_event(**{derived_key: "real"}), "unknown_field")


@pytest.mark.parametrize(
    "missing_key",
    ["request_id", "occurred_at", "call_type", "model_requested", "status", "fallback_used"],
)
def test_missing_required_field_is_rejected(missing_key: str) -> None:
    raw = raw_event()
    del raw[missing_key]
    _assert_rejected(raw, "missing_field")


def test_absent_nullable_fields_become_null() -> None:
    raw = raw_event()
    for key in (
        "model_served",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "latency_ms",
        "error_category",
    ):
        del raw[key]
    event = build_event(raw, CATALOG)
    assert (
        event.model_served,
        event.input_tokens,
        event.output_tokens,
        event.cost_usd,
        event.latency_ms,
        event.error_category,
    ) == (None, None, None, None, None, None)


def test_absent_key_alias_is_unassigned() -> None:
    raw = raw_event()
    del raw["key_alias"]
    event = build_event(raw, CATALOG)
    assert (event.project, event.provenance) == ("unassigned", None)


def test_request_id_also_accepts_a_uuid_instance() -> None:
    event = build_event(raw_event(request_id=UUID(REQUEST_ID)), CATALOG)
    assert event.request_id == UUID(REQUEST_ID)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("request_id", None),
        ("request_id", 12345678),
        ("occurred_at", "2026-12-19T10:30:15Z"),
        ("status", None),
        ("status", ["success"]),
        ("call_type", ["chat"]),
        ("error_category", {"timeout": 1}),
        ("fallback_used", None),
        ("fallback_used", 1),
        ("fallback_used", "true"),
    ],
)
def test_wrong_types_are_rejected_with_the_fixed_code(field: str, value: object) -> None:
    raw = raw_event(**{field: value})
    _assert_rejected(raw, "invalid_value")


def test_occurred_at_is_normalized_to_utc() -> None:
    local = datetime(2026, 12, 19, 12, 30, 15, tzinfo=timezone(timedelta(hours=2)))
    event = build_event(raw_event(occurred_at=local), CATALOG)
    assert event.occurred_at == OCCURRED
    assert event.occurred_at.utcoffset() == timedelta(0)


def test_naive_occurred_at_is_rejected() -> None:
    _assert_rejected(raw_event(occurred_at=datetime(2026, 12, 19, 10, 30, 15)), "invalid_value")


def test_request_id_that_is_not_a_uuid_is_rejected_without_echo() -> None:
    error = _assert_rejected(raw_event(request_id="no-es-un-uuid"), "invalid_value")
    _assert_absent(error, "no-es-un-uuid")
    assert error.__cause__ is None
    assert error.__context__ is None or error.__suppress_context__


def test_unknown_alias_gives_unassigned_and_never_stores_the_alias() -> None:
    event = build_event(raw_event(key_alias="finrag--12345678Z"), CATALOG)
    assert (event.project, event.provenance) == ("unassigned", None)
    _assert_absent(event, "12345678Z")


def test_origin_comes_from_served_model_when_present() -> None:
    raw = raw_event(model_requested="real-chat-model", model_served="mock-primary")
    assert build_event(raw, CATALOG).origin == "simulated"


def test_origin_comes_from_requested_model_when_served_is_null() -> None:
    raw = raw_event(model_requested="real-chat-model", model_served=None)
    event = build_event(raw, CATALOG)
    assert event.origin == "real"
    assert event.model_served is None


def test_unconfigured_client_model_name_is_stored_as_unknown() -> None:
    event = build_event(
        raw_event(model_requested="hola soy texto libre", model_served=None), CATALOG
    )
    assert event.model_requested == "unknown"
    _assert_absent(event, "hola soy texto libre")


def test_unconfigured_served_model_name_is_stored_as_unknown() -> None:
    event = build_event(raw_event(model_served="hola soy texto libre"), CATALOG)
    assert event.model_served == "unknown"
    _assert_absent(event, "hola soy texto libre")


@pytest.mark.parametrize(
    ("field", "value"),
    [("input_tokens", 0), ("input_tokens", MAX_INT4), ("latency_ms", 0), ("latency_ms", MAX_INT4)],
)
def test_token_and_latency_bounds_are_kept(field: str, value: int) -> None:
    event = build_event(raw_event(**{field: value}), CATALOG)
    assert getattr(event, field) == value


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("input_tokens", -1),
        ("input_tokens", MAX_INT4 + 1),
        ("output_tokens", True),
        ("latency_ms", 12.0),
        ("latency_ms", "842"),
        ("latency_ms", None),
    ],
)
def test_token_and_latency_out_of_range_or_wrong_type_become_null(
    field: str, value: object
) -> None:
    event = build_event(raw_event(**{field: value}), CATALOG)
    assert getattr(event, field) is None


@pytest.mark.parametrize(
    ("raw_cost", "expected"),
    [
        (0, Decimal("0")),
        (0.1, Decimal("0.1")),
        (Decimal("0.1234567890123456"), Decimal("0.123456789012")),
        (Decimal("99999999.999999999999"), Decimal("99999999.999999999999")),
    ],
)
def test_cost_is_decimal_rounded_to_twelve_places(raw_cost: object, expected: Decimal) -> None:
    event = build_event(raw_event(cost_usd=raw_cost), CATALOG)
    assert event.cost_usd == expected
    assert isinstance(event.cost_usd, Decimal)


@pytest.mark.parametrize(
    "raw_cost",
    [
        None,
        True,
        False,
        -0.5,
        -0.000000000001,
        float("nan"),
        float("inf"),
        Decimal("sNaN"),
        100000000,
        100000000.0,
        Decimal("99999999.9999999999999"),  # al redondear a 12 decimales llega a 1e8
        10**40,
        "0.5",
        "12345678Z",
    ],
)
def test_unknown_or_invalid_cost_is_null_never_zero(raw_cost: object) -> None:
    event = build_event(raw_event(cost_usd=raw_cost), CATALOG)
    assert event.cost_usd is None


def test_fallback_without_error_category_is_rejected() -> None:
    _assert_rejected(raw_event(fallback_used=True, error_category=None), "invalid_value")


def test_fallback_with_error_category_is_accepted() -> None:
    event = build_event(raw_event(fallback_used=True, error_category="timeout"), CATALOG)
    assert event.fallback_used is True
    assert event.error_category == "timeout"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "success"),
        ("status", "provider_error"),
        ("status", "budget_exceeded"),
        ("status", "pii_blocked"),
        ("status", "invalid_request"),
        ("status", "client_closed"),
        ("status", "provider_interrupted"),
        ("call_type", "chat"),
        ("call_type", "embedding"),
        ("error_category", "unavailable"),
        ("error_category", "timeout"),
        ("error_category", "connection"),
        ("error_category", "rate_limited"),
        ("error_category", "other"),
    ],
)
def test_every_documented_closed_value_is_accepted(field: str, value: str) -> None:
    raw = raw_event(**{field: value})
    if field == "error_category":
        raw["fallback_used"] = True
    assert getattr(build_event(raw, CATALOG), field) == value


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "SUCCESS"),
        ("status", "success "),
        ("status", ""),
        ("status", "hola soy texto libre"),
        ("call_type", "completion"),
        ("error_category", "stack trace"),
        ("error_category", "Timeout"),
    ],
)
def test_values_outside_closed_lists_are_rejected_without_echo(field: str, value: str) -> None:
    error = _assert_rejected(raw_event(**{field: value}), "invalid_value")
    if value:  # la cadena vacía está contenida en cualquier texto
        _assert_absent(error, value)


def _check_values(constraint_name: str) -> frozenset[str]:
    constraint = next(c for c in llm_events.constraints if c.name == constraint_name)
    return frozenset(re.findall(r"'([a-z_]+)'", str(constraint.sqltext)))


def test_closed_lists_match_the_table_check_constraints() -> None:
    assert _check_values("ck_llm_events_status") == STATUSES
    assert _check_values("ck_llm_events_call_type") == CALL_TYPES
    assert _check_values("ck_llm_events_error_category") == ERROR_CATEGORIES


def test_call_types_include_other() -> None:
    assert frozenset({"chat", "embedding", "other"}) == CALL_TYPES
