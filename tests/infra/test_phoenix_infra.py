"""Tests de infraestructura de Phoenix y prohibición de callbacks nativos (Fase 3 · T6 · ROJO)."""

import copy
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_PHOENIX_IMAGE = (
    "arizephoenix/phoenix@sha256:1da28a01ffc354d504210ba015c8feed2830691ba3b7d7142c55fd803e13aa21"
)
CALLBACK_KEYS = ("callbacks", "success_callback", "failure_callback", "service_callback")
FORBIDDEN_INTEGRATIONS = ("arize_phoenix", "arize", "otel", "opentelemetry")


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


def _duration_seconds(raw: object) -> float:
    text = str(raw).strip()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|s|m)", text)
    assert match is not None, f"Duración no reconocida en start_period: {raw!r}"
    value = float(match.group(1))
    unit = match.group(2)
    if unit == "ms":
        return value / 1000.0
    if unit == "m":
        return value * 60.0
    return value


def _assert_no_forbidden_callbacks(node: Any, path: str = "root") -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            sub_path = f"{path}.{key}"
            if key in CALLBACK_KEYS:
                items = value if isinstance(value, list) else [value]
                for item in items:
                    if isinstance(item, str) and item.strip().lower() in FORBIDDEN_INTEGRATIONS:
                        raise AssertionError(
                            f"Integración prohibida {item!r} encontrada en {sub_path}"
                        )
            else:
                _assert_no_forbidden_callbacks(value, sub_path)
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            _assert_no_forbidden_callbacks(item, f"{path}[{idx}]")


def test_compose_defines_phoenix_service_isolated_and_hardened() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert "phoenix" in services, "Falta el servicio 'phoenix' en docker-compose.yml"

    phoenix = services["phoenix"]
    assert set(phoenix.get("profiles", [])) == {"phoenix", "smoke"}
    assert phoenix.get("image") == EXPECTED_PHOENIX_IMAGE

    ports = phoenix.get("ports", [])
    assert len(ports) == 1, "phoenix solo debe exponer un puerto"
    assert str(ports[0]) == "127.0.0.1:${PHOENIX_PORT:-6006}:6006"

    assert str(phoenix.get("mem_limit", "")).lower() == "768m"

    volumes = [str(v) for v in phoenix.get("volumes", [])]
    named_mounts = [v for v in volumes if not v.startswith((".", "/"))]
    assert named_mounts, "phoenix debe montar un volumen propio con nombre"
    vol_name, mount_target = named_mounts[0].split(":", 1)
    top_volumes = compose.get("volumes") or {}
    assert vol_name in top_volumes, f"Volumen '{vol_name}' no declarado en volumes:"
    if isinstance(top_volumes[vol_name], dict):
        assert "name" not in top_volumes[vol_name]

    env = _extract_env_map(phoenix.get("environment"))
    assert env.get("PHOENIX_ENABLE_AUTH") == "true"
    assert env.get("PHOENIX_ALLOW_EXTERNAL_RESOURCES") == "false"
    assert env.get("PHOENIX_TELEMETRY_ENABLED") == "false"
    assert env.get("PHOENIX_DISABLE_AGENT_ASSISTANT") == "true"
    assert env.get("PHOENIX_WORKING_DIR") == mount_target.split(":", 1)[0]

    for secret_var in ("PHOENIX_SECRET", "PHOENIX_ADMIN_SECRET"):
        raw = env.get(secret_var, "")
        assert re.fullmatch(rf"\$\{{{secret_var}(:-\s*|:\?[^}}]*)?\}}", raw), (
            f"{secret_var} debe venir del entorno sin valor por defecto útil, recibido: {raw!r}"
        )

    healthcheck = phoenix.get("healthcheck") or {}
    assert "test" in healthcheck
    assert _duration_seconds(healthcheck.get("start_period", "0s")) >= 37.0


def test_compose_litellm_services_receive_optional_phoenix_env_without_dependency() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    for name in ("litellm", "litellm-block"):
        service = services[name]
        env = _extract_env_map(service.get("environment"))
        assert env.get("PHOENIX_COLLECTOR_ENDPOINT") == "${PHOENIX_COLLECTOR_ENDPOINT:-}"
        assert env.get("PHOENIX_ADMIN_SECRET") == "${PHOENIX_ADMIN_SECRET:-}"
        deps = service.get("depends_on") or {}
        assert "phoenix" not in deps, f"{name} NO debe depender de phoenix"


def test_env_example_declares_phoenix_variables_empty() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for var in ("PHOENIX_COLLECTOR_ENDPOINT", "PHOENIX_ADMIN_SECRET", "PHOENIX_SECRET"):
        assert f"{var}=" in lines, f"Falta '{var}=' vacío en .env.example"


@pytest.mark.parametrize("filename", ["config.yaml", "config.ci.yaml"])
def test_litellm_configs_forbid_native_phoenix_and_otel_callbacks(filename: str) -> None:
    config = yaml.safe_load((ROOT / "litellm" / filename).read_text(encoding="utf-8"))
    _assert_no_forbidden_callbacks(config)


@pytest.mark.parametrize("callback_key", CALLBACK_KEYS)
@pytest.mark.parametrize("integration", FORBIDDEN_INTEGRATIONS)
def test_callback_validator_rejects_forbidden_integrations(
    callback_key: str,
    integration: str,
) -> None:
    cfg = {"litellm_settings": {callback_key: [integration]}}
    with pytest.raises(AssertionError, match="Integración prohibida"):
        _assert_no_forbidden_callbacks(cfg)


@pytest.mark.parametrize("callback_key", CALLBACK_KEYS)
@pytest.mark.parametrize("integration", FORBIDDEN_INTEGRATIONS)
def test_callback_validator_rejects_forbidden_integrations_in_litellm_params(
    callback_key: str,
    integration: str,
) -> None:
    base = {
        "model_list": [
            {
                "model_name": "mock-primary",
                "litellm_params": {"model": "openai/mock"},
            }
        ]
    }
    broken = copy.deepcopy(base)
    broken["model_list"][0]["litellm_params"][callback_key] = [integration]
    with pytest.raises(AssertionError, match="Integración prohibida"):
        _assert_no_forbidden_callbacks(broken)
