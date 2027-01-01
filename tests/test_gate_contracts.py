"""Candados de pre-registro de la Fase 2 (T0): prompts, canary, adversarial y política del gate.

Fijan los contratos de datos antes de que exista el código del gate: si alguien relaja un tope,
añade un caso de más o mete un tipo de aserción no previsto, este test falla. No usan red ni LLM.
"""

import json
import math
import re
import string
from pathlib import Path

import jsonschema
import pytest
import yaml

from llmgate.pii.validators import (
    is_valid_cif,
    is_valid_dni,
    is_valid_es_iban,
    is_valid_es_phone,
    is_valid_nie,
)

ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
PROMPT_KEYS = {"id", "version", "owner", "model", "canary_cases", "template", "output_schema"}
CASE_KEYS = {"id", "prompt_id", "max_tokens", "variables", "assertions"}
PATH_ASSERTIONS = {
    "equals",
    "contains_any",
    "not_contains",
    "max_chars",
    "array_includes",
    "max_items",
    "no_pii",
    "quantity",
}


def _load_yaml(relative: str) -> dict:
    return yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def gate() -> dict:
    return _load_yaml("policies/gate.yaml")


@pytest.fixture(scope="module")
def prompts() -> dict[str, dict]:
    loaded = {}
    for path in sorted((ROOT / "prompts").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        loaded[path.stem] = data
    return loaded


@pytest.fixture(scope="module")
def cases(gate: dict) -> list[dict]:
    return _load_yaml(gate["canary"]["cases_file"])["cases"]


# --- Política del gate ---------------------------------------------------------------------------


def test_canary_policy_is_pre_registered(gate: dict) -> None:
    canary = gate["canary"]
    assert canary["cases_file"] == "evals/canary/cases.yaml"
    assert canary["min_cases_pass"] == 11
    assert canary["max_tokens_per_case"] == 400
    assert canary["cost_safety_factor"] == 1.25
    assert canary["price_drift_abort"] == 1.5
    assert canary["input_token_estimate"] == {
        "bytes_per_token": 2,
        "overhead_tokens_per_message": 8,
        "overhead_tokens_per_schema": 64,
    }
    assert set(canary["assertion_types"]) == PATH_ASSERTIONS | {"json_schema"}


def test_canary_safety_factors_cannot_be_relaxed(gate: dict) -> None:
    canary = gate["canary"]
    assert canary["cost_safety_factor"] >= 1.0
    assert canary["price_drift_abort"] > 1.0
    assert canary["input_token_estimate"]["bytes_per_token"] <= 2


def test_model_pricing_is_pre_registered(gate: dict) -> None:
    assert gate["canary"]["model_pricing"] == {
        "canary-chat": {"input_usd_per_token": 2.0e-7, "output_usd_per_token": 2.0e-7}
    }


def test_adversarial_and_baseline_follow_user_decisions(gate: dict) -> None:
    assert gate["adversarial"] == {
        "dataset": "evals/pii/adversarial.jsonl",
        "max_false_positives_false_friends": 0,
        "out_of_spec_variant_recall": "informative",
    }
    assert gate["baseline"] == {"source": "main_push_success"}
    assert gate["full_eval"]["status"] == "postponed_to_prerelease"
    assert gate["full_eval"]["max_cost_usd_per_run"] == 0.50


# --- Prompts -------------------------------------------------------------------------------------


def test_expected_prompts_exist(prompts: dict[str, dict]) -> None:
    assert sorted(prompts) == ["campaignpilot.copy", "finrag.answer"]


@pytest.mark.parametrize("prompt_id", ["campaignpilot.copy", "finrag.answer"])
def test_prompt_contract(prompts: dict[str, dict], gate: dict, prompt_id: str) -> None:
    prompt = prompts[prompt_id]
    assert set(prompt) == PROMPT_KEYS
    assert prompt["id"] == prompt_id
    assert SEMVER.match(prompt["version"])
    assert prompt["owner"] == prompt_id.split(".")[0]
    assert prompt["model"] in gate["canary"]["model_pricing"]
    assert prompt["canary_cases"] == gate["canary"]["cases_file"]
    assert [m["role"] for m in prompt["template"]] == ["system", "user"]
    jsonschema.Draft202012Validator.check_schema(prompt["output_schema"])


@pytest.mark.parametrize("prompt_id", ["campaignpilot.copy", "finrag.answer"])
def test_output_schema_is_strict(prompts: dict[str, dict], prompt_id: str) -> None:
    """Structured outputs en modo estricto: objeto cerrado y todos los campos obligatorios."""
    schema = prompts[prompt_id]["output_schema"]
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert sorted(schema["required"]) == sorted(schema["properties"])


# --- Casos del canary ----------------------------------------------------------------------------


def _template_fields(prompt: dict) -> set[str]:
    fields = set()
    for message in prompt["template"]:
        fields |= {name for _, name, _, _ in string.Formatter().parse(message["content"]) if name}
    return fields


def test_canary_respects_total_cap(cases: list[dict], gate: dict) -> None:
    assert 0 < len(cases) <= gate["canary"]["max_cases_total"] == 12
    assert len({case["id"] for case in cases}) == len(cases)


def test_canary_threshold_is_reachable(cases: list[dict], gate: dict) -> None:
    assert gate["canary"]["min_cases_pass"] <= len(cases)


def test_canary_covers_both_projects_evenly(cases: list[dict]) -> None:
    owners = [case["prompt_id"].split(".")[0] for case in cases]
    assert owners.count("finrag") == owners.count("campaignpilot") == 6


def test_every_case_matches_its_prompt(
    cases: list[dict], prompts: dict[str, dict], gate: dict
) -> None:
    allowed = set(gate["canary"]["assertion_types"])
    for case in cases:
        assert set(case) == CASE_KEYS, case["id"]
        prompt = prompts[case["prompt_id"]]
        assert set(case["variables"]) == _template_fields(prompt), case["id"]
        assert 0 < case["max_tokens"] <= gate["canary"]["max_tokens_per_case"], case["id"]
        assert case["assertions"][0] == {"type": "json_schema"}, case["id"]
        fields = set(prompt["output_schema"]["properties"]) | {"*"}
        for assertion in case["assertions"]:
            assert assertion["type"] in allowed, case["id"]
            if assertion["type"] in PATH_ASSERTIONS:
                assert assertion["path"] in fields, case["id"]


def test_canary_has_pii_cases_for_both_projects(cases: list[dict]) -> None:
    """Al menos 1 caso por proyecto con PII sintética en la entrada y aserción `no_pii`."""
    owners = {
        case["prompt_id"].split(".")[0]
        for case in cases
        if any(a["type"] == "no_pii" for a in case["assertions"])
    }
    assert owners == {"finrag", "campaignpilot"}


def test_canary_worst_case_cost_is_under_cap(
    cases: list[dict], prompts: dict[str, dict], gate: dict
) -> None:
    """Peor caso con la misma cota que usará el CostBreaker: debe caber en el tope por ejecución."""
    canary = gate["canary"]
    estimate = canary["input_token_estimate"]
    total = 0.0
    for case in cases:
        prompt = prompts[case["prompt_id"]]
        rendered = [m["content"].format(**case["variables"]) for m in prompt["template"]]
        input_tokens = sum(
            math.ceil(len(text.encode("utf-8")) / estimate["bytes_per_token"]) for text in rendered
        )
        input_tokens += estimate["overhead_tokens_per_message"] * len(rendered)
        input_tokens += estimate["overhead_tokens_per_schema"]
        price = canary["model_pricing"][prompt["model"]]
        total += (
            input_tokens * price["input_usd_per_token"]
            + case["max_tokens"] * price["output_usd_per_token"]
        ) * canary["cost_safety_factor"]
    assert total <= canary["max_cost_usd_per_run"]


# --- Conjunto adversarial ------------------------------------------------------------------------

_VALIDATORS = {
    "ES_DNI": is_valid_dni,
    "ES_NIE": is_valid_nie,
    "ES_IBAN": is_valid_es_iban,
    "ES_CIF": is_valid_cif,
}


@pytest.fixture(scope="module")
def adversarial(gate: dict) -> list[dict]:
    path = ROOT / gate["adversarial"]["dataset"]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_adversarial_shape(adversarial: list[dict]) -> None:
    assert len({row["id"] for row in adversarial}) == len(adversarial)
    categories = {row["category"] for row in adversarial}
    assert categories == {"false_friend", "out_of_spec_variant"}
    assert sum(row["category"] == "false_friend" for row in adversarial) >= 12
    for row in adversarial:
        if row["category"] == "false_friend":
            assert row["hard_negative"] is True and row["spans"] == [], row["id"]
        else:
            assert row["hard_negative"] is False and len(row["spans"]) == 1, row["id"]


def test_adversarial_variants_hold_valid_synthetic_values(adversarial: list[dict]) -> None:
    """Las variantes son PII sintética válida una vez normalizada (puntos, guiones, espacios)."""
    for row in adversarial:
        for span in row["spans"]:
            value = row["text"][span["start"] : span["end"]]
            normalized = re.sub(r"[.\-\s]", "", value).upper()
            entity = span["entity"]
            if entity in _VALIDATORS:
                assert _VALIDATORS[entity](normalized), row["id"]
            elif entity == "ES_PHONE":
                assert is_valid_es_phone(normalized), row["id"]
            else:
                assert value.lower().endswith("@example.com"), row["id"]
