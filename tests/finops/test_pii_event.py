"""Evento PII desde lista blanca: entidades, hashes y cero eco (Fase 3 · T3a.1 · ROJO)."""

from dataclasses import fields
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import yaml

from llmgate.finops.adapters.tables import pii_events
from llmgate.finops.domain.event import EventRejected
from llmgate.finops.domain.pii_event import (
    PII_ACTIONS,
    PII_ENTITIES,
    PiiEvent,
    build_pii_event,
)

ROOT = Path(__file__).resolve().parents[2]
REQUEST_ID = "7a1c2e3b-4d5f-4a6b-8c9d-0e1f2a3b4c5d"
OCCURRED = datetime(2026, 12, 20, 9, 15, 30, tzinfo=UTC)
HASH_A = "a" * 64
HASH_B = "0123456789abcdef" * 4


def raw_pii_event(**overrides: Any) -> dict[str, Any]:
    """Evento PII válido con las 7 claves admitidas."""
    raw: dict[str, Any] = {
        "request_id": REQUEST_ID,
        "occurred_at": OCCURRED,
        "key_alias": "finrag--smoke",
        "call_type": "chat",
        "action": "mask",
        "entity_counts": {"ES_DNI": 2, "EMAIL_ADDRESS": 1},
        "value_hashes": [HASH_A, HASH_B],
    }
    raw.update(overrides)
    return raw


def _assert_absent(obj: object, *texts: str) -> None:
    for text in texts:
        assert text not in repr(obj)
        assert text not in str(obj)


def _assert_rejected(raw: dict[str, Any], code: str, *, origin: str = "simulated") -> EventRejected:
    with pytest.raises(EventRejected) as info:
        build_pii_event(raw, origin=origin)  # type: ignore[arg-type]
    assert info.value.code == code
    return info.value


def test_pii_event_fields_match_table_columns_without_id() -> None:
    assert {f.name for f in fields(PiiEvent)} == set(pii_events.columns.keys()) - {"id"}


def test_pii_entities_match_policy_yaml() -> None:
    policy_path = ROOT / "policies" / "pii.yaml"
    policy = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    assert frozenset(policy["entities"].keys()) == PII_ENTITIES


def test_all_admitted_fields_build_full_pii_event() -> None:
    event = build_pii_event(raw_pii_event(), origin="simulated")
    assert event == PiiEvent(
        origin="simulated",
        provenance="smoke",
        request_id=UUID(REQUEST_ID),
        occurred_at=OCCURRED,
        project="finrag",
        call_type="chat",
        action="mask",
        entity_counts={"ES_DNI": 2, "EMAIL_ADDRESS": 1},
        value_hashes=(HASH_A, HASH_B),
    )


def test_empty_entity_counts_and_hashes_are_allowed() -> None:
    event = build_pii_event(raw_pii_event(entity_counts={}, value_hashes=[]), origin="real")
    assert event.origin == "real"
    assert event.entity_counts == {}
    assert event.value_hashes == ()


def test_absent_key_alias_is_unassigned() -> None:
    raw = raw_pii_event()
    del raw["key_alias"]
    event = build_pii_event(raw, origin="simulated")
    assert (event.project, event.provenance) == ("unassigned", None)


def test_occurred_at_is_normalized_to_utc() -> None:
    local = datetime(2026, 12, 20, 11, 15, 30, tzinfo=timezone(timedelta(hours=2)))
    event = build_pii_event(raw_pii_event(occurred_at=local), origin="simulated")
    assert event.occurred_at == OCCURRED
    assert event.occurred_at.utcoffset() == timedelta(0)


def test_unknown_key_is_rejected_without_echo() -> None:
    raw = raw_pii_event()
    raw["12345678Z"] = "hola soy texto libre"
    error = _assert_rejected(raw, "unknown_field")
    _assert_absent(error, "12345678Z", "hola soy texto libre")


@pytest.mark.parametrize("derived_key", ["origin", "project", "provenance"])
def test_derived_fields_cannot_be_sent(derived_key: str) -> None:
    _assert_rejected(raw_pii_event(**{derived_key: "real"}), "unknown_field")


@pytest.mark.parametrize(
    "missing_key",
    ["request_id", "occurred_at", "call_type", "action", "entity_counts", "value_hashes"],
)
def test_missing_required_key_is_rejected(missing_key: str) -> None:
    raw = raw_pii_event()
    del raw[missing_key]
    _assert_rejected(raw, "missing_field")


@pytest.mark.parametrize("call_type", ["chat", "embedding", "other"])
def test_all_call_types_including_other_are_accepted(call_type: str) -> None:
    event = build_pii_event(raw_pii_event(call_type=call_type), origin="simulated")
    assert event.call_type == call_type


@pytest.mark.parametrize("action", sorted(PII_ACTIONS))
def test_all_pii_actions_are_accepted(action: str) -> None:
    event = build_pii_event(raw_pii_event(action=action), origin="simulated")
    assert event.action == action


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("request_id", "no-es-un-uuid"),
        ("request_id", 12345),
        ("occurred_at", datetime(2026, 12, 20, 9, 15, 30)),
        ("occurred_at", "2026-12-20T09:15:30Z"),
        ("call_type", "completion"),
        ("action", "drop"),
        ("entity_counts", {"UNKNOWN": 1}),
        ("entity_counts", {"ES_DNI": 0}),
        ("entity_counts", {"ES_DNI": -1}),
        ("entity_counts", {"ES_DNI": True}),
        ("entity_counts", {"ES_DNI": 1.5}),
        ("entity_counts", [("ES_DNI", 1)]),
        ("value_hashes", ["12345678Z"]),
        ("value_hashes", ["A" * 64]),
        ("value_hashes", ["a" * 63]),
        ("value_hashes", ["a" * 65]),
        ("value_hashes", ["g" * 64]),
        ("value_hashes", HASH_A),
        ("value_hashes", [123]),
    ],
)
def test_invalid_values_are_rejected_without_echo(field: str, value: object) -> None:
    error = _assert_rejected(raw_pii_event(**{field: value}), "invalid_value")
    _assert_absent(error, "12345678Z", "hola soy texto libre", "no-es-un-uuid", "UNKNOWN")


def test_invalid_origin_is_rejected_without_echo() -> None:
    error = _assert_rejected(raw_pii_event(), "invalid_value", origin="hola soy texto libre")
    _assert_absent(error, "hola soy texto libre")


def test_event_does_not_share_the_received_counts() -> None:
    counts = {"ES_DNI": 1}
    event = build_pii_event(raw_pii_event(entity_counts=counts), origin="simulated")
    counts["ES_DNI"] = 99
    assert event.entity_counts == {"ES_DNI": 1}
