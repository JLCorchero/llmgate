"""Tests del adaptador `PhoenixTracer` con servidor OTLP/protobuf local (Fase 3 · T6 · ROJO)."""

import inspect
import logging
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from uuid import UUID

import pytest
from opentelemetry import trace
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.trace.v1.trace_pb2 import Status

from llmgate.finops.adapters.phoenix_tracer import ALLOWED_ATTRIBUTES, PhoenixTracer
from llmgate.finops.domain.event import STATUSES, LlmEvent
from llmgate.finops.fakes import FakeEventTracer
from llmgate.finops.ports import EventTracer

TOKEN = "tok-phoenix-test-local"  # noqa: S105
SEEDED_ERROR_BODY = "PROVIDER_SECRET_ERR_BODY_991"
T_END = datetime(2026, 12, 20, 12, 0, 5, 250_000, tzinfo=UTC)
# Aritmética entera: en coma flotante se pierden 128 ns.
T_END_NS = int(T_END.timestamp()) * 1_000_000_000 + T_END.microsecond * 1_000


class _MonoClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@dataclass
class _CapturedRequest:
    path: str
    headers: dict[str, str]
    payload: ExportTraceServiceRequest


@dataclass
class _OtlpState:
    status_code: int = 200
    response_body: bytes = b""
    release_event: threading.Event | None = None
    requests: list[_CapturedRequest] = field(default_factory=list)
    request_arrived: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def endpoint_path_list(self) -> list[str]:
        with self.lock:
            return [req.path for req in self.requests]

    def all_spans(self) -> list[tuple[dict[str, Any], Any]]:
        """Devuelve pares (atributos_del_recurso, span_pb) recibidos."""
        pairs: list[tuple[dict[str, Any], Any]] = []
        with self.lock:
            for req in self.requests:
                for res_span in req.payload.resource_spans:
                    res_attrs = _kv_to_dict(res_span.resource.attributes)
                    for scope_span in res_span.scope_spans:
                        for span in scope_span.spans:
                            pairs.append((res_attrs, span))
        return pairs


def _kv_to_dict(attributes: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for kv in attributes:
        kind = kv.value.WhichOneof("value")
        if kind == "string_value":
            out[kv.key] = kv.value.string_value
        elif kind == "bool_value":
            out[kv.key] = kv.value.bool_value
        elif kind == "int_value":
            out[kv.key] = kv.value.int_value
        elif kind == "double_value":
            out[kv.key] = kv.value.double_value
        else:
            out[kv.key] = None
    return out


@contextmanager
def _local_otlp_server(
    *,
    status_code: int = 200,
    response_body: bytes = b"",
    block: bool = False,
) -> Iterator[tuple[str, _OtlpState]]:
    release = threading.Event() if block else None
    state = _OtlpState(
        status_code=status_code,
        response_body=response_body,
        release_event=release,
    )

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            msg = ExportTraceServiceRequest()
            if not self.headers.get("Content-Encoding"):
                msg.ParseFromString(raw)
            headers = {k.lower(): v for k, v in self.headers.items()}
            with state.lock:
                state.requests.append(_CapturedRequest(self.path, headers, msg))
            state.request_arrived.set()
            if state.release_event is not None:
                state.release_event.wait(timeout=10.0)
            try:
                self.send_response(state.status_code)
                self.send_header("Content-Type", "application/x-protobuf")
                self.send_header("Content-Length", str(len(state.response_body)))
                self.end_headers()
                if state.response_body:
                    self.wfile.write(state.response_body)
            except OSError:
                pass

        def log_message(self, format: str, *args: object) -> None:
            _ = (format, args)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", state
    finally:
        if release is not None:
            release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


def _closed_local_endpoint() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}"


