"""Tests de configuración del proxy y Compose para FinOps (Fase 3 · T3a.2 · Entrega 1 ROJO)."""

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_CALLBACK = "llmgate.finops.adapters.litellm_logger.instance"


def _validate_proxy_config(config: dict[str, Any]) -> None:
    litellm_settings = config["litellm_settings"]
    assert litellm_settings["turn_off_message_logging"] is True
    assert litellm_settings["num_retries"] == 0
    assert litellm_settings.get("disable_end_user_cost_tracking") is True
    callbacks = litellm_settings.get("callbacks")
    assert isinstance(callbacks, list) and EXPECTED_CALLBACK in callbacks

    assert config["router_settings"]["num_retries"] == 0

    general = config["general_settings"]
    assert general["fail_closed_budget_enforcement"] is True
    assert general.get("disable_spend_logs") is True

    guardrails = config.get("guardrails", [])
    pii_entries = [g for g in guardrails if g.get("guardrail_name") == "llmgate-pii"]
    assert len(pii_entries) == 1
    assert pii_entries[0]["litellm_params"]["default_on"] is True


def _extract_env_map(env_section: object) -> dict[str, str]:
    if isinstance(env_section, dict):
        return {str(k): "" if v is None else str(v) for k, v in env_section.items()}
    if isinstance(env_section, list):
        result: dict[str, str] = {}
        for item in env_section:
            text = str(item)
            if "=" in text:
                k, v = text.split("=", 1)
                result[k] = v
        return result
    return {}


@pytest.mark.parametrize("filename", ["config.yaml", "config.ci.yaml"])
def test_litellm_configs_register_finops_callback_and_disable_raw_logs(filename: str) -> None:
    config_path = ROOT / "litellm" / filename
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    _validate_proxy_config(config)


@pytest.mark.parametrize(
    ("section", "key", "bad_value"),
    [
        ("litellm_settings", "callbacks", []),
        ("litellm_settings", "disable_end_user_cost_tracking", False),
        ("litellm_settings", "turn_off_message_logging", False),
        ("litellm_settings", "num_retries", 1),
        ("router_settings", "num_retries", 1),
        ("general_settings", "disable_spend_logs", False),
        ("general_settings", "fail_closed_budget_enforcement", False),
    ],
)
def test_proxy_config_validator_rejects_missing_or_weakened_invariants(
    section: str, key: str, bad_value: Any
) -> None:
    base = {
        "litellm_settings": {
            "num_retries": 0,
            "turn_off_message_logging": True,
            "disable_end_user_cost_tracking": True,
            "callbacks": [EXPECTED_CALLBACK],
        },
        "router_settings": {"num_retries": 0},
        "general_settings": {
            "disable_spend_logs": True,
            "fail_closed_budget_enforcement": True,
        },
        "guardrails": [
            {
                "guardrail_name": "llmgate-pii",
                "litellm_params": {"default_on": True},
            }
        ],
    }
    broken = copy.deepcopy(base)
    broken[section][key] = bad_value
    with pytest.raises(AssertionError):
        _validate_proxy_config(broken)


def test_docker_compose_passes_writer_password_to_litellm_services() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    for name in ("litellm", "litellm-block"):
        env_map = _extract_env_map(services[name].get("environment"))
        assert env_map.get("LLMGATE_WRITER_PASSWORD") == "${LLMGATE_WRITER_PASSWORD:-}", (
            f"{name} debe recibir LLMGATE_WRITER_PASSWORD: ${{LLMGATE_WRITER_PASSWORD:-}}"
        )
