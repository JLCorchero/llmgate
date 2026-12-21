"""Tests de validación estática del workflow `eval-gate.yml` y `docker-compose.ci.yml` (T7b)."""

from __future__ import annotations

import copy
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "eval-gate.yml"
COMPOSE_CI_PATH = ROOT / "docker-compose.ci.yml"

PINNED_USES_RE = re.compile(r"^[^@]+@[0-9a-f]{40}$")
SECRET_KEY_TOKENS = ("KEY", "PASSWORD", "SALT", "TOKEN", "SECRET")
FORBIDDEN_INTERPOLATIONS = (
    "${{ github.event.pull_request.title",
    "${{ github.event.pull_request.body",
    "head_ref",
    "github.head_ref",
)
EXPECTED_D3_PREFIXES = [
    "prompts/",
    "evals/",
    "policies/",
    "src/llmgate/gate/",
    "src/llmgate/pii/",
    "litellm/",
    "scripts/eval_gate.py",
    "scripts/canary_key.py",
    "docker/",
    "docker-compose.yml",
    "docker-compose.ci.yml",
    ".github/workflows/eval-gate.yml",
]


def _load_workflow() -> dict[str, Any]:
    assert WORKFLOW_PATH.is_file(), f"Falta {WORKFLOW_PATH}"
    data = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _load_compose_ci() -> dict[str, Any]:
    assert COMPOSE_CI_PATH.is_file(), f"Falta {COMPOSE_CI_PATH}"
    data = yaml.safe_load(COMPOSE_CI_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _get_on_section(wf: dict[str, Any]) -> dict[str, Any]:
    # PyYAML interpreta la clave sin comillas `on:` como booleano True.
    on_sec = wf.get(True) if True in wf else wf.get("on")
    assert isinstance(on_sec, dict), "Falta la sección 'on' en el workflow"
    return on_sec


def validate_triggers(wf: dict[str, Any]) -> None:
    on_sec = _get_on_section(wf)
    assert "pull_request_target" not in on_sec, "Prohibido pull_request_target"
    pr = on_sec.get("pull_request")
    assert isinstance(pr, dict), "Falta trigger pull_request"
    assert "paths" not in pr, "on.pull_request no debe tener paths"
    assert "paths-ignore" not in pr, "on.pull_request no debe tener paths-ignore"


def validate_push_paths(wf: dict[str, Any]) -> None:
    """En push, los mismos disparadores que D3: un push ajeno al gate no debe crear un run en
    verde sin artefacto `eval-baseline`, que ocultaría la línea base al siguiente PR."""
    push = _get_on_section(wf).get("push")
    assert isinstance(push, dict), "Falta trigger push"
    expected = [p + "**" if p.endswith("/") else p for p in EXPECTED_D3_PREFIXES]
    assert push.get("paths") == expected, f"paths de push distintos de D3: {push.get('paths')}"


def validate_permissions(wf: dict[str, Any]) -> None:
    assert wf.get("permissions") == {"contents": "read"}, (
        "permissions global debe ser exactamente {contents: read}"
    )
    jobs = wf.get("jobs", {})
    assert isinstance(jobs, dict)
    for job_name, job in jobs.items():
        perms = job.get("permissions")
        if perms is None:
            continue
        assert isinstance(perms, dict)
        for scope, level in perms.items():
            if level == "write":
                assert job_name == "gate" and scope == "pull-requests", (
                    f"Permiso write no permitido en {job_name}: {scope}"
                )


def validate_pinned_actions(wf: dict[str, Any]) -> None:
    jobs = wf.get("jobs", {})
    for job_name, job in jobs.items():
        for step in job.get("steps", []):
            uses = step.get("uses")
            if not uses or str(uses).startswith("./"):
                continue
            assert PINNED_USES_RE.match(str(uses)), (
                f"Action sin SHA de 40 hex en {job_name}: {uses}"
            )


def validate_openrouter_secret_scope(wf: dict[str, Any]) -> None:
    matches: list[tuple[str, str]] = []
    for job_name, job in wf.get("jobs", {}).items():
        for step in job.get("steps", []):
            serialized = yaml.safe_dump(step)
            if "secrets.OPENROUTER_API_KEY" in serialized:
                matches.append((job_name, str(step.get("name", ""))))
    assert len(matches) == 1, f"secrets.OPENROUTER_API_KEY debe aparecer en 1 paso: {matches}"
    job_name, _ = matches[0]
    assert job_name == "gate"
    # Verifica que está en el paso que levanta el proxy con docker compose up.
    gate_steps = wf["jobs"]["gate"]["steps"]
    proxy_steps = [
        s
        for s in gate_steps
        if "secrets.OPENROUTER_API_KEY" in yaml.safe_dump(s)
        and "docker compose" in str(s.get("run", ""))
        and "up" in str(s.get("run", ""))
    ]
    assert len(proxy_steps) == 1, "secrets.OPENROUTER_API_KEY debe estar solo en el paso del proxy"


def validate_no_script_injection(wf: dict[str, Any]) -> None:
    for job_name, job in wf.get("jobs", {}).items():
        for step in job.get("steps", []):
            run_script = str(step.get("run", ""))
            for forbidden in FORBIDDEN_INTERPOLATIONS:
                assert forbidden not in run_script, (
                    f"Interpolación peligrosa '{forbidden}' en {job_name}: {step.get('name')}"
                )


def validate_aggregator_job(wf: dict[str, Any]) -> None:
    jobs = wf.get("jobs", {})
    assert "eval-gate" in jobs, "Falta el job agregador eval-gate"
    agg = jobs["eval-gate"]
    assert agg.get("if") == "always()", "eval-gate debe tener if: always()"
    needs = agg.get("needs", [])
    if isinstance(needs, str):
        needs = [needs]
    assert set(needs) >= {"detect-changes", "gate"}, (
        f"eval-gate debe depender de detect-changes y gate: {needs}"
    )


def validate_cleanup_always(wf: dict[str, Any]) -> None:
    gate_steps = wf.get("jobs", {}).get("gate", {}).get("steps", [])
    delete_key_steps = [
        s
        for s in gate_steps
        if "canary_key.py" in str(s.get("run", "")) and "delete" in str(s.get("run", ""))
    ]
    down_steps = [
        s
        for s in gate_steps
        if "docker compose" in str(s.get("run", "")) and "down" in str(s.get("run", ""))
    ]
    assert delete_key_steps, "Falta paso de borrado de clave virtual"
    assert down_steps, "Falta paso de docker compose down"
    for step in delete_key_steps + down_steps:
        assert step.get("if") == "always()", f"Paso sin if: always(): {step.get('name')}"


def validate_mask_before_env_file(wf: dict[str, Any]) -> None:
    gate_steps = wf.get("jobs", {}).get("gate", {}).get("steps", [])
    secret_steps = [s for s in gate_steps if "::add-mask::" in str(s.get("run", ""))]
    assert secret_steps, "Falta paso con ::add-mask::"
    run_text = str(secret_steps[0].get("run", ""))
    mask_pos = run_text.find("::add-mask::")
    # Primera escritura al env file efímero (cat > ... o printf ... > ... o >> ...)
    write_match = re.search(r"(cat\s*>|>>?\s*\"?\$ENV_FILE|>>?\s*\"?\$RUNNER_TEMP)", run_text)
    assert write_match is not None, "No se encontró escritura al env file en el paso de secretos"
    assert mask_pos < write_match.start(), (
        "::add-mask:: debe ejecutarse antes de escribir el env file"
    )


def validate_d3_prefixes(wf: dict[str, Any]) -> None:
    detect_job = wf.get("jobs", {}).get("detect-changes", {})
    raw_prefixes: str | None = None
    if isinstance(detect_job.get("env"), dict) and "GATE_TRIGGERS" in detect_job["env"]:
        raw_prefixes = str(detect_job["env"]["GATE_TRIGGERS"])
    else:
        for step in detect_job.get("steps", []):
            env = step.get("env", {})
            if isinstance(env, dict) and "GATE_TRIGGERS" in env:
                raw_prefixes = str(env["GATE_TRIGGERS"])
                break
    assert raw_prefixes is not None, "Falta variable GATE_TRIGGERS en detect-changes"
    actual = [line.strip() for line in raw_prefixes.splitlines() if line.strip()]
    assert actual == EXPECTED_D3_PREFIXES, f"Prefijos D3 distintos: {actual}"


def validate_compose_ci(compose: dict[str, Any]) -> None:
    services = compose.get("services", {})
    assert "litellm" in services, "Falta servicio litellm en docker-compose.ci.yml"
    litellm = services["litellm"]
    volumes = [str(v) for v in litellm.get("volumes", [])]
    assert any("config.ci.yaml:/app/config.yaml" in v for v in volumes), (
        "litellm debe montar ./litellm/config.ci.yaml en /app/config.yaml"
    )
    env = litellm.get("environment", {})
    if isinstance(env, dict):
        pairs = [(str(k), "" if v is None else str(v)) for k, v in env.items()]
    else:
        pairs = []
        for item in env:
            if "=" in str(item):
                k, v = str(item).split("=", 1)
                pairs.append((k, v))
    for key, val in pairs:
        if any(tok in key.upper() for tok in SECRET_KEY_TOKENS):
            assert re.fullmatch(r"\$\{[^}]+\}", val), f"Posible secreto literal en {key}: {val}"


# --- Tests positivos sobre los ficheros reales ---


def test_workflow_triggers_no_pr_target_and_no_paths() -> None:
    validate_triggers(_load_workflow())


def test_workflow_permissions_minimal() -> None:
    validate_permissions(_load_workflow())


def test_workflow_actions_pinned_to_40_hex_sha() -> None:
    validate_pinned_actions(_load_workflow())


def test_workflow_openrouter_secret_only_in_proxy_step() -> None:
    validate_openrouter_secret_scope(_load_workflow())


def test_workflow_no_script_injection() -> None:
    validate_no_script_injection(_load_workflow())


def test_workflow_aggregator_job_eval_gate() -> None:
    validate_aggregator_job(_load_workflow())


def test_workflow_cleanup_steps_always() -> None:
    validate_cleanup_always(_load_workflow())


def test_workflow_add_mask_before_env_file_write() -> None:
    validate_mask_before_env_file(_load_workflow())


def test_workflow_detect_changes_matches_d3_prefixes() -> None:
    validate_d3_prefixes(_load_workflow())


def test_compose_ci_mounts_config_ci_and_no_literal_secrets() -> None:
    validate_compose_ci(_load_compose_ci())


# --- Tests negativos (un caso que rompe cada validador) ---


def test_negative_triggers_rejects_pull_request_target_and_paths() -> None:
    bad_target = {True: {"pull_request_target": {}, "pull_request": {"branches": ["main"]}}}
    with pytest.raises(AssertionError):
        validate_triggers(bad_target)

    bad_paths = {True: {"pull_request": {"branches": ["main"], "paths": ["prompts/**"]}}}
    with pytest.raises(AssertionError):
        validate_triggers(bad_paths)


def test_negative_permissions_rejects_excess_write() -> None:
    bad_global = {"permissions": {"contents": "write"}, "jobs": {}}
    with pytest.raises(AssertionError):
        validate_permissions(bad_global)

    bad_job = {
        "permissions": {"contents": "read"},
        "jobs": {"detect-changes": {"permissions": {"contents": "write"}}},
    }
    with pytest.raises(AssertionError):
        validate_permissions(bad_job)


def test_negative_pinned_actions_rejects_tag_ref() -> None:
    bad = {"jobs": {"gate": {"steps": [{"uses": "actions/checkout@v4"}]}}}
    with pytest.raises(AssertionError):
        validate_pinned_actions(bad)


def test_negative_openrouter_secret_rejects_duplicate_or_wrong_step() -> None:
    bad = {
        "jobs": {
            "gate": {
                "steps": [
                    {
                        "name": "p1",
                        "env": {"K": "${{ secrets.OPENROUTER_API_KEY }}"},
                        "run": "echo 1",
                    },
                    {
                        "name": "p2",
                        "env": {"K": "${{ secrets.OPENROUTER_API_KEY }}"},
                        "run": "echo 2",
                    },
                ]
            }
        }
    }
    with pytest.raises(AssertionError):
        validate_openrouter_secret_scope(bad)


def test_negative_script_injection_rejects_pr_title_and_head_ref() -> None:
    for expr in ("${{ github.event.pull_request.title }}", "${{ github.head_ref }}"):
        bad = {"jobs": {"gate": {"steps": [{"name": "x", "run": f"echo {expr}"}]}}}
        with pytest.raises(AssertionError):
            validate_no_script_injection(bad)


def test_negative_aggregator_rejects_missing_always() -> None:
    bad = {"jobs": {"eval-gate": {"needs": ["detect-changes", "gate"]}}}
    with pytest.raises(AssertionError):
        validate_aggregator_job(bad)


def test_negative_cleanup_rejects_missing_always() -> None:
    bad = {
        "jobs": {
            "gate": {
                "steps": [
                    {"name": "del", "run": "python scripts/canary_key.py delete"},
                    {"name": "down", "if": "always()", "run": "docker compose down -v"},
                ]
            }
        }
    }
    with pytest.raises(AssertionError):
        validate_cleanup_always(bad)


def test_negative_mask_rejects_write_before_mask() -> None:
    bad = {
        "jobs": {
            "gate": {
                "steps": [
                    {
                        "name": "sec",
                        "run": 'cat > "$ENV_FILE" <<EOF\nX=1\nEOF\necho "::add-mask::$X"',
                    }
                ]
            }
        }
    }
    with pytest.raises(AssertionError):
        validate_mask_before_env_file(bad)


def test_negative_d3_prefixes_rejects_missing_prefix() -> None:
    subset = copy.deepcopy(EXPECTED_D3_PREFIXES[:-1])
    bad = {"jobs": {"detect-changes": {"env": {"GATE_TRIGGERS": "\n".join(subset)}}}}
    with pytest.raises(AssertionError):
        validate_d3_prefixes(bad)


def test_negative_compose_ci_rejects_literal_secret() -> None:
    bad = {
        "services": {
            "litellm": {
                "volumes": ["./litellm/config.ci.yaml:/app/config.yaml:ro"],
                "environment": {"OPENROUTER_API_KEY": "sk-or-v1-literal"},
            }
        }
    }
    with pytest.raises(AssertionError):
        validate_compose_ci(bad)


# --- Añadidos en la revisión de los tests ----------------------------------------------------

_WF_PATH = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "eval-gate.yml"


def _aggregator_script() -> str:
    workflow = yaml.safe_load(_WF_PATH.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["eval-gate"]["steps"]
    scripts = [s["run"] for s in steps if "run" in s]
    assert len(scripts) == 1
    return scripts[0]


@pytest.mark.parametrize(
    ("detect_result", "detect_run", "gate_result", "expected_rc"),
    [
        ("success", "false", "skipped", 0),
        ("success", "true", "success", 0),
        ("success", "true", "failure", 1),
        ("success", "true", "cancelled", 1),
        ("success", "true", "skipped", 1),
        ("failure", "", "skipped", 1),
        ("cancelled", "", "skipped", 1),
        ("success", "false", "failure", 1),
    ],
)
def test_aggregator_script_behaviour(
    detect_result: str, detect_run: str, gate_result: str, expected_rc: int
) -> None:
    """El agregador es el único check obligatorio: solo pasa si el gate se omitió legítimamente o
    terminó en éxito (fail-closed en cualquier otro caso)."""
    env = {
        "PATH": "/usr/bin:/bin",
        "DETECT_RESULT": detect_result,
        "DETECT_RUN": detect_run,
        "GATE_RESULT": gate_result,
    }
    proc = subprocess.run(  # noqa: S603
        ["/bin/bash", "-c", _aggregator_script()],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == expected_rc


def test_every_generated_secret_is_masked_before_use() -> None:
    """Cada valor generado con `secrets.token_hex` lleva su `::add-mask::` antes de escribir el
    env file (la primera salida posible del valor)."""
    workflow = yaml.safe_load(_WF_PATH.read_text(encoding="utf-8"))
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            script = step.get("run", "")
            generated = re.findall(r"^\s*([A-Z_]+)=\"[^\"]*secrets\.token_hex", script, re.M)
            for var in generated:
                mask = f'echo "::add-mask::${var}"'
                assert mask in script, f"{var} sin ::add-mask::"
                first_write = script.find('cat > "$ENV_FILE"')
                assert first_write != -1
                assert script.index(mask) < first_write, f"{var} escrito antes de enmascararse"


def test_push_paths_match_d3_triggers() -> None:
    validate_push_paths(_load_workflow())


def test_negative_push_paths_rejects_missing_filter() -> None:
    bad = copy.deepcopy(_load_workflow())
    _get_on_section(bad)["push"].pop("paths", None)
    with pytest.raises(AssertionError, match="paths de push"):
        validate_push_paths(bad)


def _step_script(job: str, name: str) -> str:
    steps = _load_workflow()["jobs"][job]["steps"]
    return next(str(s["run"]) for s in steps if s.get("name") == name)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],  # noqa: S607
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _commit_file(repo: Path, rel: str) -> str:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{rel}\n" * 5, encoding="utf-8")  # contenido único: git no ve renombrados
    _git(repo, "add", rel)
    _git(repo, "commit", "-q", "--no-gpg-sign", "-m", rel)
    return _git(repo, "rev-parse", "HEAD")


def _detect_changes(repo: Path, base: str, head: str, output: Path) -> list[str]:
    subprocess.run(  # noqa: S603
        ["/bin/bash", "-c", _step_script("detect-changes", "Detect relevant changes")],
        cwd=repo,
        env={
            "PATH": os.environ["PATH"],
            "EVENT_NAME": "pull_request",
            "PR_BASE": base,
            "PR_HEAD": head,
            "GITHUB_OUTPUT": str(output),
            "GATE_TRIGGERS": "\n".join(EXPECTED_D3_PREFIXES),
        },
        check=True,
    )
    return output.read_text(encoding="utf-8").split()


def test_detect_changes_sees_gate_file_moved_away(tmp_path: Path) -> None:
    """Mover un fichero fuera de las rutas del gate también lo dispara (git lo ve como rename)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    base = _commit_file(repo, "policies/gate.yaml")
    (repo / "docs").mkdir()
    _git(repo, "mv", "policies/gate.yaml", "docs/gate.yaml")
    _git(repo, "commit", "-q", "--no-gpg-sign", "-m", "mover")
    head = _git(repo, "rev-parse", "HEAD")

    assert _detect_changes(repo, base, head, tmp_path / "output") == ["run=true"]


@pytest.mark.parametrize(
    ("pr_file", "expected"), [("docs/nota.md", "run=false"), ("prompts/a.yaml", "run=true")]
)
def test_detect_changes_ignores_gate_changes_made_on_main(
    tmp_path: Path, pr_file: str, expected: str
) -> None:
    """`main` avanza tocando el gate después de abrir la rama: solo cuentan los cambios del PR."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _commit_file(repo, "README.md")
    _git(repo, "checkout", "-q", "-b", "pr")
    head = _commit_file(repo, pr_file)
    _git(repo, "checkout", "-q", "main")
    base = _commit_file(repo, "policies/gate.yaml")
    assert _detect_changes(repo, base, head, tmp_path / "output") == [expected]


@pytest.mark.parametrize(
    ("key", "expected_output", "starts_docker"),
    [("", "has_key=false", False), ("clave-ficticia", "has_key=true", True)],
)
def test_proxy_only_starts_with_provider_key(
    tmp_path: Path, key: str, expected_output: str, starts_docker: bool
) -> None:
    """Sin clave (p. ej. en un fork) no se construye ni se levanta nada."""
    calls = tmp_path / "calls"
    fake_docker = tmp_path / "docker"
    fake_docker.write_text(f'#!/bin/bash\necho "$@" >> "{calls}"\n', encoding="utf-8")
    fake_docker.chmod(0o755)
    output = tmp_path / "output"

    subprocess.run(  # noqa: S603
        ["/bin/bash", "-c", _step_script("gate", "Start proxy stack")],
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "OPENROUTER_API_KEY": key,
            "GITHUB_OUTPUT": str(output),
            "RUNNER_TEMP": str(tmp_path),
        },
        check=True,
    )

    assert output.read_text(encoding="utf-8").split() == [expected_output]
    assert calls.exists() is starts_docker


# --- Cierre público (C1b): ningún checkout deja credenciales en el runner ---------------------


def _checkout_steps(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        step
        for job in workflow.get("jobs", {}).values()
        for step in job.get("steps", [])
        if str(step.get("uses", "")).startswith("actions/checkout@")
    ]


@pytest.mark.parametrize("name", ["check.yml", "eval-gate.yml"])
def test_every_checkout_disables_persisted_credentials(name: str) -> None:
    path = WORKFLOW_PATH.parent / name
    steps = _checkout_steps(yaml.safe_load(path.read_text(encoding="utf-8")))
    assert steps, f"{name} no tiene checkout"
    assert all((step.get("with") or {}).get("persist-credentials") is False for step in steps)


def test_checkout_rule_rejects_a_missing_setting() -> None:
    workflow = {"jobs": {"a": {"steps": [{"uses": "actions/checkout@abc", "with": {}}]}}}
    steps = _checkout_steps(workflow)
    assert not all((s.get("with") or {}).get("persist-credentials") is False for s in steps)


# --- Cierre público (auditoría de publicación, P2.3): check.yml con las mismas garantías ---------


def _load_check_workflow() -> dict[str, Any]:
    return yaml.safe_load((WORKFLOW_PATH.parent / "check.yml").read_text(encoding="utf-8"))


def test_check_workflow_triggers_permissions_and_pinning() -> None:
    wf = _load_check_workflow()
    validate_triggers(wf)
    validate_permissions(wf)
    validate_pinned_actions(wf)
    assert all("permissions" not in job for job in wf["jobs"].values())
