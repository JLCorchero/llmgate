"""Tests de aislamiento del servicio `tools` en `docker-compose.yml` (Fase 3 · T9 · ROJO)."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_PATH = ROOT / "docker-compose.yml"


def _load_compose() -> dict[str, object]:
    return yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))


def test_tools_service_exists_with_own_profile_and_no_ports() -> None:
    compose = _load_compose()
    services = compose["services"]
    assert isinstance(services, dict)
    assert "tools" in services, "Falta el servicio `tools` en docker-compose.yml"

    tools = services["tools"]
    profiles = tools.get("profiles") or []
    assert profiles, "El servicio `tools` debe tener perfil propio para no arrancar con `up`"
    assert not tools.get("ports"), "El servicio `tools` no debe publicar puertos"


def test_tools_service_receives_only_llmgate_db_passwords_and_ro_mounts() -> None:
    compose = _load_compose()
    tools = compose["services"]["tools"]
    env = tools.get("environment") or {}
    assert isinstance(env, dict)

    assert set(env) == {"LLMGATE_WRITER_PASSWORD", "LLMGATE_READER_PASSWORD"}
    assert "env_file" not in tools

    for volume in tools.get("volumes") or []:
        assert str(volume).endswith(":ro"), f"Montaje sin :ro en `tools`: {volume}"
