"""Adaptador OpenTelemetry para enviar trazas filtradas a Phoenix local (Fase 3 · T6)."""

import contextlib
import logging
import secrets
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from opentelemetry.exporter.otlp.proto.http.trace_exporter import Compression, OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import SpanContext, Status, StatusCode, TraceFlags

from llmgate.finops.domain.event import LlmEvent

LOGGER_NAME = "llmgate.finops"
SERVICE_NAME = "llmgate"
SPAN_NAME = "llm_request"
MAX_QUEUE_SIZE = 1000
MAX_EXPORT_BATCH_SIZE = 512
MAX_REQUEST_SIZE_BYTES = 64 * 1024 * 1024
EXPORT_TIMEOUT_S = 2.0
LOSS_WARNING_INTERVAL_S = 60.0

ALLOWED_ATTRIBUTES: frozenset[str] = frozenset(
    {
        "openinference.span.kind",
        "llm.model_name",
        "llmgate.model_requested",
        "llm.token_count.prompt",
        "llm.token_count.completion",
        "llm.token_count.total",
        "llm.cost.total",
        "llmgate.latency_ms",
        "llmgate.status",
        "llmgate.fallback_used",
    }
)

_OTEL_LOGGER_NAMES = (
    "opentelemetry.exporter.otlp.proto.http.trace_exporter",
    "opentelemetry.exporter.otlp.common.http",
    "opentelemetry.sdk.trace.export",
    "opentelemetry.sdk._shared_internal",
)

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_logger = logging.getLogger(LOGGER_NAME)


def _silence_otel_loggers() -> None:
    """Silencia solo los loggers de los módulos de OpenTelemetry usados aquí."""
    for name in _OTEL_LOGGER_NAMES:
        otel_logger = logging.getLogger(name)
        otel_logger.setLevel(logging.CRITICAL + 1)
        otel_logger.propagate = False


def _to_unix_nano(dt: datetime) -> int:
    delta = dt.astimezone(UTC) - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000_000 + delta.microseconds * 1_000


def _new_span_id() -> int:
    span_id = secrets.randbits(64)
    while span_id == 0:
        span_id = secrets.randbits(64)
    return span_id


def _build_attributes(event: LlmEvent) -> dict[str, str | bool | int | float]:
    """Construye la lista blanca exacta de atributos omitiendo cualquier campo nulo."""
    attrs: dict[str, str | bool | int | float] = {
        "openinference.span.kind": "EMBEDDING" if event.call_type == "embedding" else "LLM",
        "llm.model_name": (
            event.model_served if event.model_served is not None else event.model_requested
        ),
        "llmgate.model_requested": event.model_requested,
        "llmgate.status": event.status,
        "llmgate.fallback_used": event.fallback_used,
    }
    if event.input_tokens is not None:
        attrs["llm.token_count.prompt"] = event.input_tokens
    if event.output_tokens is not None:
        attrs["llm.token_count.completion"] = event.output_tokens
    if event.input_tokens is not None and event.output_tokens is not None:
        attrs["llm.token_count.total"] = event.input_tokens + event.output_tokens
    if event.cost_usd is not None:
        attrs["llm.cost.total"] = float(event.cost_usd)
    if event.latency_ms is not None:
        attrs["llmgate.latency_ms"] = event.latency_ms
    return attrs


class _CountingExporter(SpanExporter):
    """Envuelve el exportador OTLP para contar resultados sin filtrar errores ni secretos."""

    def __init__(
        self,
        inner: SpanExporter,
        on_result: Callable[[int, bool], None],
    ) -> None:
        self._inner = inner
        self._on_result = on_result

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        count = len(spans)
        try:
            result = self._inner.export(spans)
            ok = result == SpanExportResult.SUCCESS
        except Exception:
            ok = False
        self._on_result(count, ok)
        return SpanExportResult.SUCCESS if ok else SpanExportResult.FAILURE

    def shutdown(self) -> None:
        with contextlib.suppress(Exception):
            self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        try:
            return bool(self._inner.force_flush(timeout_millis))
        except Exception:
            return False


