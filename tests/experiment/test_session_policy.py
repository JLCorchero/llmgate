"""Tests de validación estricta de `SessionPolicy` (Fase 3 · T8d)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from llmgate.experiment.adapters.policy_file import load_session_policy
from llmgate.experiment.domain.session_policy import SessionPolicy
from llmgate.gate.domain.canary import CanaryCase, CanarySuite, EqualsAssertion

REPO_ROOT = Path(__file__).resolve().parents[2]
SESSION_POLICY_PATH = REPO_ROOT / "policies" / "session.yaml"
EXPERIMENT_CASES_PATH = REPO_ROOT / "evals" / "experiment" / "cases.yaml"


def _base_payload() -> dict[str, Any]:
    return {
        "version": 1,
        "model": "mock-chat",
        "temperature": 0,
        "client_timeout_s": 60,
        "max_total_usd": "0.05",
        "traffic": [
            {
                "project": "finrag",
                "max_budget_usd": "0.024",
                "case_ids": ["case-a", "case-pii"],
            },
            {
                "project": "campaignpilot",
                "max_budget_usd": "0.024",
                "case_ids": ["case-b"],
            },
        ],
        "budget_cut": {
            "project": "llmgate",
            "max_budget_usd": "0.002",
            "case_id": "case-a",
            "max_calls": 10,
        },
    }


def _suite(*case_ids: str) -> CanarySuite:
    return CanarySuite(
        version=1,
        cases=[
            CanaryCase(
                id=cid,
                prompt_id="test.prompt",
                max_tokens=50,
                variables={"q": "hola"},
                assertions=[EqualsAssertion(type="equals", path="answer", value="ok")],
            )
            for cid in case_ids
        ],
    )


def test_real_session_policy_loads_with_decimal_amounts() -> None:
    policy = load_session_policy(SESSION_POLICY_PATH)
    assert isinstance(policy.max_total_usd, Decimal)
    assert policy.max_total_usd == Decimal("0.05")
    assert all(isinstance(p.max_budget_usd, Decimal) for p in policy.traffic)
    assert isinstance(policy.budget_cut.max_budget_usd, Decimal)

    suite = CanarySuite.model_validate(
        yaml.safe_load(EXPERIMENT_CASES_PATH.read_text(encoding="utf-8"))
    )
    policy.validate_cases(suite)


def test_sum_of_caps_equal_to_max_total_is_accepted() -> None:
    policy = SessionPolicy.model_validate(_base_payload())
    total = sum((p.max_budget_usd for p in policy.traffic), Decimal("0"))
    assert total + policy.budget_cut.max_budget_usd == policy.max_total_usd


def test_sum_of_caps_above_max_total_by_ten_millionths_is_rejected() -> None:
    data = _base_payload()
    data["budget_cut"]["max_budget_usd"] = "0.00201"
    with pytest.raises(ValidationError):
        SessionPolicy.model_validate(data)


def test_repeated_project_in_traffic_is_rejected() -> None:
    data = _base_payload()
    data["traffic"][1]["project"] = "finrag"
    with pytest.raises(ValidationError):
        SessionPolicy.model_validate(data)


def test_budget_cut_project_reusing_traffic_project_is_rejected() -> None:
    data = _base_payload()
    data["budget_cut"]["project"] = "finrag"
    with pytest.raises(ValidationError):
        SessionPolicy.model_validate(data)


def test_empty_traffic_is_rejected() -> None:
    data = _base_payload()
    data["traffic"] = []
    with pytest.raises(ValidationError):
        SessionPolicy.model_validate(data)


@pytest.mark.parametrize("bad_case_ids", [[], [""], ["   "], ["case-a", "case-a"]])
def test_empty_or_duplicate_case_ids_are_rejected(bad_case_ids: list[str]) -> None:
    data = _base_payload()
    data["traffic"][0]["case_ids"] = bad_case_ids
    with pytest.raises(ValidationError):
        SessionPolicy.model_validate(data)


@pytest.mark.parametrize("bad_case_id", ["", "   "])
def test_empty_budget_cut_case_id_is_rejected(bad_case_id: str) -> None:
    data = _base_payload()
    data["budget_cut"]["case_id"] = bad_case_id
    with pytest.raises(ValidationError):
        SessionPolicy.model_validate(data)


def test_unknown_traffic_case_id_is_rejected() -> None:
    policy = SessionPolicy.model_validate(_base_payload())
    with pytest.raises(ValueError, match="unknown_case"):
        policy.validate_cases(_suite("case-a", "case-b"))


def test_unknown_budget_cut_case_id_is_rejected() -> None:
    data = _base_payload()
    data["budget_cut"]["case_id"] = "does-not-exist"
    policy = SessionPolicy.model_validate(data)
    with pytest.raises(ValueError, match="unknown_case"):
        policy.validate_cases(_suite("case-a", "case-pii", "case-b"))


def test_extra_field_is_rejected() -> None:
    data = _base_payload()
    data["unexpected"] = True
    with pytest.raises(ValidationError):
        SessionPolicy.model_validate(data)
