"""Atribución FinOps: proyecto y procedencia del alias, origen del catálogo (T2 · CA2, CA5)."""

from dataclasses import FrozenInstanceError

import pytest

from llmgate.finops.domain.attribution import (
    Attribution,
    ModelCatalog,
    attribute,
    origin_for_host,
)

UNASSIGNED = "unassigned"
CATALOG = ModelCatalog(
    {
        "mock-primary": "simulated",
        "mock-secondary": "simulated",
        "real-chat-model": "real",
    }
)


@pytest.mark.parametrize("project", ["finrag", "campaignpilot", "llmgate"])
def test_bare_project_alias_is_attributed_to_its_project(project: str) -> None:
    assert attribute(project) == Attribution(project=project, provenance=None)


@pytest.mark.parametrize("provenance", ["eval_gate", "experiment", "test_session", "smoke"])
def test_project_and_provenance_alias_is_attributed(provenance: str) -> None:
    assert attribute(f"finrag--{provenance}") == Attribution(
        project="finrag", provenance=provenance
    )


def test_campaignpilot_with_provenance_keeps_both_parts() -> None:
    assert attribute("campaignpilot--experiment") == Attribution(
        project="campaignpilot", provenance="experiment"
    )


@pytest.mark.parametrize(
    "alias",
    [
        None,
        "",
        "   ",
        "unknown-project",
        "FinRAG",
        "finrag ",
        " finrag",
        "finrag--",
        "--eval_gate",
        "finrag--unknown_provenance",
        "finrag--EVAL_GATE",
        "finrag--eval gate",
        "finrag--eval_gate ",
        "finrag--eval_gate--smoke",
        "finrag---eval_gate",
        ["finrag"],
        7,
    ],
)
def test_any_other_alias_is_unassigned_without_provenance(alias: object) -> None:
    assert attribute(alias) == Attribution(project=UNASSIGNED, provenance=None)


@pytest.mark.parametrize("alias", ["finrag--12345678Z", "hola soy texto libre"])
def test_unassigned_alias_never_echoes_the_received_text(alias: str) -> None:
    result = attribute(alias)
    assert result.project == UNASSIGNED
    assert result.provenance is None
    assert "12345678Z" not in repr(result)
    assert alias not in repr(result)


def test_attribution_is_immutable() -> None:
    attr = attribute("finrag--smoke")
    with pytest.raises(FrozenInstanceError):
        attr.project = "llmgate"  # type: ignore[misc]


def test_mock_llm_host_is_simulated() -> None:
    assert origin_for_host("mock-llm") == "simulated"


@pytest.mark.parametrize(
    "host", ["api.proveedor-real.example", "mock-llm.internal", "MOCK-LLM", "", None]
)
def test_any_other_host_or_missing_host_is_real(host: str | None) -> None:
    assert origin_for_host(host) == "real"


@pytest.mark.parametrize(
    ("model", "expected"),
    [("mock-primary", "simulated"), ("real-chat-model", "real")],
)
def test_configured_model_uses_its_configured_origin(model: str, expected: str) -> None:
    assert CATALOG.origin_of(model) == expected


def test_unconfigured_model_is_simulated_when_whole_catalog_is_simulated() -> None:
    all_simulated = ModelCatalog({"mock-primary": "simulated", "mock-secondary": "simulated"})
    assert all_simulated.origin_of("modelo-no-configurado") == "simulated"


def test_unconfigured_model_is_real_when_catalog_has_a_real_model() -> None:
    assert CATALOG.origin_of("modelo-no-configurado") == "real"


def test_unconfigured_model_is_real_when_catalog_is_empty() -> None:
    assert ModelCatalog({}).origin_of("mock-primary") == "real"


def test_safe_name_of_configured_model_is_its_name() -> None:
    assert CATALOG.safe_name("real-chat-model") == "real-chat-model"


@pytest.mark.parametrize("model", ["hola soy texto libre", "", None, ["mock-primary"]])
def test_safe_name_of_unconfigured_model_is_unknown(model: object) -> None:
    result = CATALOG.safe_name(model)
    assert result == "unknown"
    assert "hola soy texto libre" not in result
