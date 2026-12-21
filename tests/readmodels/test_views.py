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
