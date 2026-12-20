"""Tests de integración de `FinopsLogger` con `EventTracer` (Fase 3 · T6 · ROJO)."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest

from llmgate.finops.adapters import litellm_logger as mod
from llmgate.finops.adapters.litellm_logger import FinopsLogger
from llmgate.finops.adapters.phoenix_tracer import PhoenixTracer
from llmgate.finops.application.recorder import EventRecorder
from llmgate.finops.application.tracker import RequestTracker
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent
from llmgate.finops.fakes import FakeEventTracer, InMemoryEventStore
from llmgate.finops.ports import StoreUnavailable
from llmgate.pii.audit import AuditEvent

T0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
CATALOG = ModelCatalog(
    {
        "mock-primary": "simulated",
        "mock-secondary": "simulated",
    }
)


class _Clock:
    def __init__(self, start: datetime = T0) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class _MonoClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _SeqUuid:
    def __init__(self) -> None:
        self._n = 0

    def __call__(self) -> UUID:
        self._n += 1
        return UUID(int=self._n)


class _FakeKey:
    def __init__(self, key_alias: str | None) -> None:
        self.key_alias = key_alias


def _make_logger(
    *,
    store: InMemoryEventStore | None = None,
    tracer: FakeEventTracer | None = None,
    clock: _Clock | None = None,
    mono: _MonoClock | None = None,
) -> tuple[FinopsLogger, InMemoryEventStore, FakeEventTracer, _Clock]:
    clk = clock or _Clock()
    st = store or InMemoryEventStore()
    tr = tracer or FakeEventTracer()
    logger = FinopsLogger(
        tracker=RequestTracker(),
        recorder=EventRecorder(st),
        tracer=tr,
        catalog=CATALOG,
        clock=clk,
        uuid_factory=_SeqUuid(),
        monotonic_clock=mono or _MonoClock(),
        enabled=True,
    )
    return logger, st, tr, clk


async def _run_success(logger: FinopsLogger, clock: _Clock, alias: str = "finrag--smoke") -> UUID:
    data: dict[str, Any] = {"model": "mock-primary", "metadata": {}}
    await logger.async_pre_call_hook(_FakeKey(alias), None, data, "acompletion")
    req_id = UUID(data["metadata"]["llmgate_request_id"])
    clock.advance(0.5)
    kwargs = {
        "litellm_params": {"metadata": data["metadata"]},
        "standard_logging_object": {
            "model_group": "mock-primary",
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "response_cost": 0.0001,
        },
    }
    await logger.async_log_success_event(kwargs, None, T0, clock.now)
    return req_id


def test_enqueue_ready_calls_tracer_emit_once_per_llm_event() -> None:
    logger, store, tracer, clock = _make_logger()
    id1 = asyncio.run(_run_success(logger, clock))
    id2 = asyncio.run(_run_success(logger, clock))
    clock.advance(2.0)

    logger._enqueue_ready(force=False)
    logger._recorder.drain()  # type: ignore[union-attr]

    assert len(store.events) == 2
    assert len(tracer.events) == 2
    assert {e.request_id for e in tracer.events} == {id1, id2}
    assert all(isinstance(e, LlmEvent) for e in tracer.events)


def test_pii_events_are_not_traced() -> None:
    logger, store, tracer, _clock = _make_logger()
    audit = AuditEvent(
        action="mask",
        counts={"ES_DNI": 1},
        value_hashes=("a" * 64,),
        call_type="acompletion",
    )
    logger._on_pii_event(audit, request_id=None, key_alias="finrag--smoke")
    logger._recorder.drain()  # type: ignore[union-attr]

    assert len(store.events) == 1
    assert isinstance(store.events[0], PiiEvent)
    assert tracer.events == []


def test_tracer_emit_failure_does_not_lose_db_row() -> None:
    failing_tracer = FakeEventTracer(emit_error=RuntimeError("tracer boom"))
    logger, store, _tracer, clock = _make_logger(tracer=failing_tracer)
    asyncio.run(_run_success(logger, clock))
    clock.advance(2.0)

    logger._enqueue_ready(force=False)
    logger._recorder.drain()  # type: ignore[union-attr]

    assert len(store.events) == 1


def test_db_store_failure_does_not_lose_trace() -> None:
    failing_store = InMemoryEventStore(failures=[StoreUnavailable("db down")])
    logger, _store, tracer, clock = _make_logger(store=failing_store)
    req_id = asyncio.run(_run_success(logger, clock))
    clock.advance(2.0)

    logger._enqueue_ready(force=False)
    logger._recorder.drain()  # type: ignore[union-attr]

    assert len(tracer.events) == 1
    assert tracer.events[0].request_id == req_id


def test_close_closes_recorder_before_tracer_within_five_seconds() -> None:
    calls: list[str] = []
    mono = _MonoClock(50.0)
    logger, _store, tracer, clock = _make_logger(
        tracer=FakeEventTracer(calls=calls),
        mono=mono,
    )
    original_close = logger._recorder.close  # type: ignore[union-attr]

    def tracked_recorder_close(timeout_s: float, clock_fn: Any = None) -> None:
        calls.append("recorder.close")
        mono.advance(1.2)
        original_close(timeout_s, clock_fn)

    logger._recorder.close = tracked_recorder_close  # type: ignore[method-assign, union-attr]
    asyncio.run(_run_success(logger, clock))
    asyncio.run(logger.async_close_proxy())

    assert calls == ["recorder.close", "emit", "close"] or calls == [
        "emit",
        "recorder.close",
        "close",
    ]
    assert calls.index("recorder.close") < calls.index("close")
    assert len(tracer.closed_timeouts) == 1
    timeout = tracer.closed_timeouts[0]
    assert 0.0 <= timeout <= 5.0
    assert timeout <= pytest.approx(5.0 - 1.2)


def test_close_tracer_error_does_not_break_shutdown() -> None:
    logger, _store, tracer, clock = _make_logger(
        tracer=FakeEventTracer(close_error=RuntimeError("close boom"))
    )
    asyncio.run(_run_success(logger, clock))
    asyncio.run(logger.async_close_proxy())
    assert tracer.calls.count("close") == 1


def test_from_env_both_empty_disables_tracing_without_warning(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mod.log_filter, "install", lambda: None)
    monkeypatch.setattr(mod.postgres_store, "build_engine", lambda **_kw: object())
    monkeypatch.setattr(mod, "load_catalog", lambda _path: CATALOG)
    env = {
        "LLMGATE_WRITER_PASSWORD": "pw-test-only",
        "PHOENIX_COLLECTOR_ENDPOINT": "",
        "PHOENIX_ADMIN_SECRET": "",
    }
    with caplog.at_level(logging.WARNING, logger="llmgate.finops"):
        logger = FinopsLogger.from_env(env)
    assert logger.enabled is True
    assert logger._tracer is None
    assert not any("phoenix" in r.getMessage().lower() for r in caplog.records)


@pytest.mark.parametrize(
    ("endpoint", "secret"),
    [
        ("http://phoenix:6006", ""),
        ("", "secret-phoenix-value"),
    ],
)
def test_from_env_partial_config_warns_without_values_and_disables_tracing(
    endpoint: str,
    secret: str,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mod.log_filter, "install", lambda: None)
    monkeypatch.setattr(mod.postgres_store, "build_engine", lambda **_kw: object())
    monkeypatch.setattr(mod, "load_catalog", lambda _path: CATALOG)
    env = {
        "LLMGATE_WRITER_PASSWORD": "pw-test-only",
        "PHOENIX_COLLECTOR_ENDPOINT": endpoint,
        "PHOENIX_ADMIN_SECRET": secret,
    }
    with caplog.at_level(logging.WARNING, logger="llmgate.finops"):
        logger = FinopsLogger.from_env(env)
    assert logger._tracer is None
    warnings = [r.getMessage() for r in caplog.records if "phoenix" in r.getMessage().lower()]
    assert len(warnings) == 1
    if endpoint:
        assert endpoint not in warnings[0]
    if secret:
        assert secret not in warnings[0]


def test_from_env_invalid_endpoint_scheme_warns_and_disables_tracing(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mod.log_filter, "install", lambda: None)
    monkeypatch.setattr(mod.postgres_store, "build_engine", lambda **_kw: object())
    monkeypatch.setattr(mod, "load_catalog", lambda _path: CATALOG)
    bad_endpoint = "ftp://phoenix:6006"
    admin_val = "dummy-phoenix-value"
    env = {
        "LLMGATE_WRITER_PASSWORD": "pw-test-only",
        "PHOENIX_COLLECTOR_ENDPOINT": bad_endpoint,
        "PHOENIX_ADMIN_SECRET": admin_val,
    }
    with caplog.at_level(logging.WARNING, logger="llmgate.finops"):
        logger = FinopsLogger.from_env(env)
    assert logger._tracer is None
    warnings = [r.getMessage() for r in caplog.records if "phoenix" in r.getMessage().lower()]
    assert len(warnings) == 1
    assert bad_endpoint not in warnings[0]
    assert admin_val not in warnings[0]


def test_from_env_valid_endpoint_and_secret_enables_phoenix_tracer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mod.log_filter, "install", lambda: None)
    monkeypatch.setattr(mod.postgres_store, "build_engine", lambda **_kw: object())
    monkeypatch.setattr(mod, "load_catalog", lambda _path: CATALOG)
    env = {
        "LLMGATE_WRITER_PASSWORD": "pw-test-only",
        "PHOENIX_COLLECTOR_ENDPOINT": "http://phoenix:6006",
        "PHOENIX_ADMIN_SECRET": "secret-phoenix-value",
    }
    logger = FinopsLogger.from_env(env)
    assert isinstance(logger._tracer, PhoenixTracer)
    logger._tracer.close(timeout_s=0.1)


def test_from_env_without_writer_password_does_not_enable_tracer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mod.log_filter, "install", lambda: None)
    env = {
        "LLMGATE_WRITER_PASSWORD": "",
        "PHOENIX_COLLECTOR_ENDPOINT": "http://phoenix:6006",
        "PHOENIX_ADMIN_SECRET": "secret-phoenix-value",
    }
    logger = FinopsLogger.from_env(env)
    assert logger.enabled is False
    assert logger._tracer is None
