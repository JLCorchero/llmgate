"""Rutas y límites de la API de lectura (Fase 3 · T7)."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from llmgate.api.app import create_app
from llmgate.readmodels.domain.records import BudgetRecord
from llmgate.readmodels.fakes import InMemoryReadStore

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
PATHS = ["costs", "budgets", "fallbacks", "eval-runs", "pii"]


def _client(store: InMemoryReadStore | None = None) -> TestClient:
    return TestClient(create_app(store or InMemoryReadStore(), clock=lambda: NOW))


def _budgets(count: int) -> InMemoryReadStore:
    return InMemoryReadStore(
        budget=[
            BudgetRecord(
                origin="real",
                provenance=None,
                project="finrag",
                created_at=NOW.replace(microsecond=n),
                max_budget_usd=Decimal("1"),
                period="total",
            )
            for n in range(count)
        ]
    )


def test_openapi_only_has_get_routes() -> None:
    root = Path(__file__).resolve().parents[2]
    spec = json.loads((root / "contracts" / "openapi.json").read_text(encoding="utf-8"))
    assert set(spec["paths"]) == {"/health", *(f"/api/v1/{path}" for path in PATHS)}
    assert all(set(methods) == {"get"} for methods in spec["paths"].values())
    assert "HTTPValidationError" not in spec["components"]["schemas"]


@pytest.mark.parametrize("path", PATHS)
def test_empty_section_is_a_list_and_null(path: str) -> None:
    body = _client().get(f"/api/v1/{path}").json()
    assert (body["items"], body["total"], body["data_until"]) == ([], 0, None)


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize(
    ("query", "status"),
    [
        ("limit=1", 200),
        ("limit=100", 200),
        ("limit=0", 422),
        ("limit=-1", 422),
        ("limit=101", 422),
        ("offset=0", 200),
        ("offset=-1", 422),
    ],
)
def test_page_bounds(path: str, query: str, status: int) -> None:
    assert _client().get(f"/api/v1/{path}?{query}").status_code == status


def test_default_page_has_fifty_rows_and_the_clock_is_used() -> None:
    body = _client(_budgets(51)).get("/api/v1/budgets").json()
    assert (len(body["items"]), body["total"]) == (50, 51)
    assert len(_client(_budgets(51)).get("/api/v1/budgets?offset=50").json()["items"]) == 1
