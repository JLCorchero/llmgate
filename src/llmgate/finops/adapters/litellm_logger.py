"""Adaptador de CustomLogger de LiteLLM para registrar eventos FinOps (Fase 3 · T3a.2)."""

import asyncio
import contextlib
import logging
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from litellm.integrations.custom_logger import CustomLogger

from llmgate.finops.adapters import log_filter, postgres_store
from llmgate.finops.adapters.phoenix_tracer import PhoenixTracer
from llmgate.finops.adapters.proxy_catalog import load_catalog
from llmgate.finops.application.recorder import EventRecorder
from llmgate.finops.application.tracker import DEFAULT_MAX_ACTIVE, FinalNotice, RequestTracker
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.event import EventRejected, build_event
from llmgate.finops.domain.pii_event import build_pii_event
from llmgate.finops.ports import EventTracer
from llmgate.pii.audit import AuditEvent, register_request_sink

REQUEST_ID_KEY = "llmgate_request_id"
LOGGER_NAME = "llmgate.finops"
DEFAULT_DB_HOST = "postgres"
DEFAULT_PROXY_CONFIG = "/app/config.yaml"
LOSS_WARNING_INTERVAL_S = 60.0
CLOSE_DEADLINE_S = 3.0
TOTAL_CLOSE_DEADLINE_S = 4.5
MAX_CAUSE_DEPTH = 5

_logger = logging.getLogger(LOGGER_NAME)


def _normalize_call_type(raw: object) -> str:
    if raw in ("acompletion", "completion"):
        return "chat"
    if raw in ("aembedding", "embedding", "embeddings"):
        return "embedding"
    return "other"


def _parse_uuid(value: object) -> UUID | None:
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        with contextlib.suppress(ValueError):
            return UUID(value)
    return None


def _extract_request_id(container: object) -> UUID | None:
    if not isinstance(container, Mapping):
        return None
    return _parse_uuid(container.get(REQUEST_ID_KEY))


def _extract_alias(user_api_key_dict: Any) -> str | None:
    alias = getattr(user_api_key_dict, "key_alias", None)
    return alias if isinstance(alias, str) and alias else None


def _mro_names(exc: object) -> set[str]:
    return {cls.__name__ for cls in type(exc).__mro__}


