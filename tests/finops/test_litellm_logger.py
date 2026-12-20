"""Tests del adaptador `FinopsLogger` de LiteLLM (Fase 3 · T3a.2 · Entrega 1 ROJO)."""

import asyncio
import importlib
import inspect
import logging
import types
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from litellm.integrations.custom_logger import CustomLogger

from llmgate.finops.adapters import litellm_logger as mod
from llmgate.finops.adapters.litellm_logger import (
    LOGGER_NAME,
    REQUEST_ID_KEY,
    FinopsLogger,
)
from llmgate.finops.adapters.log_filter import LOGGER_NAMES, RedactErrorsFilter
from llmgate.finops.adapters.proxy_catalog import catalog_from_config
from llmgate.finops.application.recorder import EventRecorder
from llmgate.finops.application.tracker import RequestTracker
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.event import EventRejected, LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent
from llmgate.finops.fakes import InMemoryEventStore
from llmgate.finops.ports import StoreUnavailable
from llmgate.pii.audit import AuditEvent, current_request_sink, register_request_sink

DNI = "12345678Z"
FREE_TEXT = "hola soy texto libre"
TEST_HASH = "a" * 64
T0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)

CATALOG = ModelCatalog(
    {
        "mock-chat": "simulated",
        "mock-embed": "simulated",
        "mock-primary": "simulated",
        "mock-secondary": "simulated",
        "real-chat": "real",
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


# Clases de excepción con los mismos nombres que LiteLLM (sin importarlas de LiteLLM).
class BudgetExceededError(Exception):
    status_code = 422


class PiiBlockedError(Exception):
    status_code = 400


class MidStreamFallbackError(Exception):
    def __init__(self, message: str = "cut", *, is_pre_first_chunk: bool = False) -> None:
        super().__init__(message)
        self.is_pre_first_chunk = is_pre_first_chunk


class Timeout(Exception):
    status_code = 408


class RateLimitError(Exception):
    status_code = 429


class APIConnectionError(Exception):
    pass


class ServiceUnavailableError(Exception):
    def __init__(self, message: str = "unavailable", *, status_code: int = 503) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuthError(Exception):
    def __init__(self, status_code: int = 401) -> None:
        super().__init__("auth failed")
        self.status_code = status_code


class BadRequestError(Exception):
    def __init__(self, status_code: int = 400) -> None:
        super().__init__("bad request")
        self.status_code = status_code


class ClientDisconnectedError(Exception):
    def __init__(self, code: int = 499) -> None:
        super().__init__("client closed")
        self.code = code


@pytest.fixture(autouse=True)
def _clean_global_hooks() -> Any:
    register_request_sink(None)
    for name in LOGGER_NAMES:
        logger = logging.getLogger(name)
        logger.filters[:] = [f for f in logger.filters if not isinstance(f, RedactErrorsFilter)]
    yield
    register_request_sink(None)
    for name in LOGGER_NAMES:
        logger = logging.getLogger(name)
        logger.filters[:] = [f for f in logger.filters if not isinstance(f, RedactErrorsFilter)]


def _key(alias: str | None = "finrag--smoke") -> Any:
    return types.SimpleNamespace(key_alias=alias)


def _make_harness(
    *,
    store: InMemoryEventStore | None = None,
    capacity: int = 100,
    max_active: int = 100,
    catalog: ModelCatalog = CATALOG,
) -> tuple[FinopsLogger, InMemoryEventStore, RequestTracker, EventRecorder, _Clock, _MonoClock]:
    target_store = store or InMemoryEventStore()
    tracker = RequestTracker(max_active=max_active, grace=timedelta(seconds=0))
    recorder = EventRecorder(target_store, capacity=capacity)
    clock = _Clock()
    mono = _MonoClock()
    uuids = _SeqUuid()
    logger = FinopsLogger(
        tracker=tracker,
        recorder=recorder,
        catalog=catalog,
        clock=clock,
        uuid_factory=uuids,
        monotonic_clock=mono,
        enabled=True,
    )
    return logger, target_store, tracker, recorder, clock, mono


def _slo(
    *,
    model_group: str | None = "mock-chat",
    prompt_tokens: int | None = 10,
    completion_tokens: int | None = 5,
    response_cost: float | None = 0.00002,
    error_information: dict[str, Any] | None = None,
    status_code: int | None = None,
) -> dict[str, Any]:
    obj: dict[str, Any] = {
        "model_group": model_group,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "response_cost": response_cost,
    }
    if error_information is not None:
        obj["error_information"] = error_information
    if status_code is not None:
        obj["status_code"] = status_code
    return obj


def _llm_events(store: InMemoryEventStore) -> list[LlmEvent]:
    return [ev for ev in store.events if isinstance(ev, LlmEvent)]


def _pii_events(store: InMemoryEventStore) -> list[PiiEvent]:
    return [ev for ev in store.events if isinstance(ev, PiiEvent)]


async def _flush(logger: FinopsLogger) -> None:
    await logger.async_close_proxy()


# ---------------------------------------------------------------------------
# Firmas, importación segura y configuración
# ---------------------------------------------------------------------------


def test_hook_signatures_match_custom_logger() -> None:
    hooks = (
        "async_log_success_event",
        "async_log_failure_event",
        "async_post_call_failure_hook",
        "async_pre_call_hook",
        "log_success_fallback_event",
        "log_failure_fallback_event",
        "async_setup_proxy",
        "async_close_proxy",
    )
    for name in hooks:
        base_params = list(inspect.signature(getattr(CustomLogger, name)).parameters)
        impl_params = list(inspect.signature(getattr(FinopsLogger, name)).parameters)
        assert impl_params == base_params, (
            f"Firma distinta en {name}: {impl_params} != {base_params}"
        )


def test_module_import_opens_no_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    def _forbid_engine(*args: Any, **kwargs: Any) -> Any:
        nonlocal called
        called = True
        raise AssertionError("No debe crear engine al importar")

    monkeypatch.delenv("LLMGATE_WRITER_PASSWORD", raising=False)
    import llmgate.finops.adapters.postgres_store as pg_store

    monkeypatch.setattr(pg_store, "build_engine", _forbid_engine)
    reloaded = importlib.reload(mod)

    assert called is False
    assert isinstance(reloaded.instance, reloaded.FinopsLogger)


def test_from_env_without_password_is_harmless_warns_once_and_installs_filter(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        logger = FinopsLogger.from_env(environ={})

    assert logger.enabled is False
    warnings = [r for r in caplog.records if r.name == LOGGER_NAME and r.levelno == logging.WARNING]
    assert len(warnings) == 1
    for name in LOGGER_NAMES:
        matches = [f for f in logging.getLogger(name).filters if isinstance(f, RedactErrorsFilter)]
        assert len(matches) == 1

    # Los hooks no hacen nada y no lanzan.
    data: dict[str, Any] = {"model": "mock-chat", "messages": [], "metadata": {}}
    out = asyncio.run(logger.async_pre_call_hook(_key(), None, data, "acompletion"))
    assert out is data
    assert asyncio.run(logger.async_setup_proxy()) is None
    asyncio.run(logger.async_close_proxy())


def test_from_env_with_password_builds_engine_with_defaults(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: dict[str, Any] = {}

    def _fake_build_engine(*, host: str, password: str, port: int = 5432) -> object:
        captured["host"] = host
        captured["password"] = password
        captured["port"] = port
        return object()

    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        "model_list:\n"
        "  - model_name: mock-chat\n"
        "    litellm_params:\n"
        "      api_base: http://mock-llm:8080/v1\n",
        encoding="utf-8",
    )
    import llmgate.finops.adapters.postgres_store as pg_store

    test_pw = "pw-value-for-unit-test"
    monkeypatch.setattr(pg_store, "build_engine", _fake_build_engine)
    logger = FinopsLogger.from_env(
        environ={
            "LLMGATE_WRITER_PASSWORD": test_pw,
            "LLMGATE_PROXY_CONFIG": str(config_file),
        }
    )

    assert logger.enabled is True
    assert captured["host"] == "postgres"
    assert captured["password"] == test_pw


def test_catalog_from_config_classifies_origins() -> None:
    cfg = {
        "model_list": [
            {
                "model_name": "mock-chat",
                "litellm_params": {"api_base": "http://mock-llm:8080/v1"},
            },
            {
                "model_name": "external-proxy",
                "litellm_params": {"api_base": "https://api.openrouter.ai/api/v1"},
            },
            {
                "model_name": "direct-provider",
                "litellm_params": {"model": "openai/gpt-4o-mini"},
            },
        ]
    }
    catalog = catalog_from_config(cfg)

    assert catalog.origin_of("mock-chat") == "simulated"
    assert catalog.origin_of("external-proxy") == "real"
    assert catalog.origin_of("direct-provider") == "real"


@pytest.mark.parametrize("real_first", [True, False])
def test_catalog_keeps_real_when_a_model_mixes_deployments(real_first: bool) -> None:
    """Un modelo con algún despliegue real nunca se presenta como simulado."""
    entries = [
        {"model_name": "mixto", "litellm_params": {"api_base": "https://api.openrouter.ai/v1"}},
        {"model_name": "mixto", "litellm_params": {"api_base": "http://mock-llm:8080/v1"}},
    ]
    catalog = catalog_from_config({"model_list": entries if real_first else entries[::-1]})
    assert catalog.origin_of("mixto") == "real"


def test_catalog_from_config_handles_missing_or_corrupt_entries() -> None:
    assert catalog_from_config({}).origin_of("anything") == "real"
    assert catalog_from_config({"model_list": "bad"}).origin_of("anything") == "real"


# ---------------------------------------------------------------------------
# Matriz CA2 de docs/phases/fase-3/observaciones-t0.md
# ---------------------------------------------------------------------------


def test_ca2_success_creates_one_event() -> None:
    logger, store, _, _, clock, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-chat", "messages": [], "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    clock.advance(0.25)
    asyncio.run(
        logger.async_log_success_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "standard_logging_object": _slo(),
            },
            response_obj=object(),
            start_time=T0,
            end_time=clock(),
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    ev = events[0]
    assert ev.project == "finrag"
    assert ev.provenance == "smoke"
    assert ev.origin == "simulated"
    assert ev.call_type == "chat"
    assert ev.model_requested == "mock-chat"
    assert ev.model_served == "mock-chat"
    assert ev.status == "success"
    assert ev.input_tokens == 10
    assert ev.output_tokens == 5
    assert ev.cost_usd == Decimal("0.000020000000")
    assert ev.latency_ms == 250
    assert ev.fallback_used is False
    assert ev.error_category is None


def test_ca2_provider_error_failure_plus_post_call_failure() -> None:
    logger, store, _, _, clock, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-primary", "messages": [], "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    clock.advance(0.1)
    asyncio.run(
        logger.async_log_failure_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "exception": ServiceUnavailableError(status_code=503),
                "standard_logging_object": _slo(model_group="mock-primary", response_cost=None),
            },
            response_obj=None,
            start_time=T0,
            end_time=clock(),
        )
    )
    result = asyncio.run(
        logger.async_post_call_failure_hook(
            request_data=data,
            original_exception=ServiceUnavailableError(status_code=503),
            user_api_key_dict=_key("finrag--smoke"),
            traceback_str=f"tb {DNI}",
        )
    )
    asyncio.run(_flush(logger))

    assert result is None
    events = _llm_events(store)
    assert len(events) == 1
    ev = events[0]
    assert ev.status == "provider_error"
    assert ev.error_category == "unavailable"
    assert ev.model_requested == "mock-primary"
    assert ev.model_served is None
    assert ev.cost_usd is None
    assert ev.fallback_used is False


@pytest.mark.parametrize(
    ("primary_exc", "expected_category"),
    [
        (ServiceUnavailableError(status_code=503), "unavailable"),
        (Timeout("timed out"), "timeout"),
        (APIConnectionError("refused"), "connection"),
        (RateLimitError("429"), "rate_limited"),
    ],
)
def test_ca2_fallback_success_preserves_requested_model_and_primary_category(
    primary_exc: Exception, expected_category: str
) -> None:
    logger, store, _, _, clock, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-primary", "messages": [], "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    clock.advance(0.1)
    asyncio.run(
        logger.async_log_failure_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "exception": primary_exc,
                "standard_logging_object": _slo(model_group="mock-primary", response_cost=None),
            },
            response_obj=None,
            start_time=T0,
            end_time=clock(),
        )
    )
    asyncio.run(
        logger.log_success_fallback_event(
            original_model_group="mock-primary",
            kwargs={"metadata": data["metadata"]},
            original_exception=primary_exc,
        )
    )
    clock.advance(0.2)
    asyncio.run(
        logger.async_log_success_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "standard_logging_object": _slo(model_group="mock-secondary"),
            },
            response_obj=object(),
            start_time=T0,
            end_time=clock(),
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    ev = events[0]
    assert ev.status == "success"
    assert ev.fallback_used is True
    assert ev.model_requested == "mock-primary"
    assert ev.model_served == "mock-secondary"
    assert ev.error_category == expected_category


