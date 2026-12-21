"""Tests de la API de solo lectura (Fase 3 · T10 · Entrega 1 · ROJO)."""

import ast
import json
import logging
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Self
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from llmgate.api.app import create_app
from llmgate.api.main import build_app
from llmgate.finops.domain.event import LlmEvent
from llmgate.readmodels.adapters.export_json import serialize_export
from llmgate.readmodels.application.export import build_export
from llmgate.readmodels.domain.records import BudgetRecord, EvalRunRecord, LlmRecord, PiiRecord
from llmgate.readmodels.fakes import InMemoryReadStore
from llmgate.readmodels.ports import ReadStoreUnavailable
from tests.api import http_checks

ROOT = Path(__file__).resolve().parents[2]
API_APP_PATH = ROOT / "src" / "llmgate" / "api" / "app.py"
API_MAIN_PATH = ROOT / "src" / "llmgate" / "api" / "main.py"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
SHA = "a" * 40


@dataclass
class _SpyReadStore:
    """Cuenta aperturas y cierres de `snapshot()` y puede fallar durante la lectura."""

    inner: InMemoryReadStore = field(default_factory=InMemoryReadStore)
    fail_on_read: Exception | None = None
    opened: int = 0
    closed: int = 0

    @contextmanager
    def snapshot(self) -> Iterator[Self]:
        self.opened += 1
        try:
            yield self
        finally:
            self.closed += 1

    def _read[T](self, value: T) -> T:
        if self.fail_on_read is not None:
            raise self.fail_on_read
        return value

    def llm_events(self) -> list[LlmRecord]:
        return self._read(list(self.inner.llm_events()))

    def budgets(self) -> list[BudgetRecord]:
        return self._read(list(self.inner.budgets()))

    def eval_runs(self) -> list[EvalRunRecord]:
        return self._read(list(self.inner.eval_runs()))

    def pii_events(self) -> list[PiiRecord]:
        return self._read(list(self.inner.pii_events()))


def _client(store: InMemoryReadStore | _SpyReadStore | None = None) -> TestClient:
    app = create_app(store or InMemoryReadStore(), clock=lambda: NOW)
    return TestClient(app, raise_server_exceptions=True, follow_redirects=False)


def _sample_store(*, unknown_only: bool = False) -> InMemoryReadStore:
    real_cost = None if unknown_only else Decimal("0.25")
    sim_cost = None if unknown_only else Decimal("0.01")
    return InMemoryReadStore(
        llm=[
            LlmEvent(
                origin="real",
                provenance="test_session",
                request_id=UUID("11111111-1111-1111-1111-111111111111"),
                occurred_at=NOW,
                project="finrag",
                call_type="chat",
                model_requested="model-real",
                model_served="model-real",
                status="success",
                input_tokens=10,
                output_tokens=5,
                cost_usd=real_cost,
                latency_ms=100,
                fallback_used=False,
                error_category=None,
            ),
            LlmEvent(
                origin="simulated",
                provenance="smoke",
                request_id=UUID("22222222-2222-2222-2222-222222222222"),
                occurred_at=NOW,
                project="campaignpilot",
                call_type="chat",
                model_requested="mock-primary",
                model_served="mock-secondary",
                status="success",
                input_tokens=20,
                output_tokens=10,
                cost_usd=sim_cost,
                latency_ms=50,
                fallback_used=True,
                error_category="unavailable",
            ),
        ],
        budget=[
            BudgetRecord(
                origin="real",
                provenance="test_session",
                project="finrag",
                created_at=NOW,
                max_budget_usd=Decimal("0.50"),
                period="total",
            )
        ],
        runs=[
            EvalRunRecord(
                origin="real",
                provenance="eval_gate",
                occurred_at=NOW,
                kind="eval_gate",
                run_number=1,
                verdict="PASS",
                models=("model-real",),
                commit_sha=SHA,
                cases_passed=12,
                cases_total=12,
                cost_usd=None if unknown_only else Decimal("0.0025"),
            )
        ],
        pii=[
            PiiRecord(
                origin="real",
                provenance="test_session",
                occurred_at=NOW,
                project="finrag",
                action="mask",
                entity_counts={"ES_DNI": 1},
            )
        ],
    )


def test_http_health_and_empty_sections() -> None:
    client = _client()
    http_checks.check_health(client)
    http_checks.check_empty_sections(client)


def test_http_422_uses_closed_error_and_hides_seeded_value() -> None:
    http_checks.check_invalid_parameters(_client(), seeded_value="SEEDED_QUERY_PARAM_99")


def test_http_404_for_unknown_and_trailing_slash() -> None:
    http_checks.check_not_found(_client())


def test_http_405_preserves_allow_header_on_all_routes() -> None:
    http_checks.check_method_not_allowed(_client())


