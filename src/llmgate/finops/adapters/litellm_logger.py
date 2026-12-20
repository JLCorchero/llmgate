"""Adaptador de CustomLogger de LiteLLM para registrar eventos FinOps (Fase 3 · T3a.2).

Entrega 1 (ROJO): stub mínimo con las firmas exactas de `CustomLogger` y un `instance`
seguro de importar sin conexión ni variables de entorno.
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from litellm.integrations.custom_logger import CustomLogger

from llmgate.finops.application.recorder import EventRecorder
from llmgate.finops.application.tracker import RequestTracker
from llmgate.finops.domain.attribution import ModelCatalog

REQUEST_ID_KEY = "llmgate_request_id"
LOGGER_NAME = "llmgate.finops"


def catalog_from_config(config: Mapping[str, object]) -> ModelCatalog:
    """Construye un `ModelCatalog` desde el YAML del proxy."""
    _ = config
    return ModelCatalog({})


class FinopsLogger(CustomLogger):
    """Callback de LiteLLM Proxy que correlaciona peticiones y las encola fuera de línea."""

    def __init__(
        self,
        *,
        tracker: RequestTracker | None = None,
        recorder: EventRecorder | None = None,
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
        self._catalog = catalog or ModelCatalog({})
        self._clock = clock
        self._uuid_factory = uuid_factory
        self._monotonic_clock = monotonic_clock
        self.enabled = enabled
        self._poll_interval_s = poll_interval_s

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "FinopsLogger":
        """Construye la instancia desde el entorno sin abrir conexiones en el import."""
        _ = environ
        return cls(enabled=False)

    async def async_pre_call_hook(
        self,
        user_api_key_dict: Any,
        cache: Any,
        data: dict[str, Any],
        call_type: str,
    ) -> Any:
        _ = (user_api_key_dict, cache, call_type)
        return data

    async def async_log_success_event(
        self,
        kwargs: Any,
        response_obj: Any,
        start_time: Any,
        end_time: Any,
    ) -> None:
        _ = (kwargs, response_obj, start_time, end_time)

    async def async_log_failure_event(
        self,
        kwargs: Any,
        response_obj: object,
        start_time: Any,
        end_time: Any,
    ) -> None:
        _ = (kwargs, response_obj, start_time, end_time)

    async def async_post_call_failure_hook(
        self,
        request_data: dict[str, object],
        original_exception: Exception,
        user_api_key_dict: Any,
        traceback_str: str | None = None,
    ) -> None:
        _ = (request_data, original_exception, user_api_key_dict, traceback_str)
        return None

    async def log_success_fallback_event(
        self,
        original_model_group: str,
        kwargs: dict[str, object],
        original_exception: Exception,
    ) -> None:
        _ = (original_model_group, kwargs, original_exception)

    async def log_failure_fallback_event(
        self,
        original_model_group: str,
        kwargs: dict[str, object],
        original_exception: Exception,
    ) -> None:
        _ = (original_model_group, kwargs, original_exception)

    async def flush_once(self) -> None:
        """Una vuelta de la tarea periódica: emite lo listo, vacía la cola y avisa de pérdidas."""

    async def async_setup_proxy(self) -> None:
        return None

    async def async_close_proxy(self) -> None:
        return None


instance = FinopsLogger.from_env()
