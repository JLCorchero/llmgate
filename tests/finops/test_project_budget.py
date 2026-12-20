"""Tests del dominio `ProjectBudget` (Fase 3 · T4 · Entrega 1 ROJO)."""

from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.project_budget import (
    MAX_PROJECT_BUDGET_USD,
    BudgetRejected,
    build_project_budget,
)

SEEDED_DNI = "12345678Z"

CATALOG = ModelCatalog(
    {
        "mock-primary": "simulated",
        "mock-secondary": "simulated",
        "openrouter-small": "real",
        "openrouter-large": "real",
    }
)


def _valid_kwargs(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "project": "finrag",
        "provenance": None,
        "max_budget_usd": Decimal("1.50"),
        "period": "7d",
        "models": ["mock-primary"],
        "catalog": CATALOG,
    }
    base.update(overrides)
    return base


def test_build_project_budget_without_provenance_is_immutable() -> None:
    budget = build_project_budget(**_valid_kwargs())  # type: ignore[arg-type]

    assert budget.project == "finrag"
    assert budget.provenance is None
    assert budget.key_alias == "finrag"
    assert budget.max_budget_usd == Decimal("1.50")
    assert budget.period == "7d"
    assert budget.models == ("mock-primary",)
    assert budget.origin == "simulated"

    with pytest.raises(FrozenInstanceError):
        budget.max_budget_usd = Decimal("2.00")  # type: ignore[misc]


def test_build_project_budget_with_provenance_and_real_models() -> None:
    budget = build_project_budget(
        **_valid_kwargs(  # type: ignore[arg-type]
            project="campaignpilot",
            provenance="test_session",
            max_budget_usd=MAX_PROJECT_BUDGET_USD,
            period="30d",
            models=["openrouter-small", "openrouter-large"],
        )
    )

    assert budget.project == "campaignpilot"
    assert budget.provenance == "test_session"
    assert budget.key_alias == "campaignpilot--test_session"
    assert budget.max_budget_usd == Decimal("40")
    assert budget.period == "30d"
    assert budget.models == ("openrouter-small", "openrouter-large")
    assert budget.origin == "real"


def test_model_catalog_contains_checks_exact_name() -> None:
    assert CATALOG.contains("mock-primary") is True
    assert CATALOG.contains("mock-primar") is False
    assert CATALOG.contains("unknown") is False
    assert CATALOG.contains(123) is False


@pytest.mark.parametrize("period", ["total", "1d", "7d", "30d"])
def test_valid_periods_are_accepted(period: str) -> None:
    budget = build_project_budget(**_valid_kwargs(period=period))  # type: ignore[arg-type]
    assert budget.period == period


@pytest.mark.parametrize(
    "project",
    ["unassigned", "", "FINRAG", "finrag ", "finrag--smoke", "other", SEEDED_DNI, 123],
)
def test_invalid_project_is_rejected_without_echo(project: object) -> None:
    with pytest.raises(BudgetRejected) as info:
        build_project_budget(**_valid_kwargs(project=project))  # type: ignore[arg-type]
    assert info.value.code == "invalid_alias"
    assert SEEDED_DNI not in str(info.value)


@pytest.mark.parametrize(
    "provenance",
    ["", "unknown", "TEST_SESSION", "smoke--extra", "finrag", SEEDED_DNI, 123],
)
def test_invalid_provenance_is_rejected_without_echo(provenance: object) -> None:
    with pytest.raises(BudgetRejected) as info:
        build_project_budget(**_valid_kwargs(provenance=provenance))  # type: ignore[arg-type]
    assert info.value.code == "invalid_alias"
    assert SEEDED_DNI not in str(info.value)


@pytest.mark.parametrize(
    "amount",
    [
        Decimal("0"),
        Decimal("-0.01"),
        Decimal("40.000000000001"),
        # Más de 12 decimales: la columna lo redondearía a 0.
        Decimal("0.0000000000001"),
        Decimal("41"),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        1.0,
        1,
        "1.0",
        True,
        None,
    ],
)
def test_invalid_budget_amount_is_rejected(amount: object) -> None:
    with pytest.raises(BudgetRejected) as info:
        build_project_budget(**_valid_kwargs(max_budget_usd=amount))  # type: ignore[arg-type]
    assert info.value.code == "invalid_budget"


def test_budget_at_exact_boundaries_is_accepted() -> None:
    low = build_project_budget(
        **_valid_kwargs(max_budget_usd=Decimal("0.000000000001"))  # type: ignore[arg-type]
    )
    high = build_project_budget(
        **_valid_kwargs(max_budget_usd=MAX_PROJECT_BUDGET_USD)  # type: ignore[arg-type]
    )
    assert low.max_budget_usd == Decimal("0.000000000001")
    assert high.max_budget_usd == Decimal("40")


@pytest.mark.parametrize("period", ["", "2d", "1h", "30m", "TOTAL", SEEDED_DNI, None])
def test_invalid_period_is_rejected_without_echo(period: object) -> None:
    with pytest.raises(BudgetRejected) as info:
        build_project_budget(**_valid_kwargs(period=period))  # type: ignore[arg-type]
    assert info.value.code == "invalid_period"
    assert SEEDED_DNI not in str(info.value)


@pytest.mark.parametrize(
    ("models", "expected_code"),
    [
        ([], "invalid_models"),
        (["mock-primary", "mock-primary"], "invalid_models"),
        (["no-configurado"], "invalid_models"),
        ([SEEDED_DNI], "invalid_models"),
        ([123], "invalid_models"),
        (["mock-primary", "openrouter-small"], "mixed_origin"),
    ],
    ids=["empty", "duplicate", "unconfigured", "seeded", "non_str", "mixed_origin"],
)
def test_invalid_models_are_rejected_without_echo(models: list[object], expected_code: str) -> None:
    with pytest.raises(BudgetRejected) as info:
        build_project_budget(**_valid_kwargs(models=models))  # type: ignore[arg-type]
    assert info.value.code == expected_code
    assert SEEDED_DNI not in str(info.value)