def _make_event(**overrides: object) -> LlmEvent:
    base: dict[str, object] = {
        "origin": "simulated",
        "provenance": "smoke",
        "request_id": UUID("12345678-1234-5678-1234-567812345678"),
        "occurred_at": T_END,
        "project": "finrag",
        "call_type": "chat",
        "model_requested": "mock-primary",
        "model_served": "mock-primary",
        "status": "success",
        "input_tokens": 12,
        "output_tokens": 8,
        "cost_usd": Decimal("0.000125"),
        "latency_ms": 250,
        "fallback_used": False,
        "error_category": None,
    }
    base.update(overrides)
    return LlmEvent(**base)  # type: ignore[arg-type]


def test_event_tracer_protocol_methods_and_fake() -> None:
    assert "emit" in inspect.getmembers(EventTracer) or hasattr(EventTracer, "emit")
    assert hasattr(EventTracer, "close")
    fake = FakeEventTracer()
    event = _make_event()
    fake.emit(event)
    fake.close(1.5)
    assert fake.events == [event]
    assert fake.closed_timeouts == [1.5]
    assert hasattr(PhoenixTracer, "emit")
    assert hasattr(PhoenixTracer, "close")


def test_emits_single_root_span_with_exact_whitelist_attributes_and_resource() -> None:
    event = _make_event()
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(
            endpoint=endpoint,
            token=TOKEN,
            schedule_delay_millis=50.0,
        )
        tracer.emit(event)
        tracer.close(timeout_s=2.0)

        assert state.endpoint_path_list == ["/v1/traces"]
        assert state.requests[0].headers.get("authorization") == f"Bearer {TOKEN}"

        spans = state.all_spans()
        assert len(spans) == 1
        res_attrs, span = spans[0]
        assert res_attrs == {
            "service.name": "llmgate",
            "openinference.project.name": "llmgate",
        }
        assert span.name == "llm_request"
        assert int.from_bytes(span.trace_id, "big") == event.request_id.int
        assert span.parent_span_id == b""
        assert len(span.span_id) == 8 and any(span.span_id)
        assert not span.events
        assert not span.links
        assert span.status.code == Status.STATUS_CODE_OK

        attrs = _kv_to_dict(span.attributes)
        assert set(attrs) == ALLOWED_ATTRIBUTES
        assert attrs["openinference.span.kind"] == "LLM"
        assert attrs["llm.model_name"] == "mock-primary"
        assert attrs["llmgate.model_requested"] == "mock-primary"
        assert attrs["llm.token_count.prompt"] == 12
        assert attrs["llm.token_count.completion"] == 8
        assert attrs["llm.token_count.total"] == 20
        assert attrs["llm.cost.total"] == pytest.approx(0.000125)
        assert attrs["llmgate.latency_ms"] == 250
        assert attrs["llmgate.status"] == "success"
        assert attrs["llmgate.fallback_used"] is False


def test_span_timestamps_derived_from_occurred_at_and_latency() -> None:
    event_with_latency = _make_event(occurred_at=T_END, latency_ms=250)
    event_without_latency = _make_event(
        request_id=UUID(int=2),
        occurred_at=T_END,
        latency_ms=None,
    )
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=50.0)
        tracer.emit(event_with_latency)
        tracer.emit(event_without_latency)
        tracer.close(timeout_s=2.0)

        spans = {int.from_bytes(s.trace_id, "big"): s for _, s in state.all_spans()}
        assert len(spans) == 2

        span_a = spans[event_with_latency.request_id.int]
        assert span_a.end_time_unix_nano == T_END_NS
        assert span_a.start_time_unix_nano == T_END_NS - 250 * 1_000_000

        span_b = spans[event_without_latency.request_id.int]
        assert span_b.end_time_unix_nano == T_END_NS
        assert span_b.start_time_unix_nano == T_END_NS


def test_embedding_call_type_uses_embedding_span_kind() -> None:
    event = _make_event(call_type="embedding", model_requested="mock-embed", model_served=None)
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=50.0)
        tracer.emit(event)
        tracer.close(timeout_s=2.0)

        spans = state.all_spans()
        assert len(spans) == 1
        attrs = _kv_to_dict(spans[0][1].attributes)
        assert attrs["openinference.span.kind"] == "EMBEDDING"
        assert attrs["llm.model_name"] == "mock-embed"
        assert attrs["llmgate.model_requested"] == "mock-embed"


