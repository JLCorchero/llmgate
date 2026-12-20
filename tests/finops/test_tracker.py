"""Correlación pura de avisos por petición (Fase 3 · T3a.1 · ROJO).

Cubre la tabla CA2 de `observaciones-t0.md`, orden inverso de avisos,
`GRACE`, caducidad, `max_active` y protección frente a identificadores desconocidos.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from llmgate.finops.application.tracker import FinalNotice, RequestTracker
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.event import build_event

T0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
CATALOG = ModelCatalog(
    {
        "mock-primary": "simulated",
        "mock-secondary": "simulated",
    }
)


def _uid(n: int) -> UUID:
    return UUID(int=n)


def _ms(seconds: float) -> timedelta:
    return timedelta(seconds=seconds)


def _normalize(raw: dict[str, object]):
    return build_event(raw, CATALOG)


def test_ca2_success_chat_and_embedding() -> None:
    tracker = RequestTracker()
    rid_chat = _uid(1)
    rid_emb = _uid(2)

    tracker.start(
        rid_chat,
        model_requested="mock-primary",
        call_type="chat",
        key_alias="finrag--smoke",
        now=T0,
    )
    tracker.finish(
        rid_chat,
        outcome=FinalNotice(
            status="success",
            model_served="mock-primary",
            input_tokens=10,
            output_tokens=20,
            cost_usd=Decimal("0.001"),
            ended_at=T0 + _ms(0.25),
        ),
        now=T0 + _ms(0.25),
    )

    tracker.start(
        rid_emb,
        model_requested="mock-primary",
        call_type="embedding",
        key_alias="campaignpilot--smoke",
        now=T0,
    )
    tracker.finish(
        rid_emb,
        outcome=FinalNotice(
            status="success",
            model_served="mock-primary",
            input_tokens=5,
            output_tokens=0,
            cost_usd=Decimal("0.0002"),
            ended_at=T0 + _ms(0.1),
        ),
        now=T0 + _ms(0.1),
    )

    rows = tracker.ready(T0 + _ms(2))
    assert len(rows) == 2
    by_id = {row["request_id"]: _normalize(row) for row in rows}
    chat = by_id[rid_chat]
    assert chat.status == "success"
    assert chat.model_requested == "mock-primary"
    assert chat.model_served == "mock-primary"
    assert chat.input_tokens == 10
    assert chat.output_tokens == 20
    assert chat.cost_usd == Decimal("0.001")
    assert chat.latency_ms == 250
    assert chat.fallback_used is False
    assert chat.error_category is None

    emb = by_id[rid_emb]
    assert emb.call_type == "embedding"
    assert emb.project == "campaignpilot"


def test_ca2_provider_error_single_row_with_null_cost() -> None:
    tracker = RequestTracker()
    rid = _uid(10)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    tracker.note_failure(rid, category="unavailable", cost_usd=Decimal("0.005"), now=T0 + _ms(0.1))
    tracker.finish(
        rid,
        outcome=FinalNotice(
            status="provider_error",
            model_served=None,
            cost_usd=Decimal("0"),  # LiteLLM informa 0 aunque el coste sea desconocido
            ended_at=T0 + _ms(0.2),
        ),
        now=T0 + _ms(0.2),
    )
    rows = tracker.ready(T0 + _ms(2))
    assert len(rows) == 1
    event = _normalize(rows[0])
    assert event.status == "provider_error"
    assert event.error_category == "unavailable"
    assert event.model_served is None
    assert event.cost_usd is None
    assert event.fallback_used is False


def test_ca2_fallback_success_normal_and_reverse_order() -> None:
    def run(*, reverse: bool):
        tracker = RequestTracker()
        rid = _uid(20)
        start = lambda: tracker.start(  # noqa: E731
            rid,
            model_requested="mock-primary",
            call_type="chat",
            key_alias="finrag--smoke",
            now=T0,
        )
        fail = lambda: tracker.note_failure(  # noqa: E731
            rid, category="timeout", cost_usd=None, now=T0 + _ms(0.3)
        )
        fb = lambda: tracker.note_fallback(rid)  # noqa: E731
        fin = lambda: tracker.finish(  # noqa: E731
            rid,
            outcome=FinalNotice(
                status="success",
                model_served="mock-secondary",
                input_tokens=12,
                output_tokens=8,
                cost_usd=Decimal("0.002"),
                ended_at=T0 + _ms(0.5),
            ),
            now=T0 + _ms(0.5),
        )
        start()  # siempre va primero: es quien crea el identificador de confianza
        if reverse:
            fin()
            fb()
            fail()
        else:
            fail()
            fb()
            fin()
        rows = tracker.ready(T0 + _ms(2))
        assert len(rows) == 1
        return _normalize(rows[0])

    normal = run(reverse=False)
    reversed_event = run(reverse=True)
    assert normal == reversed_event
    assert normal.status == "success"
    assert normal.model_requested == "mock-primary"
    assert normal.model_served == "mock-secondary"
    assert normal.fallback_used is True
    assert normal.error_category == "timeout"
    assert normal.latency_ms == 500


def test_fallback_without_known_category_defaults_to_other() -> None:
    tracker = RequestTracker()
    rid = _uid(21)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    tracker.finish(
        rid,
        outcome=FinalNotice(
            status="success",
            model_served="mock-secondary",
            ended_at=T0 + _ms(0.2),
        ),
        now=T0 + _ms(0.2),
    )
    rows = tracker.ready(T0 + _ms(2))
    assert len(rows) == 1
    event = _normalize(rows[0])
    assert event.fallback_used is True
    assert event.error_category == "other"


def test_ca2_both_models_fail_keeps_first_category_and_null_served() -> None:
    tracker = RequestTracker()
    rid = _uid(30)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    tracker.note_failure(rid, category="unavailable", cost_usd=None, now=T0 + _ms(0.1))
    tracker.note_fallback(rid)
    tracker.note_failure(rid, category="timeout", cost_usd=None, now=T0 + _ms(0.2))
    tracker.finish(
        rid,
        outcome=FinalNotice(
            status="provider_error",
            model_served="mock-secondary",
            ended_at=T0 + _ms(0.3),
        ),
        now=T0 + _ms(0.3),
    )
    rows = tracker.ready(T0 + _ms(2))
    assert len(rows) == 1
    event = _normalize(rows[0])
    assert event.status == "provider_error"
    assert event.fallback_used is True
    assert event.error_category == "unavailable"
    assert event.model_served is None
    assert event.cost_usd is None


def test_ca2_budget_exceeded_untracked_has_zero_cost_and_null_latency() -> None:
    tracker = RequestTracker()
    rid = _uid(40)
    tracker.finish_untracked(
        rid,
        key_alias="finrag--smoke",
        model_requested="mock-primary",
        call_type="chat",
        outcome=FinalNotice(status="budget_exceeded", ended_at=T0),
        now=T0,
    )
    rows = tracker.ready(T0 + _ms(2))
    assert len(rows) == 1
    event = _normalize(rows[0])
    assert event.status == "budget_exceeded"
    assert event.cost_usd == Decimal("0")
    assert event.latency_ms is None
    assert event.fallback_used is False


@pytest.mark.parametrize("status", ["pii_blocked", "invalid_request"])
def test_local_rejections_have_zero_cost(status: str) -> None:
    tracker = RequestTracker()
    rid = _uid(41)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    tracker.finish(
        rid,
        outcome=FinalNotice(status=status, cost_usd=Decimal("0.5"), ended_at=T0 + _ms(0.05)),
        now=T0 + _ms(0.05),
    )
    rows = tracker.ready(T0 + _ms(2))
    assert len(rows) == 1
    event = _normalize(rows[0])
    assert event.status == status
    assert event.cost_usd == Decimal("0")


def test_ca2_streaming_client_closed_keeps_estimated_cost_and_category() -> None:
    tracker = RequestTracker()
    rid = _uid(50)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    tracker.finish(
        rid,
        outcome=FinalNotice(
            status="client_closed",
            model_served="mock-primary",
            cost_usd=Decimal("0.0012"),
            category="other",
            ended_at=T0 + _ms(0.4),
        ),
        now=T0 + _ms(0.4),
    )
    rows = tracker.ready(T0 + _ms(2))
    assert len(rows) == 1
    event = _normalize(rows[0])
    assert event.status == "client_closed"
    assert event.cost_usd == Decimal("0.0012")
    assert event.error_category == "other"
    assert event.fallback_used is False


def test_ca2_streaming_provider_interrupted_uses_failure_cost_normal_and_reverse() -> None:
    def run(*, reverse: bool):
        tracker = RequestTracker()
        rid = _uid(51)
        start = lambda: tracker.start(  # noqa: E731
            rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0
        )
        fail1 = lambda: tracker.note_failure(  # noqa: E731
            rid, category="connection", cost_usd=Decimal("0.0005"), now=T0 + _ms(0.2)
        )
        fail2 = lambda: tracker.note_failure(  # noqa: E731
            rid, category="timeout", cost_usd=Decimal("0.0015"), now=T0 + _ms(0.3)
        )
        fin = lambda: tracker.finish(  # noqa: E731
            rid,
            outcome=FinalNotice(
                status="provider_interrupted",
                model_served="mock-primary",
                cost_usd=None,
                ended_at=T0 + _ms(0.4),
            ),
            now=T0 + _ms(0.4),
        )
        start()
        if reverse:
            fin()
            fail1()
            fail2()
        else:
            fail1()
            fail2()
            fin()
        rows = tracker.ready(T0 + _ms(2))
        assert len(rows) == 1
        return _normalize(rows[0])

    normal = run(reverse=False)
    reversed_event = run(reverse=True)
    assert normal.status == "provider_interrupted"
    assert normal.cost_usd == Decimal("0.0015")
    assert reversed_event.cost_usd == Decimal("0.0015")
    assert normal.error_category == "connection"
    assert reversed_event.error_category == "connection"


def test_served_without_fallback_clears_error_category_except_interruptions() -> None:
    tracker = RequestTracker()
    rid = _uid(55)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    tracker.note_failure(rid, category="timeout", cost_usd=None, now=T0 + _ms(0.1))
    tracker.finish(
        rid,
        outcome=FinalNotice(
            status="success",
            model_served="mock-primary",
            category="timeout",
            ended_at=T0 + _ms(0.2),
        ),
        now=T0 + _ms(0.2),
    )
    rows = tracker.ready(T0 + _ms(2))
    assert len(rows) == 1
    assert _normalize(rows[0]).error_category is None


def test_two_finals_keep_only_the_first_and_late_notice_after_emit_is_ignored() -> None:
    tracker = RequestTracker()
    rid = _uid(60)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    tracker.finish(
        rid,
        outcome=FinalNotice(
            status="success",
            model_served="mock-primary",
            cost_usd=Decimal("0.001"),
            ended_at=T0 + _ms(0.1),
        ),
        now=T0 + _ms(0.1),
    )
    tracker.finish(
        rid,
        outcome=FinalNotice(
            status="provider_error",
            model_served=None,
            cost_usd=None,
            ended_at=T0 + _ms(0.2),
        ),
        now=T0 + _ms(0.2),
    )
    rows = tracker.ready(T0 + _ms(2))
    assert len(rows) == 1
    assert _normalize(rows[0]).status == "success"

    # Aviso tardío tras emitir: no crea otra fila.
    tracker.finish(
        rid,
        outcome=FinalNotice(status="provider_error", ended_at=T0 + _ms(3)),
        now=T0 + _ms(3),
    )
    assert tracker.ready(T0 + _ms(10), force=True) == []


def test_unknown_id_in_note_failure_is_ignored_and_is_active_tracks_start() -> None:
    tracker = RequestTracker()
    unknown = _uid(70)
    known = _uid(71)

    assert tracker.is_active(unknown) is False
    tracker.note_failure(unknown, category="timeout", cost_usd=Decimal("1"), now=T0)
    assert tracker.is_active(unknown) is False
    assert tracker.ready(T0 + _ms(10), force=True) == []

    tracker.start(
        known, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0
    )
    assert tracker.is_active(known) is True


def test_negative_latency_becomes_null() -> None:
    tracker = RequestTracker()
    rid = _uid(75)
    tracker.start(
        rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0 + _ms(5)
    )
    tracker.finish(
        rid,
        outcome=FinalNotice(status="success", model_served="mock-primary", ended_at=T0),
        now=T0 + _ms(5),
    )
    rows = tracker.ready(T0 + _ms(10))
    assert len(rows) == 1
    assert _normalize(rows[0]).latency_ms is None


def test_grace_boundary_and_force_emit() -> None:
    tracker = RequestTracker()
    rid = _uid(80)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    tracker.finish(
        rid,
        outcome=FinalNotice(status="success", model_served="mock-primary", ended_at=T0),
        now=T0,
    )
    assert tracker.ready(T0 + timedelta(milliseconds=999)) == []
    assert len(tracker.ready(T0 + timedelta(seconds=1))) == 1

    rid2 = _uid(81)
    tracker.finish_untracked(
        rid2,
        key_alias="finrag",
        model_requested="mock-primary",
        call_type="chat",
        outcome=FinalNotice(status="budget_exceeded", ended_at=T0 + _ms(2)),
        now=T0 + _ms(2),
    )
    assert len(tracker.ready(T0 + _ms(2), force=True)) == 1


def test_ttl_expiration_boundary_counts_lost() -> None:
    tracker = RequestTracker(ttl=timedelta(minutes=15))
    rid = _uid(90)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    assert tracker.ready(T0 + timedelta(minutes=15) - timedelta(milliseconds=1)) == []
    assert tracker.lost_count == 0
    assert tracker.is_active(rid) is True

    assert tracker.ready(T0 + timedelta(minutes=15)) == []
    assert tracker.lost_count == 1
    assert tracker.is_active(rid) is False


def test_max_active_boundary_evicts_oldest_and_counts_lost() -> None:
    tracker = RequestTracker(max_active=3)
    for i in range(1, 4):
        tracker.start(
            _uid(i), model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0
        )
    assert tracker.lost_count == 0
    assert tracker.is_active(_uid(1)) is True

    tracker.start(
        _uid(4), model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0
    )
    assert tracker.lost_count == 1
    assert tracker.is_active(_uid(1)) is False
    assert tracker.is_active(_uid(4)) is True


def test_finish_with_unknown_id_creates_no_row() -> None:
    """Un identificador que no creó `start` puede venir del cliente: no es de confianza."""
    tracker = RequestTracker()
    tracker.start(
        _uid(100), model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0
    )
    for rid in (_uid(100), _uid(101)):
        tracker.finish(
            rid,
            outcome=FinalNotice(status="success", model_served="mock-primary", ended_at=T0),
            now=T0,
        )
    tracker.note_fallback(_uid(102))
    assert [row["request_id"] for row in tracker.ready(T0, force=True)] == [_uid(100)]


def test_zero_cost_notice_does_not_replace_known_failure_cost() -> None:
    tracker = RequestTracker()
    rid = _uid(103)
    tracker.start(rid, model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0)
    tracker.note_failure(rid, category="connection", cost_usd=Decimal("0.0005"), now=T0)
    tracker.note_failure(rid, category="connection", cost_usd=0.0, now=T0)
    tracker.finish(
        rid, outcome=FinalNotice(status="provider_interrupted", ended_at=T0 + _ms(1)), now=T0
    )
    (row,) = tracker.ready(T0, force=True)
    assert _normalize(row).cost_usd == Decimal("0.0005")


def test_finished_requests_waiting_for_grace_are_not_evicted_nor_expired() -> None:
    tracker = RequestTracker(max_active=1, ttl=timedelta(seconds=10))
    for n in (110, 111):
        tracker.start(
            _uid(n), model_requested="mock-primary", call_type="chat", key_alias="finrag", now=T0
        )
        tracker.finish(
            _uid(n),
            outcome=FinalNotice(status="success", model_served="mock-primary", ended_at=T0),
            now=T0,
        )
        assert len(tracker.ready(T0 + _ms(60))) == 1
    assert tracker.lost_count == 0


def test_pending_finals_are_bounded_and_the_new_one_is_lost() -> None:
    tracker = RequestTracker(max_active=2)
    for n in (120, 121, 122):
        tracker.finish_untracked(
            _uid(n),
            key_alias="finrag",
            model_requested="mock-primary",
            call_type="chat",
            outcome=FinalNotice(status="budget_exceeded", ended_at=T0),
            now=T0,
        )
        assert tracker.lost_count == (1 if n == 122 else 0)
    rows = tracker.ready(T0, force=True)
    assert [row["request_id"] for row in rows] == [_uid(120), _uid(121)]
