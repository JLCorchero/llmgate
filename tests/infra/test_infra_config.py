"""Tests de configuración de infraestructura (ADR-001, ADR-002, CA6.1).

Fase 1 · T6 · ETAPA 1 · ROJO: fallan por aserción mientras no existan los ficheros.
"""

import os
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
SECRET_KEY_TOKENS = ("KEY", "PASSWORD", "SALT")


def _extract_env_pairs(env_section: object) -> list[tuple[str, str]]:
    """Normaliza `environment` de compose (dict o lista `K=V`) a pares (clave, valor)."""
    if isinstance(env_section, dict):
        return [(str(k), "" if v is None else str(v)) for k, v in env_section.items()]
    if isinstance(env_section, list):
        pairs: list[tuple[str, str]] = []
        for item in env_section:
            text = str(item)
            if "=" in text:
                key, val = text.split("=", 1)
                pairs.append((key, val))
        return pairs
    return []


def test_litellm_config_enforces_guardrail_privacy_and_zero_retries() -> None:
    config_path = ROOT / "litellm" / "config.yaml"
    assert config_path.is_file(), f"Falta {config_path}"

    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    guardrails = config.get("guardrails", [])
    pii_entries = [g for g in guardrails if g.get("guardrail_name") == "llmgate-pii"]
    assert len(pii_entries) == 1
    params = pii_entries[0]["litellm_params"]
    assert params["default_on"] is True
    assert params["mode"] == "pre_call"

    litellm_settings = config["litellm_settings"]
    assert litellm_settings["turn_off_message_logging"] is True
    assert litellm_settings["num_retries"] == 0
    assert config["router_settings"]["num_retries"] == 0

    general = config["general_settings"]
    assert str(general["master_key"]).startswith("os.environ/")
    assert str(general["database_url"]).startswith("os.environ/")

    models = config["model_list"]
    assert len(models) >= 2
    for model in models:
        model_params = model["litellm_params"]
        api_key = str(model_params["api_key"])
        assert api_key == "mock-not-a-secret" or api_key.startswith("os.environ/")
        assert str(model_params["api_base"]).startswith("http://mock-llm:8080")


def test_litellm_dockerfile_pins_digest_and_policy_env() -> None:
    dockerfile_path = ROOT / "docker" / "litellm.Dockerfile"
    assert dockerfile_path.is_file(), f"Falta {dockerfile_path}"

    content = dockerfile_path.read_text(encoding="utf-8")
    first_instruction = next(
        line.strip()
        for line in content.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )
    assert re.match(
        r"^FROM\s+ghcr\.io/berriai/litellm:v1\.114\.0@sha256:[0-9a-f]{64}(\s|$)",
        first_instruction,
    )
    assert "LLMGATE_PII_POLICY" in content


def test_docker_compose_pins_digests_ports_healthchecks_and_no_secrets() -> None:
    compose_path = ROOT / "docker-compose.yml"
    assert compose_path.is_file(), f"Falta {compose_path}"

    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = compose["services"]
    for name in ("postgres", "mock-llm", "litellm"):
        assert name in services
        assert "healthcheck" in services[name]

    for name, service in services.items():
        if "image" in service:
            assert DIGEST_RE.search(str(service["image"])), f"{name} sin digest sha256"

    assert not services["postgres"].get("ports")

    litellm_ports = services["litellm"].get("ports", [])
    assert litellm_ports
    assert all(str(port).startswith("127.0.0.1:") for port in litellm_ports)

    for service in services.values():
        for key, value in _extract_env_pairs(service.get("environment")):
            if any(token in key.upper() for token in SECRET_KEY_TOKENS):
                assert re.fullmatch(r"\$\{[^}]+\}", value), f"Posible secreto literal en {key}"


def test_postgres_init_creates_litellm_and_llmgate_databases() -> None:
    sql_path = ROOT / "docker" / "postgres-init" / "01-dbs.sql"
    assert sql_path.is_file(), f"Falta {sql_path}"

    sql = sql_path.read_text(encoding="utf-8")
    assert re.search(r"CREATE\s+DATABASE\s+litellm\b", sql, re.IGNORECASE)
    assert re.search(r"CREATE\s+DATABASE\s+llmgate\b", sql, re.IGNORECASE)


def test_smoke_script_uses_ephemeral_env_file_and_cleans_up() -> None:
    smoke_path = ROOT / "scripts" / "smoke.sh"
    assert smoke_path.is_file(), f"Falta {smoke_path}"
    assert os.access(smoke_path, os.X_OK), "scripts/smoke.sh debe ser ejecutable"

    content = smoke_path.read_text(encoding="utf-8")
    assert "--env-file" in content
    assert "trap" in content
    assert "down -v" in content
    assert '.env"' not in content
    assert "source .env" not in content


def test_smoke_block_profile_and_policy_copy() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    block_service = compose["services"]["litellm-block"]
    assert "smoke" in block_service.get("profiles", [])
    ports = block_service.get("ports", [])
    assert ports
    assert all(str(port).startswith("127.0.0.1:") for port in ports)
    assert "healthcheck" in block_service
    env_keys = {key for key, _ in _extract_env_pairs(block_service.get("environment"))}
    assert "LLMGATE_PII_POLICY" in env_keys

    block_policy_path = ROOT / "docker" / "smoke" / "pii-block.yaml"
    assert block_policy_path.is_file(), f"Falta {block_policy_path}"
    base_policy = yaml.safe_load((ROOT / "policies" / "pii.yaml").read_text(encoding="utf-8"))
    block_policy = yaml.safe_load(block_policy_path.read_text(encoding="utf-8"))
    assert block_policy["entities"]["ES_IBAN"]["action"] == "block"
    block_policy["entities"]["ES_IBAN"]["action"] = base_policy["entities"]["ES_IBAN"]["action"]
    assert block_policy == base_policy


def test_dockerfile_uses_pinned_requirements_pii() -> None:
    dockerfile = (ROOT / "docker" / "litellm.Dockerfile").read_text(encoding="utf-8")
    assert "requirements-pii.txt" in dockerfile

    req_path = ROOT / "docker" / "requirements-pii.txt"
    assert req_path.is_file(), f"Falta {req_path}"
    lines = [
        line.strip()
        for line in req_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert lines, "docker/requirements-pii.txt no puede estar vacío"
    pinned_re = re.compile(r"^[A-Za-z0-9_.-]+==[A-Za-z0-9_.+-]+$")
    for line in lines:
        assert pinned_re.fullmatch(line), f"Dependencia sin fijar exactamente: {line}"