def test_fallback_uses_served_model_and_keeps_requested_model() -> None:
    event = _make_event(
        model_requested="mock-primary",
        model_served="mock-secondary",
        fallback_used=True,
        error_category="unavailable",
    )
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=50.0)
        tracer.emit(event)
        tracer.close(timeout_s=2.0)

        spans = state.all_spans()
        assert len(spans) == 1
        attrs = _kv_to_dict(spans[0][1].attributes)
        assert attrs["llm.model_name"] == "mock-secondary"
        assert attrs["llmgate.model_requested"] == "mock-primary"
        assert attrs["llmgate.fallback_used"] is True
        assert "error_category" not in attrs


@pytest.mark.parametrize("status", sorted(STATUSES))
def test_all_statuses_map_span_status_and_model_fallback(status: str) -> None:
    event = _make_event(
        status=status,
        model_requested="mock-primary",
        model_served=None if status != "success" else "mock-secondary",
        error_category="unavailable" if status == "provider_error" else None,
    )
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=50.0)
        tracer.emit(event)
        tracer.close(timeout_s=2.0)

        spans = state.all_spans()
        assert len(spans) == 1
        span = spans[0][1]
        if status == "success":
            assert span.status.code == Status.STATUS_CODE_OK
        else:
            assert span.status.code == Status.STATUS_CODE_ERROR
            assert span.status.message == ""
        attrs = _kv_to_dict(span.attributes)
        assert attrs["llmgate.status"] == status
        expected_model = "mock-secondary" if status == "success" else "mock-primary"
        assert attrs["llm.model_name"] == expected_model


def test_null_fields_are_omitted_never_sent_as_zero() -> None:
    event = _make_event(
        model_served=None,
        input_tokens=None,
        output_tokens=None,
        cost_usd=None,
        latency_ms=None,
        status="provider_error",
        error_category="timeout",
    )
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=50.0)
        tracer.emit(event)
        tracer.close(timeout_s=2.0)

        spans = state.all_spans()
        assert len(spans) == 1
        attrs = _kv_to_dict(spans[0][1].attributes)
        for absent in (
            "llm.token_count.prompt",
            "llm.token_count.completion",
            "llm.token_count.total",
            "llm.cost.total",
            "llmgate.latency_ms",
        ):
            assert absent not in attrs
        assert set(attrs) <= ALLOWED_ATTRIBUTES


@pytest.mark.parametrize(
    ("input_tokens", "output_tokens", "present_key", "absent_key"),
    [
        (10, None, "llm.token_count.prompt", "llm.token_count.completion"),
        (None, 5, "llm.token_count.completion", "llm.token_count.prompt"),
    ],
)
def test_partial_tokens_omit_total(
    input_tokens: int | None,
    output_tokens: int | None,
    present_key: str,
    absent_key: str,
) -> None:
    event = _make_event(input_tokens=input_tokens, output_tokens=output_tokens)
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=50.0)
        tracer.emit(event)
        tracer.close(timeout_s=2.0)

        spans = state.all_spans()
        assert len(spans) == 1
        attrs = _kv_to_dict(spans[0][1].attributes)
        assert present_key in attrs
        assert absent_key not in attrs
        assert "llm.token_count.total" not in attrs


def test_decimal_cost_is_exported_as_float_and_zero_cost_is_preserved() -> None:
    paid = _make_event(request_id=UUID(int=10), cost_usd=Decimal("0.000125"))
    free = _make_event(request_id=UUID(int=11), cost_usd=Decimal("0"), status="budget_exceeded")
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=50.0)
        tracer.emit(paid)
        tracer.emit(free)
        tracer.close(timeout_s=2.0)

        by_id = {
            int.from_bytes(s.trace_id, "big"): _kv_to_dict(s.attributes)
            for _, s in state.all_spans()
        }
        assert len(by_id) == 2
        assert by_id[paid.request_id.int]["llm.cost.total"] == pytest.approx(0.000125)
        assert "llm.cost.total" in by_id[free.request_id.int]
        assert by_id[free.request_id.int]["llm.cost.total"] == 0.0


