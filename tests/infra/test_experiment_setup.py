"""Preparación del experimento de ahorro: casos, criterios y configuración (Fase 3 · T8a)."""

import copy
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml

from llmgate.gate.adapters.pii_scanner import EnginePiiScanner
from llmgate.gate.adapters.prompt_files import FilePromptSource
from llmgate.gate.domain.canary import CanaryCase, CanarySuite
from llmgate.pii.engine import PiiEngine, load_policy
from tests.infra.test_finops_proxy_config import _validate_proxy_config

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "litellm" / "config.experiment.yaml"


def _yaml(path: str) -> dict[str, Any]:
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))


POLICY = _yaml("policies/experiment.yaml")
CASES = CanarySuite.model_validate(_yaml("evals/experiment/cases.yaml")).cases


def _assertions(case: CanaryCase, kind: str) -> list[Any]:
    return [assertion for assertion in case.assertions if assertion.type == kind]


# --- Casos ------------------------------------------------------------------------------------


def test_forty_cases_split_between_both_prompts() -> None:
    assert len(CASES) == POLICY["cases_total"] == 40
    assert Counter(case.prompt_id for case in CASES) == {
        "finrag.answer": 20,
        "campaignpilot.copy": 20,
    }
    assert {case.max_tokens for case in CASES} == {POLICY["max_tokens"]}


def test_cases_fill_their_prompt_exactly() -> None:
    prompts = FilePromptSource(ROOT).load_head()
    for case in CASES:
        text = "".join(message.content for message in prompts[case.prompt_id].template)
        assert all("{" + name + "}" in text for name in case.variables), case.id
        assert len(case.variables) == text.count("{"), case.id


def test_cases_are_new() -> None:
    canary = CanarySuite.model_validate(_yaml("evals/canary/cases.yaml")).cases
    seen = {value.strip() for case in canary for value in case.variables.values()}
    lines = (ROOT / "evals/pii/dataset.jsonl").read_text(encoding="utf-8").splitlines()
    seen |= {json.loads(line)["text"].strip() for line in lines if line}
    free_text = [case.variables.get("question") or case.variables["brief"] for case in CASES]
    assert len(set(free_text)) == 40
    assert not seen & set(free_text)
    assert not {case.id for case in canary} & {case.id for case in CASES}


def test_expected_answers_are_in_the_context() -> None:
    """Un caso cuya respuesta no está en los documentos no mediría nada."""
    for case in (case for case in CASES if case.prompt_id == "finrag.answer"):
        context = case.variables["context"]
        for cited in _assertions(case, "array_includes"):
            assert f"[{cited.value}]" in context, case.id
        answerable = any(a.value is False for a in _assertions(case, "equals"))
        assert answerable == bool(_assertions(case, "contains_any")), case.id
        if case.id != "exp-finrag-05-excepcion":  # su respuesta es «no se paga», con sinónimos
            for expected in _assertions(case, "contains_any"):
                assert any(value.lower() in context.lower() for value in expected.values), case.id


def test_campaign_cases_can_meet_their_own_limits() -> None:
    for case in (case for case in CASES if case.prompt_id == "campaignpilot.copy"):
        name = _assertions(case, "contains_any")[0].values[0]
        assert name in case.variables["product"], case.id
        limits = {a.path: a.value for a in _assertions(case, "max_chars")}
        body = 160 if case.variables["channel"] == "sms" else 280
        assert limits == {"headline": 60, "body": body, "cta": 25}, case.id
        for banned in _assertions(case, "not_contains"):
            assert all(value.lower() not in name.lower() for value in banned.values), case.id


def test_only_the_marked_cases_carry_personal_data() -> None:
    """El guardrail debe ver los datos sembrados y nada más: un falso positivo cambiaría el caso."""
    scanner = EnginePiiScanner(PiiEngine(load_policy(ROOT / "policies/pii.yaml")))
    found = {
        case.id: sorted(set(scanner.find_pii("\n".join(case.variables.values())))) for case in CASES
    }
    assert {case_id: kinds for case_id, kinds in found.items() if kinds} == {
        "exp-finrag-17-pii-dni": ["ES_DNI"],
        "exp-campaign-15-pii-email-telefono": ["EMAIL_ADDRESS", "ES_PHONE"],
        "exp-campaign-16-pii-dni": ["ES_DNI"],
    }


