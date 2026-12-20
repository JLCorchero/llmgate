"""Tests de configuración de fallback completo en LiteLLM (Fase 3 · T5 · Entrega 1 ROJO)."""

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "litellm" / "config.yaml"


def _load_local_config() -> dict[str, Any]:
    return dict(yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")))


def _assert_primary_fallback_settings(config: dict[str, Any]) -> None:
    """Comprueba `api_base`, `timeout` (0 < t <= 5) y el bloque único de fallback."""
    matches = [m for m in config["model_list"] if m.get("model_name") == "mock-primary"]
    assert len(matches) == 1, "mock-primary debe tener un solo despliegue"
    params = matches[0]["litellm_params"]
    assert params.get("api_base") == "http://mock-llm:8081/v1", (
        "mock-primary debe apuntar al puerto 8081"
    )
    timeout = params.get("timeout")
    assert isinstance(timeout, (int, float)) and not isinstance(timeout, bool), (
        "mock-primary requiere un timeout numérico"
    )
    assert 0 < timeout <= 5, f"timeout fuera de rango (0 < t <= 5): {timeout!r}"

    router = config["router_settings"]
    assert router.get("num_retries") == 0
    assert router.get("fallbacks") == [{"mock-primary": ["mock-secondary"]}]
    assert router.get("allowed_fails") == 2
    assert router.get("cooldown_time") == 5


def test_local_config_sets_mock_primary_port_8081_and_timeout_2() -> None:
    config = _load_local_config()
    _assert_primary_fallback_settings(config)

    primary = next(m for m in config["model_list"] if m["model_name"] == "mock-primary")
    assert primary["litellm_params"]["timeout"] == 2


@pytest.mark.parametrize(
    ("mutation", "expected_msg"),
    [
        ("missing_timeout", "timeout numérico"),
        ("zero_timeout", "fuera de rango"),
        ("negative_timeout", "fuera de rango"),
        ("above_limit_timeout", "fuera de rango"),
        ("large_timeout", "fuera de rango"),
        ("bool_timeout", "timeout numérico"),
        ("string_timeout", "timeout numérico"),
        ("wrong_port", "puerto 8081"),
    ],
)
def test_primary_fallback_settings_reject_invalid_values(
    mutation: str,
    expected_msg: str,
) -> None:
    base = _load_local_config()
    valid = copy.deepcopy(base)
    primary = next(m for m in valid["model_list"] if m["model_name"] == "mock-primary")
    primary["litellm_params"]["api_base"] = "http://mock-llm:8081/v1"
    primary["litellm_params"]["timeout"] = 2
    _assert_primary_fallback_settings(valid)

    bad = copy.deepcopy(valid)
    bad_params = next(m for m in bad["model_list"] if m["model_name"] == "mock-primary")[
        "litellm_params"
    ]
    if mutation == "missing_timeout":
        bad_params.pop("timeout", None)
    elif mutation == "zero_timeout":
        bad_params["timeout"] = 0
    elif mutation == "negative_timeout":
        bad_params["timeout"] = -1
    elif mutation == "above_limit_timeout":
        bad_params["timeout"] = 5.1
    elif mutation == "large_timeout":
        bad_params["timeout"] = 10
    elif mutation == "bool_timeout":
        bad_params["timeout"] = True
    elif mutation == "string_timeout":
        bad_params["timeout"] = "2"
    elif mutation == "wrong_port":
        bad_params["api_base"] = "http://mock-llm:8080/v1"

    with pytest.raises(AssertionError, match=expected_msg):
        _assert_primary_fallback_settings(bad)
