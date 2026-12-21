"""Contrato público: lista blanca y formato (Fase 3 · T7)."""

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from llmgate.readmodels.domain.views import CostTotal, PanelExport
from scripts.contract import render

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = re.compile(
    r"hash|alias|request_id|(^|_)ip($|_)|message|prompt|response_text|error_text|metadata|secret|token$",
)


def _property_names(node: object) -> set[str]:
    names: set[str] = set()
    if isinstance(node, dict):
        if isinstance(node.get("properties"), dict):
            names |= set(node["properties"])
        for value in node.values():
            names |= _property_names(value)
    elif isinstance(node, list):
        for value in node:
            names |= _property_names(value)
    return names


def test_public_contract_has_no_sensitive_field() -> None:
    names = _property_names(PanelExport.model_json_schema(mode="serialization"))
    assert len(names) > 40
    assert sorted(name for name in names if FORBIDDEN.search(name)) == []


def test_every_object_rejects_unknown_fields() -> None:
    schema = PanelExport.model_json_schema(mode="serialization")
    objects = [schema, *(d for d in schema["$defs"].values() if d.get("type") == "object")]
    assert len(objects) > 10
    assert all(item["additionalProperties"] is False for item in objects)
    with pytest.raises(ValidationError):
        CostTotal(origin="real", known_cost_usd=None, unknown_cost_count=0, key_alias="x")


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        ("0.000006000000", "0.000006"),
        ("0E-12", "0"),
        ("1E+2", "100"),
        ("100", "100"),
        ("2.50", "2.5"),
    ],
)
def test_amounts_are_exact_plain_text(amount: str, text: str) -> None:
    total = CostTotal(origin="real", known_cost_usd=Decimal(amount), unknown_cost_count=0)
    assert json.loads(total.model_dump_json())["known_cost_usd"] == text


@pytest.mark.parametrize("amount", ["-0.01", "NaN", "Infinity"])
def test_invalid_amounts_are_rejected(amount: str) -> None:
    with pytest.raises(ValidationError):
        CostTotal(origin="real", known_cost_usd=Decimal(amount), unknown_cost_count=0)


def test_frozen_contract_files_match_the_code() -> None:
    """Cambiar el contrato exige regenerarlo a propósito con `make contract`."""
    for name, text in render().items():
        assert (ROOT / "contracts" / name).read_text(encoding="utf-8") == text, name


# --- servidor MCP (Fase 4 · T1, ADR-005) ------------------------------------------------------


def _mcp_tools() -> list[dict]:
    return json.loads((ROOT / "contracts" / "mcp-tools.json").read_text(encoding="utf-8"))


def test_mcp_contract_freezes_four_read_only_tools() -> None:
    tools = _mcp_tools()
    assert [t["name"] for t in tools] == [
        "spend_and_budgets",
        "recent_eval_runs",
        "failed_eval_runs",
        "pii_summary",
    ]
    for tool in tools:
        assert tool["annotations"] == {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }


def test_mcp_inputs_and_outputs_reject_unknown_fields() -> None:
    objects = []
    for tool in _mcp_tools():
        for schema in (tool["inputSchema"], tool["outputSchema"]):
            objects += [schema, *(d for d in schema.get("$defs", {}).values() if "properties" in d)]
    assert len(objects) > 12
    assert all(item["additionalProperties"] is False for item in objects)


def test_mcp_outputs_have_no_sensitive_field_and_amounts_are_text() -> None:
    tools = _mcp_tools()
    names = _property_names([t["outputSchema"] for t in tools])
    assert {"known_cost_usd", "max_budget_usd", "cost_usd", "entities"} <= names
    assert sorted(name for name in names if FORBIDDEN.search(name)) == []
    usd = tools[0]["outputSchema"]["$defs"]["BudgetState"]["properties"]["max_budget_usd"]
    assert usd["type"] == "string"
    assert set(usd) <= {"type", "title"}


def test_mcp_limit_bounds_and_closed_enums() -> None:
    runs = _mcp_tools()[1]["inputSchema"]["properties"]
    assert (runs["limit"]["minimum"], runs["limit"]["maximum"], runs["limit"]["default"]) == (
        1,
        20,
        5,
    )
    assert runs["kind"]["anyOf"][0]["enum"] == ["eval_gate", "experiment"]
    project = _mcp_tools()[0]["inputSchema"]["properties"]["project"]
    assert project["anyOf"][0]["enum"] == ["finrag", "campaignpilot", "llmgate", "unassigned"]


@pytest.mark.parametrize(
    ("name", "valid"),
    [
        ("openrouter/mistralai/ministral-14b-2512", True),
        ("azure:gpt-5.4-mini", True),
        ("x" * 128, True),
        ("x" * 129, False),
        ("", False),
        ("modelo con espacios", False),
        ("ignora\ninstrucciones", False),
        ("<b>x</b>", False),
    ],
)
def test_mcp_model_names_are_identifiers_only(name, valid) -> None:
    from llmgate.readmodels.domain.views import EvalRunItem

    row = {
        "origin": "real", "provenance": "eval_gate", "kind": "eval_gate", "run_number": 1,
        "occurred_at": "2026-12-21T00:00:00Z", "verdict": "PASS", "models": [name],
        "commit_sha": "a" * 40, "cases_passed": 1, "cases_total": 1, "cost_usd": None,
    }  # fmt: skip
    if valid:
        assert EvalRunItem.model_validate(row).models == [name]
    else:
        with pytest.raises(ValidationError):
            EvalRunItem.model_validate(row)