@pytest.mark.parametrize("path", http_checks.SECTION_PATHS)
def test_503_hides_exception_text_and_is_logged_without_leak(
    path: str, caplog: pytest.LogCaptureFixture
) -> None:
    seeded = "SEEDED_503_DETAIL_XY"
    spy = _SpyReadStore(fail_on_read=ReadStoreUnavailable(seeded))
    with caplog.at_level(logging.ERROR):
        response = _client(spy).get(f"/api/v1/{path}")
    http_checks.assert_error_response(response, 503, "unavailable", forbidden_values=(seeded,))
    assert seeded not in caplog.text
    assert spy.opened == 1
    assert spy.closed == 1


@pytest.mark.parametrize("path", http_checks.SECTION_PATHS)
def test_500_does_not_reraise_and_logs_only_code_and_class(
    path: str, caplog: pytest.LogCaptureFixture
) -> None:
    seeded = "SEEDED_500_DETAIL_ZZ"
    spy = _SpyReadStore(fail_on_read=ValueError(seeded))
    with caplog.at_level(logging.ERROR):
        response = _client(spy).get(f"/api/v1/{path}")
    http_checks.assert_error_response(response, 500, "internal", forbidden_values=(seeded,))
    assert seeded not in caplog.text
    assert "ValueError" in caplog.text
    assert spy.opened == 1
    assert spy.closed == 1


@pytest.mark.parametrize("path", http_checks.SECTION_PATHS)
def test_each_section_request_opens_and_closes_one_snapshot(path: str) -> None:
    spy = _SpyReadStore(inner=_sample_store())
    response = _client(spy).get(f"/api/v1/{path}")
    assert response.status_code == 200
    assert spy.opened == 1
    assert spy.closed == 1


def test_api_sections_match_unpaginated_export() -> None:
    store = _sample_store()
    exported = json.loads(serialize_export(build_export(store, now=NOW)))
    client = _client(store)
    mapping = {
        "costs": "costs",
        "budgets": "budgets",
        "fallbacks": "fallbacks",
        "eval-runs": "eval_runs",
        "pii": "pii",
    }
    for path, export_key in mapping.items():
        response = client.get(f"/api/v1/{path}?limit=100")
        assert response.status_code == 200
        assert response.json() == exported[export_key]


def test_real_and_simulated_totals_never_sum_and_unknown_cost_is_null() -> None:
    http_checks.check_real_and_simulated_not_summed(_client(_sample_store()))
    http_checks.check_unknown_cost_is_null(_client(_sample_store(unknown_only=True)))


def test_import_main_does_not_connect_or_read_env() -> None:
    proc = subprocess.run(
        [sys.executable, "-c", "import llmgate.api.main"],
        env={},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_build_app_without_password_fails_without_exposing_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_marker = "SEMBRADO_ENTORNO_77"
    monkeypatch.delenv("LLMGATE_READER_PASSWORD", raising=False)
    monkeypatch.setenv("OTHER_TEST_VAR", env_marker)
    with pytest.raises(RuntimeError) as exc_info:
        build_app()
    assert str(exc_info.value) == "missing_reader_password"
    assert env_marker not in str(exc_info.value)


def test_build_app_with_unreachable_db_serves_health_and_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLMGATE_READER_PASSWORD", "fake-pass-1234")
    monkeypatch.setenv("LLMGATE_DB_HOST", "127.0.0.1")
    monkeypatch.setenv("LLMGATE_DB_PORT", "1")
    app = build_app()
    client = TestClient(app, raise_server_exceptions=True, follow_redirects=False)
    http_checks.check_health(client)
    http_checks.assert_error_response(client.get("/api/v1/costs"), 503, "unavailable")


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_api_app_does_not_import_adapters_or_sqlalchemy_and_main_wires_reader() -> None:
    app_modules = _imported_modules(API_APP_PATH)
    forbidden = {
        name
        for name in app_modules
        if ".adapters" in name or name.startswith(("sqlalchemy", "psycopg"))
    }
    assert forbidden == set()

    main_modules = _imported_modules(API_MAIN_PATH)
    assert "llmgate.readmodels.adapters.postgres_read" in main_modules


def test_internal_error_middleware_does_not_reraise_after_response_start(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import asyncio

    from llmgate.api.app import _InternalErrorMiddleware

    seeded = "SEEDED_AFTER_START_99"
    sent: list[dict[str, object]] = []

    async def _failing_app(scope: object, receive: object, send: object) -> None:
        del scope, receive
        assert callable(send)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError(seeded)

    async def _receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def _send(message: dict[str, object]) -> None:
        sent.append(message)

    middleware = _InternalErrorMiddleware(_failing_app)  # type: ignore[arg-type]
    with caplog.at_level(logging.ERROR):
        asyncio.run(middleware({"type": "http"}, _receive, _send))  # type: ignore[arg-type]

    assert len(sent) == 1
    assert sent[0]["type"] == "http.response.start"
    assert seeded not in caplog.text
    assert "internal" in caplog.text
    assert "RuntimeError" in caplog.text
