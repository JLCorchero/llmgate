"""Tests del servicio `api` en `docker-compose.yml` (Fase 3 · T10 · ROJO)."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_PATH = ROOT / "docker-compose.yml"


def _load_compose() -> dict[str, object]:
    return yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))


def test_api_service_exists_without_profile_or_volumes_and_matches_litellm_build() -> None:
    compose = _load_compose()
    services = compose["services"]
    assert isinstance(services, dict)
    assert "api" in services, "Falta el servicio `api` en docker-compose.yml"

    api = services["api"]
    litellm = services["litellm"]
    assert "profiles" not in api
    assert not api.get("volumes")
    assert "env_file" not in api
    assert api.get("build") == litellm.get("build")
    assert api.get("depends_on") == {"postgres": {"condition": "service_healthy"}}


def test_api_service_port_env_healthcheck_and_uvicorn_flags() -> None:
    compose = _load_compose()
    services = compose["services"]
    assert isinstance(services, dict)
    assert "api" in services, "Falta el servicio `api` en docker-compose.yml"
    api = services["api"]

    assert api.get("ports") == ["127.0.0.1:${API_PORT:-8000}:8000"]

    env = api.get("environment") or {}
    assert isinstance(env, dict)
    assert set(env) == {"LLMGATE_READER_PASSWORD"}

    healthcheck = api.get("healthcheck") or {}
    assert "/health" in str(healthcheck.get("test", ""))

    command_tokens = api.get("command") or []
    assert isinstance(command_tokens, list)
    for flag in ("--factory", "--no-access-log", "--no-server-header"):
        assert flag in command_tokens, f"Falta {flag} en command de `api`"
