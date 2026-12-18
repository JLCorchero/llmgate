"""Registro de prompts (T3): modelo `PromptSpec`, ramas de `check_versioning` y `check_pricing`."""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from llmgate.gate.adapters.prompt_files import FilePromptSource
from llmgate.gate.domain.prompts import (
    PromptSpec,
    VersioningReport,
    check_pricing,
    check_versioning,
)

ROOT = Path(__file__).resolve().parents[2]
PID = "finrag.answer"
TEMPLATE = [
    {"role": "system", "content": "Eres el asistente de FinRAG."},
    {"role": "user", "content": "Pregunta: hola"},
]
CHANGED_TEMPLATE = [
    {"role": "system", "content": "Otra instrucción."},
    {"role": "user", "content": "Pregunta: hola"},
]


def _spec(**overrides: object) -> PromptSpec:
    data: dict[str, object] = {
        "id": PID,
        "version": "1.0.0",
        "owner": "finrag",
        "model": "canary-chat",
        "canary_cases": "evals/canary/cases.yaml",
        "template": TEMPLATE,
        "output_schema": {"type": "object", "properties": {}},
    }
    data.update(overrides)
    return PromptSpec.model_validate(data)


def _run(base: PromptSpec | None, head: PromptSpec | None) -> VersioningReport:
    base_map = {} if base is None else {base.id: base}
    head_map = {} if head is None else {head.id: head}
    return check_versioning(base_map, head_map)


BASE = _spec()


# --- Modelo PromptSpec ---------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["1.0", "v1.0.0", "01.0.0", "1.0.0-rc1", "1.0.0.0"])
def test_invalid_semver_is_rejected(version: str) -> None:
    with pytest.raises(ValidationError):
        _spec(version=version)


def test_valid_semver_exposes_version_tuple() -> None:
    assert _spec(version="1.10.2").version_tuple == (1, 10, 2)


@pytest.mark.parametrize(
    "overrides",
    [{"owner": "otro"}, {"campo_inventado": 1}],
    ids=["owner_fuera_de_literal", "campo_extra"],
)
def test_unknown_owner_or_extra_field_is_rejected(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _spec(**overrides)


def test_message_role_is_closed() -> None:
    with pytest.raises(ValidationError):
        _spec(template=[{"role": "assistant", "content": "hola"}])


# --- check_versioning: una prueba por rama -------------------------------------------------------


@pytest.mark.parametrize(
    ("base", "head", "errors", "notes"),
    [
        pytest.param(
            BASE,
            _spec(template=CHANGED_TEMPLATE),
            [f"version_not_bumped:{PID}"],
            [],
            id="template_sin_subir_version",
        ),
        pytest.param(
            BASE,
            _spec(model="otro-modelo"),
            [f"version_not_bumped:{PID}"],
            [],
            id="model_sin_subir_version",
        ),
        pytest.param(
            BASE,
            _spec(output_schema={"type": "string"}),
            [f"version_not_bumped:{PID}"],
            [],
            id="output_schema_sin_subir_version",
        ),
        pytest.param(
            _spec(version="1.1.0"),
            _spec(canary_cases="otro/cases.yaml"),
            [f"version_decreased:{PID}"],
            [],
            id="version_baja_solo_canary",
        ),
        pytest.param(
            _spec(version="1.1.0"),
            _spec(template=CHANGED_TEMPLATE, owner="campaignpilot"),
            [f"version_decreased:{PID}"],
            [],
            id="version_baja_con_otros_campos",
        ),
        pytest.param(None, _spec(), [], [f"added:{PID}"], id="prompt_nuevo_1_0_0_valido"),
        pytest.param(
            None,
            _spec(version="0.9.9"),
            [f"invalid_initial_version:{PID}"],
            [f"added:{PID}"],
            id="prompt_nuevo_0_9_9_invalido",
        ),
        pytest.param(BASE, None, [], [f"removed:{PID}"], id="prompt_eliminado"),
        pytest.param(
            BASE,
            _spec(canary_cases="otro/cases.yaml"),
            [],
            [],
            id="solo_canary_cases_no_exige_bump",
        ),
        pytest.param(BASE, _spec(owner="campaignpilot"), [], [], id="solo_owner_no_exige_bump"),
        pytest.param(BASE, _spec(), [], [], id="nada_cambia_misma_version"),
        pytest.param(BASE, _spec(version="1.0.1"), [], [], id="bump_sin_cambios_no_da_error"),
        pytest.param(
            BASE,
            _spec(version="1.1.0", template=CHANGED_TEMPLATE),
            [],
            [],
            id="bump_con_cambio_de_template",
        ),
    ],
)
def test_check_versioning_branch(
    base: PromptSpec | None, head: PromptSpec | None, errors: list[str], notes: list[str]
) -> None:
    report = _run(base, head)
    assert report.errors == errors
    assert report.notes == notes


# Fronteras de comparación: semver se compara como tupla numérica, no como texto.


def test_minor_10_is_greater_than_minor_9() -> None:
    report = _run(_spec(version="1.9.0"), _spec(version="1.10.0", template=CHANGED_TEMPLATE))
    assert report.errors == []


def test_version_10_to_9_is_decreased() -> None:
    report = _run(_spec(version="1.10.0"), _spec(version="1.9.0"))
    assert report.errors == [f"version_decreased:{PID}"]


def test_initial_version_boundary_is_1_0_0_not_0_9_9() -> None:
    assert _run(None, _spec(version="1.0.0")).errors == []
    assert _run(None, _spec(version="0.9.9")).errors == [f"invalid_initial_version:{PID}"]


# --- check_pricing -------------------------------------------------------------------------------

PRICING = {"canary-chat": {"input_usd_per_token": 1.0e-7, "output_usd_per_token": 4.0e-7}}


def test_model_with_tariff_has_no_pricing_error() -> None:
    assert check_pricing({PID: BASE}, PRICING) == []


def test_model_without_tariff_is_reported() -> None:
    head = {PID: _spec(model="modelo-sin-tarifa")}
    assert check_pricing(head, PRICING) == [f"model_without_pricing:{PID}"]


def test_empty_pricing_table_reports_every_prompt() -> None:
    head = {PID: BASE, "campaignpilot.copy": _spec(id="campaignpilot.copy", owner="campaignpilot")}
    assert check_pricing(head, {}) == [
        "model_without_pricing:campaignpilot.copy",
        f"model_without_pricing:{PID}",
    ]


# --- Prompts reales del repositorio --------------------------------------------------------------


def test_real_prompts_load_and_pass_versioning() -> None:
    head = FilePromptSource(ROOT).load_head()
    assert sorted(head) == ["campaignpilot.copy", "finrag.answer"]
    report = check_versioning(head, head)
    assert report.errors == []
    assert report.notes == []


def test_real_prompts_have_tariffs_in_gate_policy() -> None:
    head = FilePromptSource(ROOT).load_head()
    gate = yaml.safe_load((ROOT / "policies" / "gate.yaml").read_text(encoding="utf-8"))
    assert check_pricing(head, gate["canary"]["model_pricing"]) == []