def _int_code(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _status_code(exc: object) -> int | None:
    for attr in ("status_code", "code"):
        code = _int_code(getattr(exc, attr, None))
        if code is not None:
            return code
    return None


def _error_category(exc: object) -> str:
    if exc is None:
        return "other"
    names = _mro_names(exc)
    code = _status_code(exc)
    if names & {"Timeout", "TimeoutException"} or code == 408:
        return "timeout"
    if "RateLimitError" in names or code == 429:
        return "rate_limited"
    # `TransportError` es la base de httpx: cortes de red del proveedor, sin código HTTP.
    if names & {"APIConnectionError", "TransportError"}:
        return "connection"
    if code is not None and code >= 500:
        return "unavailable"
    return "other"


def _is_mid_stream_cut(exc: BaseException | None) -> bool:
    """Corte con la respuesta ya empezada.

    El proxy sustituye `MidStreamFallbackError` por el error original y lo deja como causa.
    """
    for _ in range(MAX_CAUSE_DEPTH):
        if exc is None:
            return False
        if "MidStreamFallbackError" in _mro_names(exc):
            return getattr(exc, "is_pre_first_chunk", True) is False
        exc = exc.__cause__
    return False


def _is_positive(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _interrupted_notice(data: Mapping[str, object], now: datetime, category: str) -> FinalNotice:
    """Coste estimado del corte; el detalle solo si es del modelo que generó ese coste."""
    cost = data.get("response_cost")
    slo = data.get("standard_logging_object")
    detail = slo if isinstance(slo, Mapping) and _is_positive(slo.get("response_cost")) else {}
    served = detail.get("model_group")
    return FinalNotice(
        status="provider_interrupted",
        ended_at=now,
        model_served=served if isinstance(served, str) else None,
        input_tokens=detail.get("prompt_tokens"),
        output_tokens=detail.get("completion_tokens"),
        cost_usd=cost if _is_positive(cost) else None,
        category=category,
    )


def _post_call_status(exc: BaseException) -> str:
    names = _mro_names(exc)
    code = _status_code(exc)
    if "BudgetExceededError" in names:
        return "budget_exceeded"
    if "PiiBlockedError" in names:
        return "pii_blocked"
    if code == 499:
        return "client_closed"
    if _is_mid_stream_cut(exc):
        return "provider_interrupted"
    if code in (400, 404, 413, 422):
        return "invalid_request"
    return "provider_error"


def _to_utc(value: object, fallback: datetime) -> datetime:
    if isinstance(value, datetime):
        # Sin zona, `astimezone` interpreta la hora como local, que es como la da LiteLLM.
        return value.astimezone(UTC)
    return fallback


class FinopsLogger(CustomLogger):
    """Callback de LiteLLM Proxy que correlaciona peticiones y las encola fuera de línea."""

    def __init__(
        self,
        *,
        tracker: RequestTracker | None = None,
        recorder: EventRecorder | None = None,
        tracer: EventTracer | None = None,
        catalog: ModelCatalog | None = None,
        clock: Callable[[], datetime] | None = None,
        uuid_factory: Callable[[], UUID] | None = None,
        monotonic_clock: Callable[[], float] | None = None,
        enabled: bool = True,
        poll_interval_s: float = 0.5,
    ) -> None:
        super().__init__()
        self._tracker = tracker
        self._recorder = recorder
        self._tracer = tracer
        self._catalog = catalog or ModelCatalog({})
        self._clock: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))
        self._uuid_factory: Callable[[], UUID] = uuid_factory or uuid4
        self._monotonic_clock: Callable[[], float] = monotonic_clock or time.monotonic
        self.enabled = enabled
        self._poll_interval_s = poll_interval_s
        self._lock = threading.Lock()
        self._request_models: OrderedDict[UUID, str] = OrderedDict()
        self._max_models = getattr(tracker, "_max_active", DEFAULT_MAX_ACTIVE)
        self._rejected_count = 0
        self._last_reported_loss = 0
        self._last_loss_warning_at: float | None = None
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        if self.enabled and self._tracker is not None and self._recorder is not None:
            register_request_sink(self._on_pii_event)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "FinopsLogger":
        """Construye la instancia desde el entorno sin abrir conexiones en el import."""
        log_filter.install()
        source = os.environ if environ is None else environ
        password = source.get("LLMGATE_WRITER_PASSWORD", "").strip()
        if not password:
            _logger.warning("llmgate_finops_disabled reason=missing_writer_password")
            return cls(enabled=False)
        host = source.get("LLMGATE_DB_HOST", DEFAULT_DB_HOST).strip() or DEFAULT_DB_HOST
        config_path = (
            source.get("LLMGATE_PROXY_CONFIG", DEFAULT_PROXY_CONFIG).strip() or DEFAULT_PROXY_CONFIG
        )
        catalog = load_catalog(config_path)
        engine = postgres_store.build_engine(host=host, password=password)
        store = postgres_store.PostgresEventStore(engine)
        recorder = EventRecorder(store)
        tracker = RequestTracker()
        tracer = _build_tracer_from_env(source)
        return cls(tracker=tracker, recorder=recorder, tracer=tracer, catalog=catalog, enabled=True)

    def _on_pii_event(
        self,
        event: AuditEvent,
        request_id: str | None,
        key_alias: str | None,
    ) -> None:
        if not self.enabled or self._tracker is None or self._recorder is None:
            return
        try:
            parsed_id = _parse_uuid(request_id)
            with self._lock:
                if parsed_id is not None and self._tracker.is_active(parsed_id):
                    final_id = parsed_id
                    model = self._request_models.get(parsed_id)
                else:
                    final_id = self._uuid_factory()
                    model = None
            origin = self._catalog.origin_of(model)
            raw: dict[str, object] = {
                "request_id": final_id,
                "occurred_at": self._clock(),
                "key_alias": key_alias,
                "call_type": _normalize_call_type(event.call_type),
                "action": event.action,
                "entity_counts": dict(event.counts),
                "value_hashes": event.value_hashes,
            }
            try:
                pii_event = build_pii_event(raw, origin=origin)
            except EventRejected:
                with self._lock:
                    self._rejected_count += 1
                return
            self._recorder.submit(pii_event)
        except Exception:
            with self._lock:
                self._rejected_count += 1

    def _enqueue_ready(self, *, force: bool) -> None:
        if self._tracker is None or self._recorder is None:
            return
        with self._lock:
            rows = self._tracker.ready(self._clock(), force=force)
        for raw in rows:
            try:
                event = build_event(raw, self._catalog)
            except Exception:
                # `ready` ya olvidó estas filas: un fallo no puede llevarse al resto del lote.
                with self._lock:
                    self._rejected_count += 1
                continue
            with contextlib.suppress(Exception):
                self._recorder.submit(event)
            if self._tracer is not None:
                with contextlib.suppress(Exception):
                    self._tracer.emit(event)

    def _maybe_warn_losses(self, *, force: bool) -> None:
        if self._tracker is None or self._recorder is None:
            return
        with self._lock:
            total = self._tracker.lost_count + self._recorder.lost_count + self._rejected_count
            if total <= self._last_reported_loss:
                return
            now_mono = self._monotonic_clock()
            if (
                not force
                and self._last_loss_warning_at is not None
                and (now_mono - self._last_loss_warning_at) < LOSS_WARNING_INTERVAL_S
            ):
                return
            self._last_reported_loss = total
            self._last_loss_warning_at = now_mono
        _logger.warning("llmgate_finops_lost total=%d", total)

    async def async_pre_call_hook(
        self,
        user_api_key_dict: Any,
        cache: Any,
        data: dict[str, Any],
        call_type: str,
    ) -> Any:
        _ = cache
        if not self.enabled or self._tracker is None or not isinstance(data, dict):
            return data
        try:
            metadata = data.get("metadata")
            if metadata is None:
                metadata = {}
                data["metadata"] = metadata
            elif not isinstance(metadata, dict):
                return data
            request_id = self._uuid_factory()
            metadata[REQUEST_ID_KEY] = str(request_id)
            raw_model = data.get("model")
            model_requested = raw_model if isinstance(raw_model, str) else ""
            key_alias = _extract_alias(user_api_key_dict)
            now = self._clock()
            with self._lock:
                self._tracker.start(
                    request_id,
                    model_requested=model_requested,
                    call_type=_normalize_call_type(call_type),
                    key_alias=key_alias,
                    now=now,
                )
                if len(self._request_models) >= self._max_models:
                    self._request_models.popitem(last=False)
                self._request_models[request_id] = model_requested
        except Exception:
            with self._lock:
                self._rejected_count += 1
        return data

    async def async_log_success_event(
        self,
        kwargs: Any,
        response_obj: Any,
        start_time: Any,
        end_time: Any,
    ) -> None:
        _ = (response_obj, start_time)
        if not self.enabled or self._tracker is None or not isinstance(kwargs, Mapping):
            return
        try:
            params = kwargs.get("litellm_params")
            metadata = params.get("metadata") if isinstance(params, Mapping) else None
            request_id = _extract_request_id(metadata)
            if request_id is None:
                return
            slo = kwargs.get("standard_logging_object")
            slo_map = slo if isinstance(slo, Mapping) else {}
            error_info = slo_map.get("error_information")
            status = "success"
            if isinstance(error_info, Mapping) and (
                error_info.get("error_class") == "ClientDisconnected"
                or _int_code(error_info.get("error_code")) == 499
            ):
                status = "client_closed"
            now = self._clock()
            model_served = slo_map.get("model_group")
            outcome = FinalNotice(
                status=status,
                ended_at=_to_utc(end_time, now),
                model_served=model_served if isinstance(model_served, str) else None,
                input_tokens=slo_map.get("prompt_tokens"),
                output_tokens=slo_map.get("completion_tokens"),
                cost_usd=slo_map.get("response_cost"),
            )
            with self._lock:
                self._tracker.finish(request_id, outcome=outcome, now=now)
        except Exception:
            with self._lock:
                self._rejected_count += 1

    async def async_log_failure_event(
        self,
        kwargs: Any,
        response_obj: object,
        start_time: Any,
        end_time: Any,
    ) -> None:
        _ = (response_obj, start_time, end_time)
        if not self.enabled or self._tracker is None or not isinstance(kwargs, Mapping):
            return
        try:
            params = kwargs.get("litellm_params")
            metadata = params.get("metadata") if isinstance(params, Mapping) else None
            request_id = _extract_request_id(metadata)
            if request_id is None:
                return
            exc = kwargs.get("exception")
            slo = kwargs.get("standard_logging_object")
            cost = slo.get("response_cost") if isinstance(slo, Mapping) else None
            now = self._clock()
            with self._lock:
                self._tracker.note_failure(
                    request_id,
                    category=_error_category(exc),
                    cost_usd=cost,
                    now=now,
                )
        except Exception:
            with self._lock:
                self._rejected_count += 1

    async def async_post_call_failure_hook(
        self,
        request_data: dict[str, object],
        original_exception: Exception,
        user_api_key_dict: Any,
        traceback_str: str | None = None,
    ) -> None:
        _ = traceback_str
        if not self.enabled or self._tracker is None:
            return None
        try:
            data_map = request_data if isinstance(request_data, Mapping) else {}
            metadata = data_map.get("metadata")
            request_id = _extract_request_id(metadata)
            now = self._clock()
            with self._lock:
                if request_id is not None and self._tracker.is_active(request_id):
                    status = _post_call_status(original_exception)
                    category = _error_category(original_exception)
                    if status == "provider_interrupted":
                        outcome = _interrupted_notice(data_map, now, category)
                    else:
                        outcome = FinalNotice(status=status, ended_at=now, category=category)
                    self._tracker.finish(request_id, outcome=outcome, now=now)
                    return None
                names = _mro_names(original_exception)
                code = _status_code(original_exception)
                key_alias = _extract_alias(user_api_key_dict)
                if "BudgetExceededError" in names:
                    status = "budget_exceeded"
                elif (
                    key_alias is not None
                    and code is not None
                    and 400 <= code < 500
                    and code not in (401, 403)
                ):
                    status = "invalid_request"
                else:
                    return None
                raw_model = data_map.get("model")
                model_requested = raw_model if isinstance(raw_model, str) else ""
                call_type = _normalize_call_type(data_map.get("call_type"))
                self._tracker.finish_untracked(
                    self._uuid_factory(),
                    key_alias=key_alias,
                    model_requested=model_requested,
                    call_type=call_type,
                    outcome=FinalNotice(status=status, ended_at=now),
                    now=now,
                )
        except Exception:
            with self._lock:
                self._rejected_count += 1
        return None

    async def log_success_fallback_event(
        self,
        original_model_group: str,
        kwargs: dict[str, object],
        original_exception: Exception,
    ) -> None:
        _ = (original_model_group, original_exception)
        self._note_fallback(kwargs)

    async def log_failure_fallback_event(
        self,
        original_model_group: str,
        kwargs: dict[str, object],
        original_exception: Exception,
    ) -> None:
        _ = (original_model_group, original_exception)
        self._note_fallback(kwargs)

    def _note_fallback(self, kwargs: object) -> None:
        if not self.enabled or self._tracker is None or not isinstance(kwargs, Mapping):
            return
        try:
            request_id = _extract_request_id(kwargs.get("metadata"))
            if request_id is None:
                return
            with self._lock:
                self._tracker.note_fallback(request_id)
        except Exception:
            with self._lock:
                self._rejected_count += 1

    async def flush_once(self) -> None:
        """Una vuelta de la tarea periódica: emite lo listo, vacía la cola y avisa de pérdidas."""
        if not self.enabled or self._tracker is None or self._recorder is None:
            return
        self._enqueue_ready(force=False)
        await asyncio.to_thread(self._recorder.drain)
        self._maybe_warn_losses(force=False)

    async def _run_loop(self) -> None:
        while True:
            await asyncio.sleep(self._poll_interval_s)
            with contextlib.suppress(Exception):
                await self.flush_once()

    async def async_setup_proxy(self) -> None:
        if not self.enabled or self._closed:
            return None
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop())
        return None

    async def async_close_proxy(self) -> None:
        if not self.enabled or self._closed or self._tracker is None or self._recorder is None:
            return
        self._closed = True
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        deadline = self._monotonic_clock() + TOTAL_CLOSE_DEADLINE_S
        with contextlib.suppress(Exception):
            self._enqueue_ready(force=True)
        with contextlib.suppress(Exception):
            await asyncio.to_thread(self._recorder.close, CLOSE_DEADLINE_S, self._monotonic_clock)
        if self._tracer is not None:
            remaining = max(0.0, deadline - self._monotonic_clock())
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self._tracer.close, remaining)
        self._maybe_warn_losses(force=True)


def _build_tracer_from_env(source: Mapping[str, str]) -> EventTracer | None:
    endpoint = source.get("PHOENIX_COLLECTOR_ENDPOINT", "").strip()
    admin_secret = source.get("PHOENIX_ADMIN_SECRET", "").strip()
    if not endpoint and not admin_secret:
        return None
    if not endpoint or not admin_secret:
        _logger.warning("llmgate_phoenix_disabled reason=incomplete_config")
        return None
    if not endpoint.startswith(("http://", "https://")):
        _logger.warning("llmgate_phoenix_disabled reason=invalid_endpoint")
        return None
    return PhoenixTracer(endpoint=endpoint, token=admin_secret)


instance = FinopsLogger.from_env()
