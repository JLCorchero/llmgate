"""Tests de aislamiento del servicio `mcp` en `docker-compose.yml` (Fase 4 · T3)."""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_PATH = ROOT / "docker-compose.yml"
SMOKE_SH_PATH = ROOT / "scripts/smoke.sh"

_MODULE_CMD_RE = re.compile(r"python3?\s+-m\s+llmgate\.mcp\b")


def _load_compose() -> dict[str, Any]:
    return yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))


def _get_mcp_service(compose: dict[str, Any]) -> dict[str, Any]:
    services = compose.get("services")
    assert isinstance(services, dict), "Falta la sección `services` en docker-compose.yml"
    assert "mcp" in services, "Falta el servicio `mcp` en docker-compose.yml"
    mcp = services["mcp"]
    assert isinstance(mcp, dict), "El servicio `mcp` debe ser un mapeo YAML"
    return mcp


def _check_profile(mcp: dict[str, Any]) -> None:
    assert mcp.get("profiles") == ["mcp"], "El servicio `mcp` debe tener `profiles: ['mcp']`"


def _check_build_matches_api(compose: dict[str, Any], mcp: dict[str, Any]) -> None:
    api = compose["services"]["api"]
    assert mcp.get("build") == api.get("build"), "El servicio `mcp` debe usar el build de `api`"
    build = mcp.get("build")
    assert isinstance(build, dict) and build.get("dockerfile") == "docker/litellm.Dockerfile", (
        "El servicio `mcp` debe construir desde docker/litellm.Dockerfile"
    )


def _check_command(mcp: dict[str, Any]) -> None:
    parts: list[str] = []
    for key in ("entrypoint", "command"):
        value = mcp.get(key)
        if isinstance(value, list):
            parts.extend(str(item) for item in value)
        elif isinstance(value, str):
            parts.append(value)
    joined = " ".join(parts)
    assert _MODULE_CMD_RE.search(joined), (
        "El entrypoint/command de `mcp` debe ejecutar `python3 -m llmgate.mcp`"
    )


def _check_no_network_or_deps(mcp: dict[str, Any]) -> None:
    for field in ("ports", "expose", "depends_on"):
        assert not mcp.get(field), f"El servicio `mcp` no debe declarar `{field}`"


def _check_environment(mcp: dict[str, Any]) -> None:
    assert "env_file" not in mcp, "El servicio `mcp` no debe usar `env_file`"
    env = mcp.get("environment") or {}
    assert isinstance(env, dict), "`environment` de `mcp` debe ser un diccionario"
    assert set(env) == {"LLMGATE_READER_PASSWORD"}, (
        "El servicio `mcp` solo debe recibir `LLMGATE_READER_PASSWORD`"
    )


def _check_volumes(mcp: dict[str, Any]) -> None:
    volumes = mcp.get("volumes") or []
    assert isinstance(volumes, list), "`volumes` de `mcp` debe ser una lista"
    for volume in volumes:
        if isinstance(volume, str):
            assert volume.endswith(":ro"), f"Montaje sin :ro en `mcp`: {volume}"
        elif isinstance(volume, dict):
            assert volume.get("read_only") is True, f"Montaje sin read_only en `mcp`: {volume}"
        else:
            raise AssertionError(f"Formato de volumen inesperado en `mcp`: {volume!r}")


def _check_no_tty_or_stdin_open(mcp: dict[str, Any]) -> None:
    assert mcp.get("stdin_open") is not True, "`mcp` no debe forzar `stdin_open: true`"
    assert mcp.get("tty") is not True, "`mcp` no debe forzar `tty: true`"


def _check_not_root(mcp: dict[str, Any]) -> None:
    user = str(mcp.get("user", "")).split(":")[0].strip().lower()
    assert user not in {"0", "root"}, "`mcp` no debe ejecutarse como root"


DOCKERFILE_PATH = ROOT / "docker/litellm.Dockerfile"


def _final_user(dockerfile: str) -> str | None:
    users = re.findall(r"^\s*USER\s+(\S+)", dockerfile, flags=re.MULTILINE | re.IGNORECASE)
    return users[-1].split(":")[0].lower() if users else None


def _check_image_not_root(dockerfile: str) -> None:
    user = _final_user(dockerfile)
    assert user is not None, "La imagen de `mcp` debe declarar un `USER` final"
    assert user not in {"0", "root"}, "La imagen de `mcp` no debe terminar como root"


def _validate_mcp_compose(compose: dict[str, Any]) -> None:
    mcp = _get_mcp_service(compose)
    _check_profile(mcp)
    _check_build_matches_api(compose, mcp)
    _check_command(mcp)
    _check_no_network_or_deps(mcp)
    _check_environment(mcp)
    _check_volumes(mcp)
    _check_no_tty_or_stdin_open(mcp)
    _check_not_root(mcp)


def _extract_cleanup_body(script_text: str) -> str:
    match = re.search(r"cleanup\(\)\s*\{(?P<body>.*?)\n\}", script_text, flags=re.DOTALL)
    assert match, "No se encontró la función `cleanup()` en scripts/smoke.sh"
    return match.group("body")


