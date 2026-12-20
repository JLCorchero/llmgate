"""Tests de configuración de infraestructura (ADR-001, ADR-002, CA6.1).

Fase 1 · T6 · ETAPA 1 · ROJO: fallan por aserción mientras no existan los ficheros.
"""

import os
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
SECRET_KEY_TOKENS = ("KEY", "PASSWORD", "SALT")
LOCAL_MAIN_API_BASE = "http://mock-llm:8080/v1"
LOCAL_PRIMARY_API_BASE = "http://mock-llm:8081/v1"


def _assert_local_model_api_base(model_name: str, api_base: object) -> None:
    """Exige igualdad exacta: `mock-primary` en 8081 y el resto de modelos en 8080."""
    expected = LOCAL_PRIMARY_API_BASE if model_name == "mock-primary" else LOCAL_MAIN_API_BASE
    assert api_base == expected, (
        f"{model_name} debe usar api_base={expected!r}, recibido {api_base!r}"
    )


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
        _assert_local_model_api_base(model["model_name"], model_params.get("api_base"))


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


def _load_gate_model_pricing() -> dict[str, dict[str, float]]:
    gate = yaml.safe_load((ROOT / "policies" / "gate.yaml").read_text(encoding="utf-8"))
    return dict(gate["canary"]["model_pricing"])


def _assert_litellm_config_invariants(
    config: dict,
    *,
    is_ci: bool,
    gate_pricing: dict[str, dict[str, float]],
) -> None:
    guardrails = config.get("guardrails", [])
    pii_entries = [g for g in guardrails if g.get("guardrail_name") == "llmgate-pii"]
    assert len(pii_entries) == 1, "Debe existir exactamente un guardrail llmgate-pii"
    params = pii_entries[0]["litellm_params"]
    assert params["default_on"] is True
    assert params["mode"] == "pre_call"

    litellm_settings = config["litellm_settings"]
    assert litellm_settings["turn_off_message_logging"] is True
    assert litellm_settings["num_retries"] == 0
    assert config["router_settings"]["num_retries"] == 0

    general = config["general_settings"]
    assert general.get("fail_closed_budget_enforcement") is True
    assert str(general["master_key"]).startswith("os.environ/")
    assert str(general["database_url"]).startswith("os.environ/")

    models = config["model_list"]
    assert models, "model_list no puede estar vacío"
    by_name = {m["model_name"]: m for m in models}
    assert "canary-chat" in by_name, "Falta el modelo lógico canary-chat"

    for model in models:
        m_params = model["litellm_params"]
        api_key = str(m_params.get("api_key", ""))
        info = model.get("model_info")
        assert isinstance(info, dict), f"Falta model_info en {model['model_name']}"
        for cost_field in ("input_cost_per_token", "output_cost_per_token"):
            val = info.get(cost_field)
            assert isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0, (
                f"{model['model_name']} requiere {cost_field} > 0"
            )

        if is_ci:
            assert "api_base" not in m_params, (
                f"config.ci.yaml no debe definir api_base en {model['model_name']}"
            )
            assert api_key.startswith("os.environ/"), "En CI toda api_key debe ser os.environ/..."
        else:
            assert not str(m_params.get("model", "")).startswith("openrouter/"), (
                "La config local no debe apuntar a openrouter/"
            )
            _assert_local_model_api_base(model["model_name"], m_params.get("api_base"))
            assert api_key == "mock-not-a-secret" or api_key.startswith("os.environ/")

    if is_ci:
        assert len(models) == 1, "config.ci.yaml solo debe definir canary-chat"
        assert (
            by_name["canary-chat"]["litellm_params"]["model"]
            == "openrouter/mistralai/ministral-14b-2512"
        )

    canary_info = by_name["canary-chat"]["model_info"]
    expected = gate_pricing["canary-chat"]
    assert canary_info["input_cost_per_token"] == expected["input_usd_per_token"]
    assert canary_info["output_cost_per_token"] == expected["output_usd_per_token"]


def test_local_litellm_config_budget_and_canary_chat() -> None:
    config = yaml.safe_load((ROOT / "litellm" / "config.yaml").read_text(encoding="utf-8"))
    _assert_litellm_config_invariants(
        config,
        is_ci=False,
        gate_pricing=_load_gate_model_pricing(),
    )


def test_ci_litellm_config_exists_and_meets_invariants() -> None:
    ci_path = ROOT / "litellm" / "config.ci.yaml"
    assert ci_path.is_file(), f"Falta {ci_path}"
    config = yaml.safe_load(ci_path.read_text(encoding="utf-8"))
    _assert_litellm_config_invariants(
        config,
        is_ci=True,
        gate_pricing=_load_gate_model_pricing(),
    )