class PhoenixTracer:
    """Emisor OTLP/HTTP privado hacia Phoenix local sin tocar el proveedor global."""

    def __init__(
        self,
        *,
        endpoint: str,
        token: str,
        max_queue_size: int = MAX_QUEUE_SIZE,
        export_timeout_s: float = EXPORT_TIMEOUT_S,
        schedule_delay_millis: float = 1000.0,
        loss_warning_interval_s: float = LOSS_WARNING_INTERVAL_S,
        monotonic_clock: Callable[[], float] | None = None,
    ) -> None:
        _silence_otel_loggers()
        self._lock = threading.Lock()
        self._emitted = 0
        self._delivered = 0
        self._failed = 0
        self._lost_after_close = 0
        self._last_reported_loss = 0
        self._last_loss_warning_at: float | None = None
        self._closed = False
        self._close_finished = False
        self._loss_warning_interval_s = loss_warning_interval_s
        self._monotonic_clock: Callable[[], float] = monotonic_clock or time.monotonic

        self._resource = Resource(
            attributes={
                "service.name": SERVICE_NAME,
                "openinference.project.name": SERVICE_NAME,
            }
        )

        trace_endpoint = f"{endpoint.rstrip('/')}/v1/traces"
        auth_headers = {
            "content-type": "application/x-protobuf",
            "authorization": f"Bearer {token}",
        }
        exporter = OTLPSpanExporter(
            endpoint=trace_endpoint,
            headers={"authorization": f"Bearer {token}"},
            timeout=export_timeout_s,
            compression=Compression.NoCompression,
            max_request_size=MAX_REQUEST_SIZE_BYTES,
        )
        # El SDK mezcla OTEL_EXPORTER_OTLP_HEADERS con las cabeceras explícitas.
        # Sustituimos el mapa final para que ninguna variable externa decida.
        exporter._client._headers = auth_headers

        wrapped = _CountingExporter(exporter, self._on_export_result)
        self._processor = BatchSpanProcessor(
            span_exporter=wrapped,
            max_queue_size=max_queue_size,
            schedule_delay_millis=schedule_delay_millis,
            max_export_batch_size=min(MAX_EXPORT_BATCH_SIZE, max_queue_size),
            export_timeout_millis=export_timeout_s * 1000.0,
        )

    @property
    def lost_count(self) -> int:
        with self._lock:
            return self._current_lost_locked()

    def _current_lost_locked(self) -> int:
        if self._close_finished:
            return max(0, self._emitted - self._delivered)
        return self._failed + self._lost_after_close

    def _on_export_result(self, count: int, ok: bool) -> None:
        with self._lock:
            if self._close_finished:
                # Tras agotar el tiempo de close, los spans pendientes ya cuentan como perdidos.
                return
            if ok:
                self._delivered += count
            else:
                self._failed += count
        if not ok:
            self._maybe_warn_losses(force=False)

    def _maybe_warn_losses(self, *, force: bool) -> None:
        with self._lock:
            total = self._current_lost_locked()
            if total <= self._last_reported_loss:
                return
            now_mono = self._monotonic_clock()
            if (
                not force
                and self._last_loss_warning_at is not None
                and (now_mono - self._last_loss_warning_at) < self._loss_warning_interval_s
            ):
                return
            self._last_reported_loss = total
            self._last_loss_warning_at = now_mono
        _logger.warning("llmgate_traces_lost total=%d", total)

    def _to_span(self, event: LlmEvent) -> ReadableSpan:
        end_ns = _to_unix_nano(event.occurred_at)
        start_ns = end_ns - event.latency_ms * 1_000_000 if event.latency_ms is not None else end_ns
        status = Status(StatusCode.OK) if event.status == "success" else Status(StatusCode.ERROR)
        context = SpanContext(
            trace_id=event.request_id.int,
            span_id=_new_span_id(),
            is_remote=False,
            trace_flags=TraceFlags(TraceFlags.SAMPLED),
        )
        return ReadableSpan(
            name=SPAN_NAME,
            context=context,
            parent=None,
            resource=self._resource,
            attributes=_build_attributes(event),
            events=(),
            links=(),
            status=status,
            start_time=start_ns,
            end_time=end_ns,
        )

    def emit(self, event: LlmEvent) -> None:
        """Entrega un span raíz al procesador en cola sin bloquear ni lanzar."""
        try:
            with self._lock:
                self._emitted += 1
                if self._closed:
                    self._lost_after_close += 1
                    return
                span = self._to_span(event)
                self._processor.on_end(span)
        except Exception:
            with self._lock:
                if not self._close_finished:
                    self._failed += 1

    def close(self, timeout_s: float = EXPORT_TIMEOUT_S) -> None:
        """Cierra el procesador en un hilo daemon esperando como máximo `timeout_s`."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        try:
            with contextlib.suppress(Exception):
                worker = threading.Thread(target=self._processor.shutdown, daemon=True)
                worker.start()
                worker.join(timeout=max(0.0, timeout_s))
        finally:
            with self._lock:
                self._close_finished = True
        self._maybe_warn_losses(force=True)
