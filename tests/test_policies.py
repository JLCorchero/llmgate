"""Candado de pre-registro: las políticas deben coincidir con ADR-002.

Si alguien relaja un umbral o un tope sin cambiar el ADR, este test falla.
"""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ENTITIES = ["ES_DNI", "ES_NIE", "ES_IBAN", "ES_CIF", "ES_PHONE", "EMAIL_ADDRESS"]


@pytest.fixture(scope="module")
def pii() -> dict:
    return yaml.safe_load((ROOT / "policies" / "pii.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def gate() -> dict:
    return yaml.safe_load((ROOT / "policies" / "gate.yaml").read_text(encoding="utf-8"))


def test_pii_policy_covers_exactly_the_adr_entities(pii: dict) -> None:
    assert sorted(pii["entities"]) == sorted(ENTITIES)


@pytest.mark.parametrize("entity", ENTITIES)
def test_pii_placeholder_is_entity_name(pii: dict, entity: str) -> None:
    assert pii["entities"][entity]["placeholder"] == f"<{entity}>"
    assert pii["entities"][entity]["action"] in {"mask", "block"}


def test_unsupported_call_types_fail_closed(pii: dict) -> None:
    assert pii["unsupported_call_type"] == "block"


def test_phone_without_prefix_cannot_reach_threshold_alone(pii: dict) -> None:
    threshold = pii["entities"]["ES_PHONE"]["score_threshold"]
    assert pii["phone"]["base_score_without_prefix"] < threshold
    assert pii["phone"]["base_score_with_prefix"] >= threshold


@pytest.mark.parametrize(
    ("entity", "expected"),
    [
        ("ES_DNI", 0.95),
        ("ES_NIE", 0.95),
        ("ES_IBAN", 0.95),
        ("ES_CIF", 0.90),
        ("ES_PHONE", 0.90),
        ("EMAIL_ADDRESS", 0.90),
    ],
)
def test_gate_recall_floors_match_adr(gate: dict, entity: str, expected: float) -> None:
    assert gate["pii"]["min_recall"][entity] == expected


def test_gate_global_thresholds_match_adr(gate: dict) -> None:
    assert gate["pii"]["split"] == "test"
    assert gate["pii"]["min_precision_global"] == 0.95
    assert gate["pii"]["min_f1_global"] == 0.93
    assert gate["pii"]["max_false_positives_hard_negatives"] == 0


def test_gate_support_minimums_match_adr(gate: dict) -> None:
    support = gate["pii"]["min_support_test"]
    assert {e: support[e] for e in ("ES_DNI", "ES_NIE", "ES_IBAN")} == dict.fromkeys(
        ("ES_DNI", "ES_NIE", "ES_IBAN"), 20
    )
    assert {e: support[e] for e in ("ES_CIF", "ES_PHONE", "EMAIL_ADDRESS")} == dict.fromkeys(
        ("ES_CIF", "ES_PHONE", "EMAIL_ADDRESS"), 10
    )


def test_canary_caps_match_user_decision(gate: dict) -> None:
    assert gate["canary"]["max_cases_total"] == 12
    assert gate["canary"]["max_cost_usd_per_run"] == 0.10
    assert gate["canary"]["sequential"] is True
    assert gate["full_eval"]["max_cost_usd_per_run"] == 0.50


def test_exit_codes_are_distinct_and_pass_is_zero(gate: dict) -> None:
    codes = gate["exit_codes"]
    assert codes == {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}


def test_phone_excluded_prefixes_match_the_validator(pii: dict) -> None:
    """Contrato política ↔ código: el validador aplica exactamente los prefijos de la política."""
    from llmgate.pii.validators import PHONE_CORPORATE_PREFIXES

    assert tuple(pii["phone"]["excluded_prefixes"]) == PHONE_CORPORATE_PREFIXES


def test_declarative_policy_fields_match_runtime_behaviour(pii: dict) -> None:
    """Fase 2, T0: `default_action` y `unsupported_call_type` no los lee el código, pero declaran
    lo que el guardrail ya hace (enmascarar por defecto; rechazar lo no soportado). Se mantienen
    como declaración pre-registrada y este candado impide que diverjan en silencio."""
    assert pii["default_action"] == "mask"
    assert pii["unsupported_call_type"] == "block"
    assert {e["action"] for e in pii["entities"].values()} == {"mask"}