def test_litellm_config_negative_cases_fail_invariants() -> None:
    import copy

    import pytest

    gate_pricing = _load_gate_model_pricing()
    base_ci = {
        "model_list": [
            {
                "model_name": "canary-chat",
                "litellm_params": {
                    "model": "openrouter/mistralai/ministral-14b-2512",
                    "api_key": "os.environ/OPENROUTER_API_KEY",
                },
                "model_info": {
                    "input_cost_per_token": gate_pricing["canary-chat"]["input_usd_per_token"],
                    "output_cost_per_token": gate_pricing["canary-chat"]["output_usd_per_token"],
                },
            }
        ],
        "litellm_settings": {"num_retries": 0, "turn_off_message_logging": True},
        "router_settings": {"num_retries": 0},
        "general_settings": {
            "master_key": "os.environ/LITELLM_MASTER_KEY",
            "database_url": "os.environ/LITELLM_DATABASE_URL",
            "fail_closed_budget_enforcement": True,
        },
        "guardrails": [
            {
                "guardrail_name": "llmgate-pii",
                "litellm_params": {
                    "guardrail": "llmgate.pii.guardrail.LLMGatePiiGuardrail",
                    "mode": "pre_call",
                    "default_on": True,
                },
            }
        ],
    }

    # 1. Sin fail_closed_budget_enforcement
    bad = copy.deepcopy(base_ci)
    bad["general_settings"]["fail_closed_budget_enforcement"] = False
    with pytest.raises(AssertionError):
        _assert_litellm_config_invariants(bad, is_ci=True, gate_pricing=gate_pricing)

    # 2. Sin model_info o precio <= 0
    bad = copy.deepcopy(base_ci)
    bad["model_list"][0]["model_info"]["input_cost_per_token"] = 0
    with pytest.raises(AssertionError):
        _assert_litellm_config_invariants(bad, is_ci=True, gate_pricing=gate_pricing)

    # 3. Precio de canary-chat distinto a policies/gate.yaml
    bad = copy.deepcopy(base_ci)
    bad["model_list"][0]["model_info"]["output_cost_per_token"] = 9.9e-7
    with pytest.raises(AssertionError):
        _assert_litellm_config_invariants(bad, is_ci=True, gate_pricing=gate_pricing)

    # 4. api_base en CI
    bad = copy.deepcopy(base_ci)
    bad["model_list"][0]["litellm_params"]["api_base"] = "http://mock-llm:8080/v1"
    with pytest.raises(AssertionError):
        _assert_litellm_config_invariants(bad, is_ci=True, gate_pricing=gate_pricing)

    # 5. api_key literal en CI
    bad = copy.deepcopy(base_ci)
    bad["model_list"][0]["litellm_params"]["api_key"] = "sk-or-secret"
    with pytest.raises(AssertionError):
        _assert_litellm_config_invariants(bad, is_ci=True, gate_pricing=gate_pricing)

    # 6. openrouter/ en config local
    bad_local = copy.deepcopy(base_ci)
    bad_local["model_list"][0]["litellm_params"]["api_base"] = "http://mock-llm:8080/v1"
    with pytest.raises(AssertionError):
        _assert_litellm_config_invariants(bad_local, is_ci=False, gate_pricing=gate_pricing)

    # 7. default_on desactivado
    bad = copy.deepcopy(base_ci)
    bad["guardrails"][0]["litellm_params"]["default_on"] = False
    with pytest.raises(AssertionError):
        _assert_litellm_config_invariants(bad, is_ci=True, gate_pricing=gate_pricing)


# --- Fallback mínimo (Fase 3 · T0-CA5) ---


def _assert_local_fallback(config: dict) -> None:
    """Un único fallback, con la pausa explícita y todo en `router_settings`."""
    router = config["router_settings"]
    assert router.get("fallbacks") == [{"mock-primary": ["mock-secondary"]}], "fallback único"
    assert router.get("allowed_fails") == 2, "allowed_fails explícito"
    assert router.get("cooldown_time") == 5, "cooldown_time explícito"

    other_settings = {**config["litellm_settings"], **config["general_settings"]}
    repeated = [
        key
        for key in other_settings
        if "fallback" in key or key in ("allowed_fails", "cooldown_time")
    ]
    assert not repeated, f"fallback fuera de router_settings: {repeated}"

    names = [model["model_name"] for model in config["model_list"]]
    for name in ("mock-primary", "mock-secondary"):
        assert names.count(name) == 1, f"{name} debe tener un solo despliegue"


def _load_local_config() -> dict:
    return yaml.safe_load((ROOT / "litellm" / "config.yaml").read_text(encoding="utf-8"))