# --- Criterios --------------------------------------------------------------------------------


def test_registered_criteria_are_the_approved_ones() -> None:
    assert (POLICY["repetitions"], POLICY["min_correct_per_case"]) == (3, 2)
    assert POLICY["criteria"] == {
        "reference_min_cases": 36,
        "small_min_cases": 36,
        "small_max_case_gap": 2,
        "small_min_responses": 102,
        "min_savings_ratio": 0.50,
        "confidence_level": 0.95,
    }
    assert POLICY["relaunch"]["max_per_repetition"] == 2
    assert POLICY["budget"]["max_cost_usd"] == 1.80
    assert POLICY["timeouts_s"]["proxy"] < POLICY["timeouts_s"]["client"]


# --- Configuración ----------------------------------------------------------------------------


def _validate_experiment_config(config: dict[str, Any]) -> None:
    _validate_proxy_config(config)
    registered = {model["name"]: model for model in POLICY["models"].values()}
    entries = {entry["model_name"]: entry for entry in config["model_list"]}
    assert len(config["model_list"]) == len(entries) == 2
    assert set(entries) == set(registered)
    for name, entry in entries.items():
        params, info = entry["litellm_params"], entry["model_info"]
        assert params["model"] == registered[name]["provider_model"]
        assert params["api_key"] == "os.environ/OPENROUTER_API_KEY"
        assert params["timeout"] == POLICY["timeouts_s"]["proxy"]
        assert info["input_cost_per_token"] == registered[name]["input_usd_per_token"] > 0
        assert info["output_cost_per_token"] == registered[name]["output_usd_per_token"] > 0
    assert "fallbacks" not in config["router_settings"]
    assert "fallbacks" not in config["litellm_settings"]
    assert config["router_settings"]["disable_cooldowns"] is True


def test_experiment_config_is_valid() -> None:
    _validate_experiment_config(_yaml("litellm/config.experiment.yaml"))


def _set(*path: Any) -> Any:
    *keys, last, value = path

    def mutate(config: dict[str, Any]) -> None:
        node: Any = config
        for key in keys:
            node = node[key]
        node[last] = value

    return mutate


@pytest.mark.parametrize(
    "mutate",
    [
        _set("guardrails", 0, "litellm_params", "default_on", False),
        _set("litellm_settings", "turn_off_message_logging", False),
        _set("litellm_settings", "num_retries", 1),
        _set("router_settings", "num_retries", 1),
        _set("router_settings", "fallbacks", [{"claude-opus-4.6": ["ministral-14b-2512"]}]),
        _set("general_settings", "fail_closed_budget_enforcement", False),
        _set("model_list", 1, "model_info", "output_cost_per_token", 0),
        _set("model_list", 0, "litellm_params", "api_key", "clave-escrita"),
        _set("model_list", 0, "litellm_params", "timeout", 90),
    ],
)
def test_unsafe_experiment_config_is_rejected(mutate: Any) -> None:
    config = copy.deepcopy(_yaml("litellm/config.experiment.yaml"))
    mutate(config)
    with pytest.raises((AssertionError, KeyError)):
        _validate_experiment_config(config)


def test_real_models_stay_out_of_the_default_paths() -> None:
    """Ni el arranque local, ni el smoke ni CI pueden cargar la configuración de pago."""
    override = _yaml("docker-compose.experiment.yml")
    assert list(override["services"]) == ["litellm"]
    assert override["services"]["litellm"]["volumes"] == [
        "./litellm/config.experiment.yaml:/app/config.yaml:ro"
    ]
    others = [
        ROOT / "docker-compose.yml",
        ROOT / "docker-compose.ci.yml",
        ROOT / "Makefile",
        *(ROOT / ".github" / "workflows").glob("*.yml"),
        *(ROOT / "scripts").glob("*.sh"),
    ]
    assert len(others) > 5
    for path in others:
        assert "experiment.y" not in path.read_text(encoding="utf-8"), path.name
