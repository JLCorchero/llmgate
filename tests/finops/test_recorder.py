"""Cola acotada y drenado no bloqueante de eventos (Fase 3 · T3a.1 · ROJO)."""

import threading
import time
from datetime import UTC, datetime
from decimal import Decimal
from itertools import count
from uuid import UUID

import pytest

from llmgate.finops.application.recorder import EventRecorder
from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.fakes import InMemoryEventStore
from llmgate.finops.ports import StoreRejected, StoreUnavailable


def _event(number: int) -> LlmEvent:
    return LlmEvent(
        origin="simulated",
        provenance="smoke",
        request_id=UUID(int=number),
        occurred_at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
        project="finrag",
        call_type="chat",
        model_requested="mock-primary",
        model_served="mock-primary",
        status="success",
        input_tokens=10,
        output_tokens=5,
        cost_usd=Decimal("0.001"),
        latency_ms=100,
        fallback_used=False,
        error_category=None,
    )


def test_capacity_boundary_drops_new_event_and_counts_lost() -> None:
    store = InMemoryEventStore()
    recorder = EventRecorder(store, capacity=3)

    assert recorder.submit(_event(1)) is True
    assert recorder.submit(_event(2)) is True
    assert recorder.submit(_event(3)) is True
    assert recorder.lost_count == 0

    assert recorder.submit(_event(4)) is False
    assert recorder.lost_count == 1

    assert recorder.drain() == 3
    assert [e.request_id for e in store.events] == [UUID(int=1), UUID(int=2), UUID(int=3)]


def test_store_unavailable_keeps_event_at_front_and_retries_in_order() -> None:
    store = InMemoryEventStore()
    recorder = EventRecorder(store, capacity=10)
    for n in (1, 2, 3):
        assert recorder.submit(_event(n)) is True

    store.enqueue_failure(None)
    store.enqueue_failure(StoreUnavailable("store_unavailable"))

    assert recorder.drain() == 1
    assert [e.request_id for e in store.events] == [UUID(int=1)]
    assert recorder.lost_count == 0

    # Al recuperarse la base se guardan 2 y 3 sin perder ni duplicar.
    assert recorder.drain() == 2
    assert [e.request_id for e in store.events] == [UUID(int=1), UUID(int=2), UUID(int=3)]
    assert recorder.lost_count == 0


def test_unexpected_exception_discards_the_event_and_never_blocks_the_queue() -> None:
    """Un evento defectuoso reintentado sin fin bloquearía a todos los siguientes."""
    store = InMemoryEventStore()
    recorder = EventRecorder(store, capacity=10)
    for n in (1, 2):
        assert recorder.submit(_event(n)) is True
    store.enqueue_failure(RuntimeError("boom"))

    assert recorder.drain() == 1
    assert [e.request_id for e in store.events] == [UUID(int=2)]
    assert recorder.lost_count == 1


def test_store_rejected_discards_only_bad_event_and_continues() -> None:
    store = InMemoryEventStore()
    recorder = EventRecorder(store, capacity=10)
    for n in (1, 2, 3):
        assert recorder.submit(_event(n)) is True

    store.enqueue_failure(None)
    store.enqueue_failure(StoreRejected("store_rejected"))

    assert recorder.drain() == 2
    assert [e.request_id for e in store.events] == [UUID(int=1), UUID(int=3)]
    assert recorder.lost_count == 1


def test_drain_respects_max_events_limit() -> None:
    store = InMemoryEventStore()
    recorder = EventRecorder(store, capacity=10)
    for n in range(1, 5):
        assert recorder.submit(_event(n)) is True

    assert recorder.drain(max_events=2) == 2
    assert [e.request_id for e in store.events] == [UUID(int=1), UUID(int=2)]
    assert recorder.drain(max_events=10) == 2
    assert [e.request_id for e in store.events] == [UUID(int=n) for n in range(1, 5)]


def test_close_drains_until_deadline_and_counts_remaining_as_lost() -> None:
    store = InMemoryEventStore()
    recorder = EventRecorder(store, capacity=10)
    for n in (1, 2, 3):
        assert recorder.submit(_event(n)) is True

    ticks = iter([0.0, 0.4, 1.0, 1.0])
    saved = recorder.close(deadline_s=1.0, clock=lambda: next(ticks))
    assert saved == 1
    assert recorder.lost_count == 2
    assert [e.request_id for e in store.events] == [UUID(int=1)]


