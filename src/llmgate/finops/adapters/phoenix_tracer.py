"""Adaptador OpenTelemetry para enviar trazas filtradas a Phoenix local (Fase 3 · T6)."""

from collections.abc import Callable

from llmgate.finops.domain.event import LlmEvent

LOGGER_NAME = "llmgate.finops"
SERVICE_NAME = "llmgate"
SPAN_NAME = "llm_request"
MAX_QUEUE_SIZE = 1000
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


class PhoenixTracer:
    """Stub mínimo para la entrega en rojo de T6; no abre conexiones ni emite trazas."""

    def __init__(
        self,
        *,
        endpoint: str,
        token: str,
        max_queue_size: int = MAX_QUEUE_SIZE,
        export_timeout_s: float = EXPORT_TIMEOUT_S,
        schedule_delay_millis: float = 5000.0,
        loss_warning_interval_s: float = LOSS_WARNING_INTERVAL_S,
        monotonic_clock: Callable[[], float] | None = None,
    ) -> None:
        _ = (
            endpoint,
            token,
            max_queue_size,
            export_timeout_s,
            schedule_delay_millis,
            loss_warning_interval_s,
            monotonic_clock,
        )
        self.lost_count = 0

    def emit(self, event: LlmEvent) -> None:
        """Stub: no emite el span todavía."""
        _ = event

    def close(self, timeout_s: float = EXPORT_TIMEOUT_S) -> None:
        """Stub: no cierra ni vacía nada todavía."""
        _ = timeout_s