def test_local_config_declares_single_fallback() -> None:
    _assert_local_fallback(_load_local_config())


@pytest.mark.parametrize(
    ("model_name", "api_base"),
    [
        ("mock-secondary", "http://mock-llm:8081/v1"),
        ("mock-chat", "http://mock-llm:8081/v1"),
        ("mock-primary", "http://mock-llm:8080/v1"),
        ("mock-primary", "http://example.com:8081/v1"),
        ("mock-chat", "https://api.openai.com/v1"),
    ],
    ids=[
        "secondary_en_8081",
        "chat_en_8081",
        "primary_en_8080",
        "primary_host_externo",
        "chat_host_externo",
    ],
)
def test_local_model_api_base_rejects_wrong_port_or_host(model_name: str, api_base: str) -> None:
    with pytest.raises(AssertionError, match="api_base="):
        _assert_local_model_api_base(model_name, api_base)


def test_local_fallback_negative_cases_fail() -> None:
    import copy

    import pytest

    base = _load_local_config()
    _assert_local_fallback(base)

    def mutated(section: str, key: str, value: object) -> dict:
        bad = copy.deepcopy(base)
        bad[section][key] = value
        return bad

    second = [{"mock-primary": ["mock-secondary"]}, {"canary-chat": ["mock-secondary"]}]
    duplicated = copy.deepcopy(base)
    duplicated["model_list"].append(
        next(m for m in base["model_list"] if m["model_name"] == "mock-primary")
    )
    cases = [
        (mutated("router_settings", "fallbacks", second), "fallback único"),
        (mutated("router_settings", "allowed_fails", None), "allowed_fails explícito"),
        (mutated("router_settings", "cooldown_time", None), "cooldown_time explícito"),
        (mutated("litellm_settings", "default_fallbacks", ["x"]), "fuera de router_settings"),
        (duplicated, "un solo despliegue"),
    ]
    for bad, reason in cases:
        with pytest.raises(AssertionError, match=reason):
            _assert_local_fallback(bad)


def test_ci_config_has_no_fallback() -> None:
    """El canary mide un modelo concreto: un fallback cambiaría el modelo sin avisar."""
    config = yaml.safe_load((ROOT / "litellm" / "config.ci.yaml").read_text(encoding="utf-8"))
    for section in ("litellm_settings", "router_settings", "general_settings"):
        assert not [key for key in config[section] if "fallback" in key]


# --- Precios obligatorios en ambas configuraciones (Fase 3 · T4-CA4) ---


@pytest.mark.parametrize(
    ("config_name", "is_ci"),
    [("config.yaml", False), ("config.ci.yaml", True)],
    ids=["local", "ci"],
)
@pytest.mark.parametrize(
    "mutation",
    [
        "no_model_info",
        "missing_input",
        "missing_output",
        "zero_input",
        "zero_output",
        "negative_input",
        "negative_output",
        "string_input",
        "string_output",
        "bool_input",
        "bool_output",
    ],
)
def test_litellm_pricing_invariants_reject_invalid_model_prices(
    config_name: str,
    is_ci: bool,
    mutation: str,
) -> None:
    import copy

    base = yaml.safe_load((ROOT / "litellm" / config_name).read_text(encoding="utf-8"))
    gate_pricing = _load_gate_model_pricing()
    # La configuración base válida debe pasar antes de mutar.
    _assert_litellm_config_invariants(base, is_ci=is_ci, gate_pricing=gate_pricing)

    bad = copy.deepcopy(base)
    model = bad["model_list"][0]
    if mutation == "no_model_info":
        model.pop("model_info", None)
    elif mutation == "missing_input":
        model["model_info"].pop("input_cost_per_token", None)
    elif mutation == "missing_output":
        model["model_info"].pop("output_cost_per_token", None)
    elif mutation == "zero_input":
        model["model_info"]["input_cost_per_token"] = 0
    elif mutation == "zero_output":
        model["model_info"]["output_cost_per_token"] = 0.0
    elif mutation == "negative_input":
        model["model_info"]["input_cost_per_token"] = -1e-6
    elif mutation == "negative_output":
        model["model_info"]["output_cost_per_token"] = -1e-6
    elif mutation == "string_input":
        model["model_info"]["input_cost_per_token"] = "0.000001"  # noqa: S105
    elif mutation == "string_output":
        model["model_info"]["output_cost_per_token"] = "0.000002"  # noqa: S105
    elif mutation == "bool_input":
        model["model_info"]["input_cost_per_token"] = True
    elif mutation == "bool_output":
        model["model_info"]["output_cost_per_token"] = True

    with pytest.raises(AssertionError):
        _assert_litellm_config_invariants(bad, is_ci=is_ci, gate_pricing=gate_pricing)