def test_submit_does_not_wait_while_drain_is_blocked_saving() -> None:
    entered_save = threading.Event()
    release_save = threading.Event()
    saved_ids: list[UUID] = []

    class BlockingStore:
        def save(self, event) -> None:
            entered_save.set()
            assert release_save.wait(timeout=2.0)
            saved_ids.append(event.request_id)

    recorder = EventRecorder(BlockingStore(), capacity=10)
    assert recorder.submit(_event(1)) is True

    drain_thread = threading.Thread(target=recorder.drain)
    drain_thread.start()
    try:
        assert entered_save.wait(timeout=2.0)
        # Mientras el hilo de drenado está bloqueado en save(), submit responde al instante.
        assert recorder.submit(_event(2)) is True
    finally:
        release_save.set()
        drain_thread.join(timeout=2.0)

    assert drain_thread.is_alive() is False
    assert recorder.drain() == 1
    assert saved_ids == [UUID(int=1), UUID(int=2)]


def test_close_with_store_down_ends_and_counts_lost() -> None:
    class DownStore:
        def save(self, event) -> None:
            raise StoreUnavailable("store_unavailable")

    recorder = EventRecorder(DownStore(), capacity=10)
    for n in (1, 2):
        assert recorder.submit(_event(n)) is True
    ticks = count(start=0.0, step=0.1)

    assert recorder.close(deadline_s=1.0, clock=lambda: next(ticks)) == 0
    assert recorder.lost_count == 2


def test_submit_after_close_is_lost() -> None:
    store = InMemoryEventStore()
    recorder = EventRecorder(store, capacity=10)
    recorder.close(deadline_s=1.0, clock=lambda: 0.0)

    assert recorder.submit(_event(1)) is False
    assert recorder.lost_count == 1


def test_concurrent_drain_returns_without_saving_twice() -> None:
    entered_save = threading.Event()
    release_save = threading.Event()
    saved_ids: list[UUID] = []

    class BlockingStore:
        def save(self, event) -> None:
            saved_ids.append(event.request_id)
            entered_save.set()
            release_save.wait(timeout=2.0)

    recorder = EventRecorder(BlockingStore(), capacity=10)
    assert recorder.submit(_event(1)) is True
    drain_thread = threading.Thread(target=recorder.drain)
    drain_thread.start()
    try:
        assert entered_save.wait(timeout=2.0)
        assert recorder.drain() == 0
    finally:
        release_save.set()
        drain_thread.join(timeout=2.0)
    assert saved_ids == [UUID(int=1)]


class _SlowStore:
    """Base que no responde hasta que el test la libera; después aplica `failure` si la hay."""

    def __init__(self, failure: Exception | None = None) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.saved: list[UUID] = []
        self._failure = failure

    def save(self, event) -> None:
        self.entered.set()
        self.release.wait(timeout=5.0)
        if self._failure is not None:
            raise self._failure
        self.saved.append(event.request_id)


def _timed_close(recorder: EventRecorder, deadline_s: float) -> float:
    started = time.monotonic()
    recorder.close(deadline_s=deadline_s, clock=time.monotonic)
    return time.monotonic() - started


@pytest.mark.parametrize("failure", [None, StoreUnavailable("x"), StoreRejected("x")])
def test_close_respects_the_deadline_while_a_drain_is_saving(failure: Exception | None) -> None:
    store = _SlowStore(failure)
    recorder = EventRecorder(store, capacity=10)
    for n in (1, 2, 3):
        assert recorder.submit(_event(n)) is True
    drain_thread = threading.Thread(target=recorder.drain)
    drain_thread.start()
    try:
        assert store.entered.wait(timeout=2.0)
        assert _timed_close(recorder, 0.2) < 1.0
        # Uno a medio guardar, sin confirmar, y dos en cola.
        assert recorder.lost_count == 3
    finally:
        store.release.set()
        drain_thread.join(timeout=5.0)
    # Lo que termine después no cambia la cuenta ni sigue escribiendo.
    assert recorder.lost_count == 3
    assert len(store.saved) <= 1


def test_close_respects_the_deadline_when_its_own_save_is_slow() -> None:
    store = _SlowStore()
    recorder = EventRecorder(store, capacity=10)
    for n in (1, 2):
        assert recorder.submit(_event(n)) is True
    try:
        assert _timed_close(recorder, 0.2) < 1.0
        assert store.entered.is_set()
        assert recorder.lost_count == 2
    finally:
        store.release.set()


def test_close_finishes_the_queue_once_the_running_drain_lets_go() -> None:
    store = _SlowStore()
    recorder = EventRecorder(store, capacity=10)
    for n in (1, 2, 3):
        assert recorder.submit(_event(n)) is True
    drain_thread = threading.Thread(target=recorder.drain)
    drain_thread.start()
    assert store.entered.wait(timeout=2.0)
    releaser = threading.Timer(0.1, store.release.set)
    releaser.start()

    recorder.close(deadline_s=3.0, clock=time.monotonic)
    drain_thread.join(timeout=5.0)
    releaser.join(timeout=5.0)

    assert store.saved == [UUID(int=1), UUID(int=2), UUID(int=3)]
    assert recorder.lost_count == 0