def test_hostile_otel_env_vars_do_not_affect_tracer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_SERVICE_NAME", "hostile-service")
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "env=hostile,extra=leak")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "x-hostile=1,authorization=Bearer wrong")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://127.0.0.1:9/bad")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER", "always_off")
    monkeypatch.setenv("OTEL_ATTRIBUTE_COUNT_LIMIT", "1")
    monkeypatch.setenv("OTEL_SPAN_ATTRIBUTE_COUNT_LIMIT", "1")
    monkeypatch.setenv("OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT", "1")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_COMPRESSION", "gzip")

    event = _make_event()
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=50.0)
        tracer.emit(event)
        tracer.close(timeout_s=2.0)

        assert state.endpoint_path_list == ["/v1/traces"]
        headers = state.requests[0].headers
        assert headers.get("authorization") == f"Bearer {TOKEN}"
        assert "x-hostile" not in headers

        spans = state.all_spans()
        assert len(spans) == 1
        res_attrs, span = spans[0]
        assert res_attrs == {
            "service.name": "llmgate",
            "openinference.project.name": "llmgate",
        }
        attrs = _kv_to_dict(span.attributes)
        assert set(attrs) == ALLOWED_ATTRIBUTES
        assert attrs["llm.model_name"] == "mock-primary"


def test_private_provider_does_not_touch_global_provider_or_active_context() -> None:
    provider_before = trace.get_tracer_provider()
    span_before = trace.get_current_span()
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=50.0)
        tracer.emit(_make_event())
        assert trace.get_tracer_provider() is provider_before
        assert trace.get_current_span() is span_before
        tracer.close(timeout_s=2.0)
        assert len(state.all_spans()) == 1
    assert trace.get_tracer_provider() is provider_before
    assert trace.get_current_span() is span_before


def test_unreachable_server_counts_lost_and_warns_without_leaking_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    endpoint = _closed_local_endpoint()
    with caplog.at_level(logging.WARNING):
        tracer = PhoenixTracer(
            endpoint=endpoint,
            token=TOKEN,
            export_timeout_s=1.0,
            schedule_delay_millis=50.0,
            monotonic_clock=_MonoClock(),
        )
        tracer.emit(_make_event(request_id=UUID(int=20)))
        tracer.emit(_make_event(request_id=UUID(int=21)))
        tracer.close(timeout_s=2.0)

    assert tracer.lost_count == 2
    messages = [r.getMessage() for r in caplog.records]
    assert any("llmgate_traces_lost total=2" in msg for msg in messages)
    joined = "\n".join(messages)
    assert endpoint not in joined
    assert TOKEN not in joined
    assert not any(r.name.startswith("opentelemetry") for r in caplog.records)


