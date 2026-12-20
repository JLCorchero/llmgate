"""Tests del caso de uso `create_project_key` (Fase 3 · T4 · Entrega 1 ROJO)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from llmgate.finops.application.create_project_key import ProjectKeyError, create_project_key
from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.finops.fakes import FakeKeyIssuer, InMemoryBudgetRegistry
from llmgate.finops.ports import (
    KeyIssueUnknown,
    KeyNotIssued,
    StoreRejected,
    StoreUnavailable,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
SEEDED_DNI = "12345678Z"
FAKE_KEY = "sk-fake-virt-999"
FAKE_PASSWORD = "pw-fake-secret-999"  # noqa: S105


def _budget() -> ProjectBudget:
    return ProjectBudget(
        origin="simulated",
        provenance="test_session",
        project="campaignpilot",
        key_alias="campaignpilot--test_session",
        max_budget_usd=Decimal("0.01"),
        period="1d",
        models=("mock-primary", "mock-secondary"),
    )


def _assert_no_secrets(exc: BaseException) -> None:
    text = str(exc)
    assert SEEDED_DNI not in text
    assert FAKE_KEY not in text
    assert FAKE_PASSWORD not in text
    assert exc.__cause__ is None
    assert exc.__context__ is None or exc.__suppress_context__


def test_happy_path_checks_registers_then_issues_in_order() -> None:
    calls: list[str] = []
    registry = InMemoryBudgetRegistry(calls=calls)
    issuer = FakeKeyIssuer(issued_key=FAKE_KEY, calls=calls)
    budget = _budget()

    result = create_project_key(budget, registry, issuer, NOW)

    assert result == FAKE_KEY
    assert calls == ["alias_exists", "register", "issue"]
    assert registry.entries[budget.key_alias] == (budget, NOW)
    assert issuer.issued_budgets == [budget]


def test_active_alias_is_rejected_without_touching_registry_or_issuer() -> None:
    calls: list[str] = []
    budget = _budget()
    registry = InMemoryBudgetRegistry(calls=calls)
    issuer = FakeKeyIssuer(existing_aliases={budget.key_alias}, calls=calls)

    with pytest.raises(ProjectKeyError) as info:
        create_project_key(budget, registry, issuer, NOW)

    assert info.value.code == "alias_already_active"
    _assert_no_secrets(info.value)
    assert calls == ["alias_exists"]
    assert registry.entries == {}
    assert issuer.issued_budgets == []
    assert issuer.revoked_aliases == []


def test_alias_check_failure_touches_nothing() -> None:
    calls: list[str] = []
    registry = InMemoryBudgetRegistry(calls=calls)
    issuer = FakeKeyIssuer(
        alias_exists_error=KeyIssueUnknown(f"{SEEDED_DNI} {FAKE_PASSWORD}"), calls=calls
    )

    with pytest.raises(ProjectKeyError) as info:
        create_project_key(_budget(), registry, issuer, NOW)

    assert info.value.code == "alias_check_failed"
    _assert_no_secrets(info.value)
    assert calls == ["alias_exists"]


@pytest.mark.parametrize(
    "error",
    [
        StoreUnavailable(f"{SEEDED_DNI} {FAKE_PASSWORD}"),
        StoreRejected(f"{SEEDED_DNI} {FAKE_PASSWORD}"),
        RuntimeError(f"{SEEDED_DNI} {FAKE_PASSWORD}"),
    ],
    ids=["unavailable", "rejected", "unexpected"],
)
def test_register_failure_never_calls_issue(error: Exception) -> None:
    calls: list[str] = []
    registry = InMemoryBudgetRegistry(error=error, calls=calls)
    issuer = FakeKeyIssuer(issued_key=FAKE_KEY, calls=calls)

    with pytest.raises(ProjectKeyError) as info:
        create_project_key(_budget(), registry, issuer, NOW)

    assert info.value.code == "budget_not_registered"
    _assert_no_secrets(info.value)
    assert calls == ["alias_exists", "register"]
    assert issuer.issued_budgets == []
    assert issuer.revoked_aliases == []


def test_key_not_issued_does_not_revoke_and_keeps_registered_budget() -> None:
    calls: list[str] = []
    budget = _budget()
    registry = InMemoryBudgetRegistry(calls=calls)
    issuer = FakeKeyIssuer(
        issue_error=KeyNotIssued(f"{SEEDED_DNI} {FAKE_KEY} {FAKE_PASSWORD}"),
        calls=calls,
    )

    with pytest.raises(ProjectKeyError) as info:
        create_project_key(budget, registry, issuer, NOW)

    assert info.value.code == "key_not_issued"
    _assert_no_secrets(info.value)
    assert calls == ["alias_exists", "register", "issue"]
    assert budget.key_alias in registry.entries
    assert issuer.revoked_aliases == []


@pytest.mark.parametrize(
    "issue_error",
    [
        KeyIssueUnknown(f"{SEEDED_DNI} {FAKE_KEY} {FAKE_PASSWORD}"),
        RuntimeError(f"boom {SEEDED_DNI} {FAKE_KEY} {FAKE_PASSWORD}"),
    ],
    ids=["key_issue_unknown", "unexpected_exception"],
)
def test_unknown_issue_failure_revokes_and_reports_key_not_issued(
    issue_error: Exception,
) -> None:
    calls: list[str] = []
    budget = _budget()
    registry = InMemoryBudgetRegistry(calls=calls)
    issuer = FakeKeyIssuer(issue_error=issue_error, calls=calls)

    with pytest.raises(ProjectKeyError) as info:
        create_project_key(budget, registry, issuer, NOW)

    assert info.value.code == "key_not_issued"
    _assert_no_secrets(info.value)
    assert calls == ["alias_exists", "register", "issue", "revoke"]
    assert issuer.revoked_aliases == [budget.key_alias]


def test_unknown_issue_failure_with_failed_revoke_reports_key_state_unknown() -> None:
    calls: list[str] = []
    budget = _budget()
    registry = InMemoryBudgetRegistry(calls=calls)
    issuer = FakeKeyIssuer(
        issue_error=KeyIssueUnknown(f"{SEEDED_DNI} {FAKE_KEY}"),
        revoke_error=KeyIssueUnknown(f"{FAKE_PASSWORD}"),
        calls=calls,
    )

    with pytest.raises(ProjectKeyError) as info:
        create_project_key(budget, registry, issuer, NOW)

    assert info.value.code == "key_state_unknown"
    _assert_no_secrets(info.value)
    assert calls == ["alias_exists", "register", "issue", "revoke"]