def _check_cleanup_has_mcp_profile(script_text: str) -> None:
    body = _extract_cleanup_body(script_text)
    assert "--profile mcp" in body, "`cleanup()` en scripts/smoke.sh debe incluir `--profile mcp`"


def _valid_compose_fixture() -> dict[str, Any]:
    compose = _load_compose()
    compose["services"]["mcp"] = {
        "profiles": ["mcp"],
        "build": copy.deepcopy(compose["services"]["api"]["build"]),
        "entrypoint": ["/app/.venv/bin/python3", "-m", "llmgate.mcp"],
        "environment": {"LLMGATE_READER_PASSWORD": "${LLMGATE_READER_PASSWORD:-}"},
    }
    return compose


def test_mcp_service_exists_with_profile_mcp() -> None:
    _check_profile(_get_mcp_service(_load_compose()))


def test_mcp_service_matches_api_build() -> None:
    compose = _load_compose()
    _check_build_matches_api(compose, _get_mcp_service(compose))


def test_mcp_service_runs_python_module_llmgate_mcp() -> None:
    _check_command(_get_mcp_service(_load_compose()))


def test_mcp_service_has_no_ports_expose_or_depends_on() -> None:
    _check_no_network_or_deps(_get_mcp_service(_load_compose()))


def test_mcp_service_env_only_reader_password() -> None:
    _check_environment(_get_mcp_service(_load_compose()))


def test_mcp_service_has_no_writable_volumes() -> None:
    _check_volumes(_get_mcp_service(_load_compose()))


def test_mcp_service_does_not_force_stdin_open_or_tty() -> None:
    _check_no_tty_or_stdin_open(_get_mcp_service(_load_compose()))


def test_mcp_service_does_not_override_user_to_root() -> None:
    _check_not_root(_get_mcp_service(_load_compose()))


def test_mcp_image_ends_as_non_root_user() -> None:
    _check_image_not_root(DOCKERFILE_PATH.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "dockerfile",
    ["FROM x\nUSER nonroot\nUSER root\n", "FROM x\n", "FROM x\nUSER 0:0\n"],
)
def test_image_user_rule_rejects_root_or_missing(dockerfile: str) -> None:
    with pytest.raises(AssertionError):
        _check_image_not_root(dockerfile)


def test_mcp_compose_valid_fixture_passes() -> None:
    _validate_mcp_compose(_valid_compose_fixture())


def test_smoke_cleanup_includes_mcp_profile() -> None:
    _check_cleanup_has_mcp_profile(SMOKE_SH_PATH.read_text(encoding="utf-8"))


def _drop_key(key: str) -> Callable[[dict[str, Any]], None]:
    return lambda c: c["services"]["mcp"].pop(key, None)


def _set_key(key: str, value: Any) -> Callable[[dict[str, Any]], None]:
    return lambda c: c["services"]["mcp"].__setitem__(key, value)


def _add_env(key: str, value: str) -> Callable[[dict[str, Any]], None]:
    return lambda c: c["services"]["mcp"]["environment"].__setitem__(key, value)


@pytest.mark.parametrize(
    ("name", "mutate"),
    [
        ("missing_service", lambda c: c["services"].pop("mcp")),
        ("missing_profile", _drop_key("profiles")),
        ("wrong_profile", _set_key("profiles", ["tools"])),
        ("different_build", _set_key("build", {"context": ".", "dockerfile": "other.Dockerfile"})),
        ("wrong_entrypoint", _set_key("entrypoint", ["/app/.venv/bin/python3", "-m", "other"])),
        ("adds_ports", _set_key("ports", ["127.0.0.1:8001:8001"])),
        ("adds_expose", _set_key("expose", ["8001"])),
        ("adds_depends_on", _set_key("depends_on", ["postgres"])),
        ("adds_env_file", _set_key("env_file", [".env"])),
        ("adds_writer_password", _add_env("LLMGATE_WRITER_PASSWORD", "secret")),
        ("adds_master_key", _add_env("LITELLM_MASTER_KEY", "sk-secret")),
        ("adds_pii_salt", _add_env("PII_HASH_SALT", "salt")),
        ("adds_writable_volume", _set_key("volumes", ["./data:/app/data"])),
        (
            "adds_rw_dict_volume",
            _set_key("volumes", [{"type": "bind", "source": "./a", "target": "/a"}]),
        ),
        ("forces_stdin_open", _set_key("stdin_open", True)),
        ("forces_tty", _set_key("tty", True)),
        ("runs_as_root", _set_key("user", "0:0")),
        ("runs_as_root_name", _set_key("user", "root")),
        ("runs_as_root_upper", _set_key("user", " ROOT ")),
        ("runs_as_root_padded", _set_key("user", " 0 ")),
    ],
)
def test_mcp_compose_rejects_invalid_mutation(
    name: str, mutate: Callable[[dict[str, Any]], None]
) -> None:
    compose = _valid_compose_fixture()
    mutate(compose)
    with pytest.raises(AssertionError):
        _validate_mcp_compose(compose)


def test_smoke_cleanup_rejects_missing_mcp_profile() -> None:
    script = """
cleanup() {
  docker compose -p "$PROJECT" --profile smoke --profile migrate down -v
}
"""
    with pytest.raises(AssertionError):
        _check_cleanup_has_mcp_profile(script)