def test_ca2_both_primary_and_secondary_fail() -> None:
    logger, store, _, _, clock, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-primary", "messages": [], "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    asyncio.run(
        logger.async_log_failure_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "exception": Timeout("timeout"),
                "standard_logging_object": _slo(model_group="mock-primary", response_cost=None),
            },
            response_obj=None,
            start_time=T0,
            end_time=clock(),
        )
    )
    asyncio.run(
        logger.log_failure_fallback_event(
            original_model_group="mock-primary",
            kwargs={"metadata": data["metadata"]},
            original_exception=ServiceUnavailableError(status_code=503),
        )
    )
    asyncio.run(
        logger.async_post_call_failure_hook(
            request_data=data,
            original_exception=ServiceUnavailableError(status_code=503),
            user_api_key_dict=_key("finrag--smoke"),
            traceback_str=None,
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    ev = events[0]
    assert ev.status == "provider_error"
    assert ev.fallback_used is True
    assert ev.error_category == "timeout"
    assert ev.model_served is None
    assert ev.cost_usd is None


def test_ca2_budget_exceeded_without_pre_call() -> None:
    logger, store, _, _, clock, _ = _make_harness()
    request_data: dict[str, Any] = {"model": "mock-chat", "messages": []}

    asyncio.run(
        logger.async_log_failure_event(
            kwargs={
                "litellm_params": {"metadata": {}},
                "exception": BudgetExceededError("over budget"),
                "standard_logging_object": _slo(response_cost=None),
            },
            response_obj=None,
            start_time=T0,
            end_time=clock(),
        )
    )
    asyncio.run(
        logger.async_post_call_failure_hook(
            request_data=request_data,
            original_exception=BudgetExceededError("over budget"),
            user_api_key_dict=_key("campaignpilot--smoke"),
            traceback_str=None,
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    ev = events[0]
    assert ev.status == "budget_exceeded"
    assert ev.project == "campaignpilot"
    assert ev.provenance == "smoke"
    assert ev.cost_usd == Decimal("0")


@pytest.mark.parametrize("status_code", [401, 403])
def test_ca2_auth_errors_without_pre_call_create_no_row(status_code: int) -> None:
    logger, store, _, _, _, _ = _make_harness()
    asyncio.run(
        logger.async_post_call_failure_hook(
            request_data={"model": "mock-chat"},
            original_exception=AuthError(status_code=status_code),
            user_api_key_dict=_key(None),
            traceback_str=None,
        )
    )
    asyncio.run(_flush(logger))
    assert _llm_events(store) == []


def test_ca2_pii_blocked_only_post_call_failure() -> None:
    logger, store, _, _, _, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-chat", "messages": [], "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    asyncio.run(
        logger.async_post_call_failure_hook(
            request_data=data,
            original_exception=PiiBlockedError("blocked"),
            user_api_key_dict=_key("finrag--smoke"),
            traceback_str=None,
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    ev = events[0]
    assert ev.status == "pii_blocked"
    assert ev.cost_usd == Decimal("0")


def test_ca2_stream_client_closed_sets_status_and_keeps_estimated_cost() -> None:
    logger, store, _, _, clock, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-chat", "messages": [], "stream": True, "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    asyncio.run(
        logger.async_log_success_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "standard_logging_object": _slo(
                    response_cost=0.000015,
                    error_information={"error_class": "ClientDisconnected", "error_code": "499"},
                ),
            },
            response_obj=object(),
            start_time=T0,
            end_time=clock(),
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    ev = events[0]
    assert ev.status == "client_closed"
    assert ev.cost_usd == Decimal("0.000015000000")


def test_ca2_stream_provider_interrupted_keeps_failure_cost() -> None:
    logger, store, _, _, clock, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-primary", "messages": [], "stream": True, "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    asyncio.run(
        logger.async_log_failure_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "exception": MidStreamFallbackError(is_pre_first_chunk=False),
                "standard_logging_object": _slo(
                    model_group="mock-primary",
                    response_cost=0.000011,
                ),
            },
            response_obj=None,
            start_time=T0,
            end_time=clock(),
        )
    )
    asyncio.run(
        logger.async_post_call_failure_hook(
            request_data=data,
            original_exception=MidStreamFallbackError(is_pre_first_chunk=False),
            user_api_key_dict=_key("finrag--smoke"),
            traceback_str=None,
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    ev = events[0]
    assert ev.status == "provider_interrupted"
    assert ev.cost_usd == Decimal("0.000011000000")


@pytest.mark.parametrize(
    ("raw_call_type", "expected"),
    [
        ("acompletion", "chat"),
        ("completion", "chat"),
        ("aembedding", "embedding"),
        ("embedding", "embedding"),
        ("embeddings", "embedding"),
        ("something_else", "other"),
    ],
)
def test_ca2_call_type_mapping(raw_call_type: str, expected: str) -> None:
    logger, store, _, _, clock, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-embed", "input": "hola", "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, raw_call_type))
    asyncio.run(
        logger.async_log_success_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "standard_logging_object": _slo(model_group="mock-embed"),
            },
            response_obj=object(),
            start_time=T0,
            end_time=clock(),
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    assert events[0].call_type == expected


# ---------------------------------------------------------------------------
# Identificadores, alias, zona horaria, privacidad y resiliencia
# ---------------------------------------------------------------------------


def test_client_request_id_is_overwritten_and_duplicates_create_two_rows() -> None:
    logger, store, _, _, clock, _ = _make_harness()
    client_id = "00000000-0000-0000-0000-000000009999"

    for _ in range(2):
        data: dict[str, Any] = {
            "model": "mock-chat",
            "messages": [],
            "metadata": {REQUEST_ID_KEY: client_id, "user_api_key_alias": "spoofed"},
        }
        asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
        assert data["metadata"][REQUEST_ID_KEY] != client_id
        asyncio.run(
            logger.async_log_success_event(
                kwargs={
                    "litellm_params": {"metadata": data["metadata"]},
                    "standard_logging_object": _slo(),
                },
                response_obj=object(),
                start_time=T0,
                end_time=clock(),
            )
        )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 2
    assert len({e.request_id for e in events}) == 2
    assert all(str(e.request_id) != client_id for e in events)
    assert all(e.project == "finrag" for e in events)


def test_pre_call_handles_missing_none_and_non_dict_metadata() -> None:
    logger, _, _, _, _, _ = _make_harness()

    d_missing: dict[str, Any] = {"model": "mock-chat"}
    out_missing = asyncio.run(logger.async_pre_call_hook(_key(), None, d_missing, "acompletion"))
    assert isinstance(out_missing.get("metadata"), dict)
    assert UUID(out_missing["metadata"][REQUEST_ID_KEY])

    d_none: dict[str, Any] = {"model": "mock-chat", "metadata": None}
    out_none = asyncio.run(logger.async_pre_call_hook(_key(), None, d_none, "acompletion"))
    assert isinstance(out_none.get("metadata"), dict)
    assert UUID(out_none["metadata"][REQUEST_ID_KEY])

    d_list: dict[str, Any] = {"model": "mock-chat", "metadata": ["not", "a", "dict"]}
    out_list = asyncio.run(logger.async_pre_call_hook(_key(), None, d_list, "acompletion"))
    assert out_list["metadata"] == ["not", "a", "dict"]


@pytest.mark.parametrize("status_code", [400, 404, 413, 422])
def test_post_call_failure_maps_client_errors_to_invalid_request(status_code: int) -> None:
    logger, store, _, _, _, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-chat", "messages": [], "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    asyncio.run(
        logger.async_post_call_failure_hook(
            request_data=data,
            original_exception=BadRequestError(status_code=status_code),
            user_api_key_dict=_key("finrag--smoke"),
            traceback_str=None,
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    assert events[0].status == "invalid_request"


def test_post_call_failure_untracked_with_alias_records_invalid_request() -> None:
    logger, store, _, _, _, _ = _make_harness()
    asyncio.run(
        logger.async_post_call_failure_hook(
            request_data={"model": "mock-chat"},
            original_exception=BadRequestError(status_code=400),
            user_api_key_dict=_key("finrag--smoke"),
            traceback_str=None,
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    assert events[0].status == "invalid_request"
    assert events[0].project == "finrag"


def test_post_call_failure_499_maps_to_client_closed() -> None:
    logger, store, _, _, _, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-chat", "messages": [], "metadata": {}}

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    asyncio.run(
        logger.async_post_call_failure_hook(
            request_data=data,
            original_exception=ClientDisconnectedError(code=499),
            user_api_key_dict=_key("finrag--smoke"),
            traceback_str=None,
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    assert events[0].status == "client_closed"


def test_seeded_pii_and_free_text_never_appear_in_events_or_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger, store, _, _, clock, _ = _make_harness()
    data: dict[str, Any] = {
        "model": f"mock-chat-{DNI}",
        "user": f"{DNI} {FREE_TEXT}",
        "messages": [{"role": "user", "content": f"{DNI} {FREE_TEXT}"}],
        "metadata": {
            "client_note": f"{DNI} {FREE_TEXT}",
            "headers": {"Authorization": f"Bearer {FREE_TEXT}"},
            "requester_ip_address": "203.0.113.42",
        },
    }
    with caplog.at_level(logging.DEBUG):
        asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
        asyncio.run(
            logger.async_log_failure_event(
                kwargs={
                    "litellm_params": {"metadata": data["metadata"]},
                    "exception": ServiceUnavailableError(f"boom {DNI} {FREE_TEXT}"),
                    "standard_logging_object": _slo(
                        model_group=f"mock-chat-{DNI}",
                        response_cost=None,
                    ),
                },
                response_obj=None,
                start_time=T0,
                end_time=clock(),
            )
        )
        asyncio.run(
            logger.async_post_call_failure_hook(
                request_data=data,
                original_exception=ServiceUnavailableError(f"boom {DNI} {FREE_TEXT}"),
                user_api_key_dict=_key("finrag--smoke"),
                traceback_str=f"trace {DNI} {FREE_TEXT}",
            )
        )
        asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    blob = repr(events) + caplog.text
    for forbidden in (DNI, FREE_TEXT, "203.0.113.42", "Authorization"):
        assert forbidden not in blob


def test_hooks_never_raise_on_unexpected_shapes_or_store_down() -> None:
    store = InMemoryEventStore(failures=[StoreUnavailable("db down")] * 10)
    logger, _, _, _, _, _ = _make_harness(store=store)

    assert asyncio.run(logger.async_pre_call_hook(None, None, None, "acompletion")) is None  # type: ignore[arg-type]
    asyncio.run(logger.async_log_success_event(None, None, None, None))
    asyncio.run(logger.async_log_success_event({"litellm_params": []}, None, None, None))
    asyncio.run(logger.async_log_failure_event(None, None, None, None))
    asyncio.run(logger.log_success_fallback_event("mock-primary", {}, RuntimeError("x")))
    asyncio.run(logger.log_failure_fallback_event("mock-primary", {}, RuntimeError("x")))
    assert (
        asyncio.run(
            logger.async_post_call_failure_hook(
                request_data=[],  # type: ignore[arg-type]
                original_exception=RuntimeError("boom"),
                user_api_key_dict=None,
                traceback_str=None,
            )
        )
        is None
    )

    # Cierre con base caída: termina sin excepción y sin colgarse.
    asyncio.run(logger.async_close_proxy())


def test_naive_end_time_is_converted_to_utc() -> None:
    logger, store, _, _, _, _ = _make_harness()
    data: dict[str, Any] = {"model": "mock-chat", "messages": [], "metadata": {}}
    naive_end = datetime(2026, 12, 20, 13, 0, 0)  # sin tzinfo
    expected_utc = naive_end.astimezone(UTC)

    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    asyncio.run(
        logger.async_log_success_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "standard_logging_object": _slo(),
            },
            response_obj=object(),
            start_time=T0,
            end_time=naive_end,
        )
    )
    asyncio.run(_flush(logger))

    events = _llm_events(store)
    assert len(events) == 1
    assert events[0].occurred_at == expected_utc
    assert events[0].occurred_at.utcoffset() == timedelta(0)


def test_setup_and_close_proxy_are_idempotent_and_flush_pending() -> None:
    logger, store, _, _, clock, _ = _make_harness()

    async def _run() -> None:
        assert await logger.async_setup_proxy() is None
        assert await logger.async_setup_proxy() is None
        data: dict[str, Any] = {"model": "mock-chat", "messages": [], "metadata": {}}
        await logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion")
        await logger.async_log_success_event(
            kwargs={
                "litellm_params": {"metadata": data["metadata"]},
                "standard_logging_object": _slo(),
            },
            response_obj=object(),
            start_time=T0,
            end_time=clock(),
        )
        await logger.async_close_proxy()
        await logger.async_close_proxy()

    asyncio.run(_run())
    assert len(_llm_events(store)) == 1


def _loss_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == LOGGER_NAME]


async def _start_request(logger: FinopsLogger, model: str = "mock-chat") -> dict[str, Any]:
    data: dict[str, Any] = {"model": model, "messages": [], "metadata": {}}
    await logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion")
    return data


async def _succeed(logger: FinopsLogger, data: dict[str, Any], **slo: Any) -> None:
    await logger.async_log_success_event(
        kwargs={
            "litellm_params": {"metadata": data["metadata"]},
            "standard_logging_object": _slo(**slo),
        },
        response_obj=object(),
        start_time=T0,
        end_time=T0,
    )


def test_loss_warning_is_throttled_to_60_s_and_emitted_on_close(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger, _, _, _, _, mono = _make_harness(max_active=1)

    async def _run() -> None:
        await _start_request(logger)
        await logger.flush_once()
        assert _loss_warnings(caplog) == []

        await _start_request(logger)  # expulsa a la anterior: 1 perdida
        await logger.flush_once()
        assert len(_loss_warnings(caplog)) == 1

        await _start_request(logger)  # 2 perdidas, todavía dentro de los 60 s
        mono.advance(59.9)
        await logger.flush_once()
        assert len(_loss_warnings(caplog)) == 1

        mono.advance(0.1)
        await logger.flush_once()
        assert len(_loss_warnings(caplog)) == 2

        mono.advance(120)
        await logger.flush_once()  # sin pérdidas nuevas no se repite
        assert len(_loss_warnings(caplog)) == 2

        await _start_request(logger)  # 3 perdidas: se avisa al cerrar sin esperar
        await logger.async_close_proxy()

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        asyncio.run(_run())

    messages = _loss_warnings(caplog)
    assert len(messages) == 3
    for total, message in zip((1, 2, 3), messages, strict=True):
        assert str(total) in message


def test_rejected_event_is_counted_and_does_not_stop_the_others(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    logger, store, _, _, _, _ = _make_harness()
    original_build = mod.build_event
    calls = 0

    def _reject_first(*args: Any, **kwargs: Any) -> LlmEvent:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise EventRejected("invalid_value")
        return original_build(*args, **kwargs)

    monkeypatch.setattr(mod, "build_event", _reject_first)

    async def _run() -> None:
        await _succeed(logger, await _start_request(logger))
        await _succeed(logger, await _start_request(logger))
        await logger.flush_once()

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        asyncio.run(_run())

    assert len(_llm_events(store)) == 1
    assert len(_loss_warnings(caplog)) == 1


def test_background_task_saves_without_close_and_survives_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = InMemoryEventStore()
    tracker = RequestTracker(grace=timedelta(0))
    logger = FinopsLogger(
        tracker=tracker,
        recorder=EventRecorder(store),
        catalog=CATALOG,
        clock=_Clock(),
        uuid_factory=_SeqUuid(),
        monotonic_clock=_MonoClock(),
        poll_interval_s=0.001,
    )
    original_ready = tracker.ready
    calls = 0

    def _ready(*args: Any, **kwargs: Any) -> list[dict[str, object]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("fallo puntual")
        return original_ready(*args, **kwargs)

    monkeypatch.setattr(tracker, "ready", _ready)

    async def _run() -> int:
        await logger.async_setup_proxy()
        await _succeed(logger, await _start_request(logger))
        for _ in range(1000):
            if store.events:
                break
            await asyncio.sleep(0.002)
        saved = len(store.events)
        await logger.async_close_proxy()
        return saved

    assert asyncio.run(_run()) == 1


def test_close_with_store_down_ends_and_reports_the_loss(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryEventStore(failures=[StoreUnavailable("db down")] * 10)
    logger, _, _, _, _, _ = _make_harness(store=store)

    async def _run() -> None:
        await _succeed(logger, await _start_request(logger))
        await asyncio.wait_for(logger.async_close_proxy(), timeout=4)

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        asyncio.run(_run())
    assert len(_loss_warnings(caplog)) == 1


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (AuthError(401), "provider_error"),
        (RateLimitError("429"), "provider_error"),
        (Timeout("408"), "provider_error"),
        (MidStreamFallbackError(is_pre_first_chunk=True), "provider_error"),
        (MidStreamFallbackError(is_pre_first_chunk=False), "provider_interrupted"),
    ],
)
def test_tracked_failures_that_are_not_the_clients_fault(
    error: Exception, expected_status: str
) -> None:
    logger, store, _, _, _, _ = _make_harness()

    async def _run() -> None:
        data = await _start_request(logger)
        await logger.async_post_call_failure_hook(
            request_data=data, original_exception=error, user_api_key_dict=_key("finrag")
        )
        await logger.async_close_proxy()

    asyncio.run(_run())
    assert [event.status for event in _llm_events(store)] == [expected_status]


@pytest.mark.parametrize("status_code", [401, 403])
def test_untracked_auth_errors_create_no_row_even_with_alias(status_code: int) -> None:
    logger, store, _, _, _, _ = _make_harness()

    async def _run() -> None:
        for error in (AuthError(status_code), BadRequestError(400)):
            await logger.async_post_call_failure_hook(
                request_data={"model": "mock-chat", "call_type": "acompletion"},
                original_exception=error,
                user_api_key_dict=_key("finrag"),
            )
        await logger.async_close_proxy()

    asyncio.run(_run())
    assert [event.status for event in _llm_events(store)] == ["invalid_request"]


@pytest.mark.parametrize(
    ("raw_call_type", "expected"), [("acompletion", "chat"), ("aembedding", "embedding")]
)
def test_budget_rejection_without_alias_is_unassigned(raw_call_type: str, expected: str) -> None:
    logger, store, _, _, _, _ = _make_harness()

    async def _run() -> None:
        await logger.async_post_call_failure_hook(
            request_data={"model": "mock-chat", "call_type": raw_call_type},
            original_exception=BudgetExceededError("over budget"),
            user_api_key_dict=_key(None),
        )
        await logger.async_close_proxy()

    asyncio.run(_run())
    events = _llm_events(store)
    assert len(events) == 1
    event = events[0]
    assert (event.status, event.project, event.call_type) == (
        "budget_exceeded",
        "unassigned",
        expected,
    )


def test_pii_event_origin_follows_the_requested_model() -> None:
    logger, store, _, _, _, _ = _make_harness()
    audit_event = AuditEvent(
        call_type="aembedding", action="mask", counts={"ES_DNI": 1}, value_hashes=(TEST_HASH,)
    )

    async def _run() -> None:
        sink = current_request_sink()
        assert sink is not None
        for model in ("real-chat", "mock-chat"):
            data = await _start_request(logger, model)
            sink(audit_event, data["metadata"][REQUEST_ID_KEY], "finrag")
        await logger.async_close_proxy()

    asyncio.run(_run())
    assert [event.origin for event in _pii_events(store)] == ["real", "simulated"]
    assert {event.call_type for event in _pii_events(store)} == {"embedding"}


def test_guardrail_sink_records_pii_event_with_active_request_id_and_model_origin() -> None:
    logger, store, _, _, _, _ = _make_harness()
    sink = current_request_sink()
    assert sink is not None

    data: dict[str, Any] = {"model": "mock-chat", "messages": [], "metadata": {}}
    asyncio.run(logger.async_pre_call_hook(_key("finrag--smoke"), None, data, "acompletion"))
    active_id = data["metadata"][REQUEST_ID_KEY]

    audit_event = AuditEvent(
        call_type="acompletion",
        action="mask",
        counts={"ES_DNI": 1},
        value_hashes=(TEST_HASH,),
    )
    sink(audit_event, active_id, "finrag--smoke")
    asyncio.run(_flush(logger))

    pii_events = _pii_events(store)
    assert len(pii_events) == 1
    assert str(pii_events[0].request_id) == active_id
    assert pii_events[0].origin == "simulated"
    assert pii_events[0].project == "finrag"
    assert pii_events[0].provenance == "smoke"


def test_guardrail_sink_replaces_unknown_request_id_with_fresh_uuid() -> None:
    logger, store, _, _, _, _ = _make_harness()
    sink = current_request_sink()
    assert sink is not None

    unknown_id = "00000000-0000-0000-0000-00000000aaaa"
    audit_event = AuditEvent(
        call_type="acompletion",
        action="block",
        counts={"ES_DNI": 1},
        value_hashes=(TEST_HASH,),
    )
    sink(audit_event, unknown_id, "campaignpilot--smoke")
    asyncio.run(_flush(logger))

    pii_events = _pii_events(store)
    assert len(pii_events) == 1
    assert str(pii_events[0].request_id) != unknown_id
    assert pii_events[0].project == "campaignpilot"


def test_guardrail_sink_accepts_invalid_request_id_with_fresh_uuid() -> None:
    logger, store, _, _, _, _ = _make_harness()
    sink = current_request_sink()
    assert sink is not None

    audit_event = AuditEvent(
        call_type="acompletion",
        action="reject",
        counts={},
        value_hashes=(),
    )
    sink(audit_event, "not-a-uuid", None)
    asyncio.run(_flush(logger))

    events = _pii_events(store)
    assert len(events) == 1
    event = events[0]
    assert (event.action, event.project) == ("reject", "unassigned")


# ---------------------------------------------------------------------------
# Formas observadas en el proxy real (LiteLLM 1.114.0, T3a.2)
# ---------------------------------------------------------------------------


class TransportError(Exception):
    """Base de httpx: los errores de red del proveedor llegan sin código HTTP."""


class RemoteProtocolError(TransportError):
    pass


def _cut_error(*, is_pre_first_chunk: bool = False) -> Exception:
    """LiteLLM entrega un error de conexión 500 cuya causa es el corte del stream."""
    error = APIConnectionError(f"cut {DNI}")
    error.status_code = 500  # type: ignore[attr-defined]
    error.__cause__ = MidStreamFallbackError(is_pre_first_chunk=is_pre_first_chunk)
    return error


async def _fail(logger: FinopsLogger, data: dict[str, Any], error: Exception, **slo: Any) -> None:
    await logger.async_log_failure_event(
        kwargs={
            "litellm_params": {"metadata": data["metadata"]},
            "exception": error,
            "standard_logging_object": _slo(**slo),
        },
        response_obj=None,
        start_time=T0,
        end_time=T0,
    )


async def _final_failure(logger: FinopsLogger, data: dict[str, Any], error: Exception) -> None:
    await logger.async_post_call_failure_hook(
        request_data=data, original_exception=error, user_api_key_dict=_key("finrag--smoke")
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_real_stream_cut_by_provider(reverse: bool) -> None:
    logger, store, _, _, _, _ = _make_harness()
    slo: dict[str, Any] = {
        "model_group": "mock-primary",
        "prompt_tokens": 9,
        "completion_tokens": 2,
        "response_cost": 0.000013,
    }

    async def _run() -> None:
        data = await _start_request(logger, "mock-primary")
        final = {**data, "stream": True, "response_cost": 0.000013}
        final["standard_logging_object"] = _slo(**slo)
        steps = [
            lambda: _fail(logger, data, RemoteProtocolError("peer closed"), **slo),
            lambda: _final_failure(logger, final, _cut_error()),
        ]
        for step in reversed(steps) if reverse else steps:
            await step()
        await logger.async_close_proxy()

    asyncio.run(_run())
    events = _llm_events(store)
    assert len(events) == 1
    event = events[0]
    assert event.status == "provider_interrupted"
    assert (event.model_requested, event.model_served) == ("mock-primary", "mock-primary")
    assert (event.input_tokens, event.output_tokens) == (9, 2)
    assert event.cost_usd == Decimal("0.000013")
    assert event.error_category == "connection"
    assert event.fallback_used is False


def test_real_secondary_cut_after_fallback_keeps_its_cost() -> None:
    """El aviso final trae el coste del secundario, pero el detalle del primario."""
    logger, store, _, _, _, _ = _make_harness()
    primary: dict[str, Any] = {
        "model_group": "mock-primary",
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "response_cost": 0.0,
    }

    async def _run() -> None:
        data = await _start_request(logger, "mock-primary")
        error = ServiceUnavailableError()
        await _fail(logger, data, error, **primary)
        await logger.log_success_fallback_event(
            original_model_group="mock-primary",
            kwargs={"metadata": data["metadata"]},
            original_exception=error,
        )
        final = {**data, "stream": True, "response_cost": 0.000021}
        final["standard_logging_object"] = _slo(**primary)
        await _final_failure(logger, final, _cut_error())
        await logger.async_close_proxy()

    asyncio.run(_run())
    events = _llm_events(store)
    assert len(events) == 1
    event = events[0]
    assert event.status == "provider_interrupted"
    assert event.fallback_used is True
    assert event.error_category == "unavailable"
    assert event.cost_usd == Decimal("0.000021")
    # El detalle recibido es del primario: no se atribuye al secundario.
    assert (event.model_served, event.input_tokens, event.output_tokens) == (None, None, None)


@pytest.mark.parametrize(
    "error", [ServiceUnavailableError(status_code=503), _cut_error(is_pre_first_chunk=True)]
)
def test_real_failure_before_first_chunk_is_provider_error(error: Exception) -> None:
    logger, store, _, _, _, _ = _make_harness()

    async def _run() -> None:
        data = await _start_request(logger, "mock-primary")
        await _final_failure(logger, {**data, "stream": True, "response_cost": 0.0}, error)
        await logger.async_close_proxy()

    asyncio.run(_run())
    events = _llm_events(store)
    assert len(events) == 1
    assert (events[0].status, events[0].cost_usd) == ("provider_error", None)


def test_cyclic_exception_cause_does_not_hang() -> None:
    logger, store, _, _, _, _ = _make_harness()
    first, second = RuntimeError("a"), RuntimeError("b")
    first.__cause__, second.__cause__ = second, first

    async def _run() -> None:
        await _final_failure(logger, await _start_request(logger), first)
        await logger.async_close_proxy()

    asyncio.run(_run())
    assert [event.status for event in _llm_events(store)] == ["provider_error"]


def test_unexpected_build_error_loses_only_that_event(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    logger, store, _, _, _, _ = _make_harness()
    original_build = mod.build_event
    calls = 0

    def _fail_first(*args: Any, **kwargs: Any) -> LlmEvent:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError(f"boom {DNI}")
        return original_build(*args, **kwargs)

    monkeypatch.setattr(mod, "build_event", _fail_first)

    async def _run() -> None:
        for _ in range(2):
            await _succeed(logger, await _start_request(logger))
        await logger.async_close_proxy()

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        asyncio.run(_run())
    assert len(_llm_events(store)) == 1
    assert len(_loss_warnings(caplog)) == 1
    assert DNI not in caplog.text


# ---------------------------------------------------------------------------
# Caídas de la base (T3b)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status_code", [500, 503])
def test_proxy_outage_before_pre_call_creates_no_row(status_code: int) -> None:
    """El proxy no puede verificar el gasto: no es un error del cliente ni del proveedor."""
    logger, store, _, _, _, _ = _make_harness()

    async def _run() -> None:
        await logger.async_post_call_failure_hook(
            request_data={"model": "mock-chat", "call_type": "acompletion"},
            original_exception=ServiceUnavailableError(status_code=status_code),
            user_api_key_dict=_key("llmgate--smoke"),
        )
        await logger.async_close_proxy()

    asyncio.run(_run())
    assert _llm_events(store) == []


def test_untracked_error_without_code_is_not_blamed_on_the_client() -> None:
    """Sin código no se sabe qué falló: no puede quedar como petición inválida a coste 0."""
    logger, store, _, _, _, _ = _make_harness()

    async def _run() -> None:
        await logger.async_post_call_failure_hook(
            request_data={"model": "mock-chat", "call_type": "acompletion"},
            original_exception=RuntimeError("fallo interno"),
            user_api_key_dict=_key("llmgate--smoke"),
        )
        await logger.async_close_proxy()

    asyncio.run(_run())
    assert _llm_events(store) == []


def test_untracked_499_border_is_still_recorded() -> None:
    logger, store, _, _, _, _ = _make_harness()

    async def _run() -> None:
        await logger.async_post_call_failure_hook(
            request_data={"model": "mock-chat", "call_type": "acompletion"},
            original_exception=BadRequestError(499),
            user_api_key_dict=_key("llmgate--smoke"),
        )
        await logger.async_close_proxy()

    asyncio.run(_run())
    assert len(_llm_events(store)) == 1


def test_events_wait_for_the_store_and_are_saved_once_on_recovery(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryEventStore(failures=[StoreUnavailable("db down")] * 3)
    logger, _, _, _, _, _ = _make_harness(store=store)

    async def _run() -> None:
        for _ in range(2):
            await _succeed(logger, await _start_request(logger))
        for _ in range(3):
            await logger.flush_once()
            assert store.events == []
        await logger.flush_once()

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        asyncio.run(_run())
    assert len({event.request_id for event in _llm_events(store)}) == 2
    assert len(store.events) == 2
    assert _loss_warnings(caplog) == []