@pytest.mark.parametrize("status_code", [401, 500])
def test_http_error_responses_count_lost_and_suppress_seeded_body(
    status_code: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with (
        _local_otlp_server(
            status_code=status_code,
            response_body=SEEDED_ERROR_BODY.encode("utf-8"),
        ) as (endpoint, _state),
        caplog.at_level(logging.WARNING),
    ):
        tracer = PhoenixTracer(
            endpoint=endpoint,
            token=TOKEN,
            export_timeout_s=1.0,
            schedule_delay_millis=50.0,
            monotonic_clock=_MonoClock(),
        )
        tracer.emit(_make_event(request_id=UUID(int=30)))
        tracer.close(timeout_s=2.0)

    assert tracer.lost_count == 1
    joined = "\n".join(r.getMessage() for r in caplog.records)
    assert "llmgate_traces_lost total=" in joined
    assert SEEDED_ERROR_BODY not in joined
    assert endpoint not in joined
    assert TOKEN not in joined
    assert not any(r.name.startswith("opentelemetry") for r in caplog.records)


def _wait_until(condition: Callable[[], bool], timeout_s: float = 5.0) -> None:
    """Sondeo acotado; la aserción posterior informa si no se cumple."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline and not condition():
        time.sleep(0.01)


def _loss_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "llmgate_traces_lost" in r.getMessage()]


def test_loss_warning_is_rate_limited_and_close_reports_the_rest(
    caplog: pytest.LogCaptureFixture,
) -> None:
    mono = _MonoClock(100.0)
    with caplog.at_level(logging.WARNING):
        tracer = PhoenixTracer(
            endpoint=_closed_local_endpoint(),
            token=TOKEN,
            export_timeout_s=0.2,
            schedule_delay_millis=10.0,
            loss_warning_interval_s=60.0,
            monotonic_clock=mono,
        )
        tracer.emit(_make_event(request_id=UUID(int=40)))
        _wait_until(lambda: len(_loss_warnings(caplog)) == 1)
        assert _loss_warnings(caplog) == ["llmgate_traces_lost total=1"]

        mono.advance(59.0)  # Antes del minuto: se cuenta, pero no se avisa.
        tracer.emit(_make_event(request_id=UUID(int=41)))
        _wait_until(lambda: tracer.lost_count == 2)
        assert tracer.lost_count == 2
        assert len(_loss_warnings(caplog)) == 1

        mono.advance(1.0)
        tracer.emit(_make_event(request_id=UUID(int=42)))
        _wait_until(lambda: len(_loss_warnings(caplog)) == 2)
        assert _loss_warnings(caplog)[1:] == ["llmgate_traces_lost total=3"]

        tracer.emit(_make_event(request_id=UUID(int=43)))
        tracer.close(timeout_s=2.0)
        # El cierre avisa de lo que falte por informar, sin esperar al minuto.
        assert _loss_warnings(caplog)[2:] == ["llmgate_traces_lost total=4"]


def test_full_queue_drops_are_counted_and_never_block_emit(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with _local_otlp_server(block=True) as (endpoint, state), caplog.at_level(logging.WARNING):
        tracer = PhoenixTracer(
            endpoint=endpoint,
            token=TOKEN,
            max_queue_size=5,
            export_timeout_s=5.0,
            schedule_delay_millis=10.0,
        )
        started = time.monotonic()
        for n in range(50):
            tracer.emit(_make_event(request_id=UUID(int=100 + n)))
        assert time.monotonic() - started < 0.5
        assert state.request_arrived.wait(timeout=5.0)
        assert state.release_event is not None
        state.release_event.set()
        tracer.close(timeout_s=5.0)
        delivered = len(state.all_spans())

    # Como mucho llegan el lote en vuelo (5) y la cola (5); el resto se descartó por cola llena.
    assert 0 < delivered <= 10
    assert tracer.lost_count == 50 - delivered
    assert not any(r.name.startswith("opentelemetry") for r in caplog.records)


def test_emit_after_close_is_counted_and_second_close_is_harmless() -> None:
    with _local_otlp_server() as (endpoint, state):
        tracer = PhoenixTracer(endpoint=endpoint, token=TOKEN, schedule_delay_millis=10.0)
        tracer.emit(_make_event())
        tracer.close(timeout_s=2.0)
        tracer.emit(_make_event(request_id=UUID(int=60)))
        tracer.close(timeout_s=2.0)

        assert len(state.all_spans()) == 1
        assert tracer.lost_count == 1


def test_stalled_server_emit_returns_immediately_and_close_respects_timeout() -> None:
    with _local_otlp_server(block=True) as (endpoint, _state):
        tracer = PhoenixTracer(
            endpoint=endpoint,
            token=TOKEN,
            export_timeout_s=1.0,
            schedule_delay_millis=50.0,
        )
        t0 = time.monotonic()
        tracer.emit(_make_event(request_id=UUID(int=50)))
        emit_elapsed = time.monotonic() - t0
        assert emit_elapsed < 0.5

        t1 = time.monotonic()
        tracer.close(timeout_s=0.5)
        close_elapsed = time.monotonic() - t1
        assert close_elapsed < 1.0
        assert tracer.lost_count == 1
