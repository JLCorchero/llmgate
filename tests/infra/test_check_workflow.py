"""Tests de validación estática del workflow `check.yml` (T0b, paso rojo).

Cada regla del contrato es una función `validate_*` que recibe el dict del workflow y lanza
AssertionError si la regla se incumple. Los positivos ejecutan cada regla contra el fichero real;
los negativos parten de `VALID_WORKFLOW`, rompen una sola cosa y exigen un mensaje concreto.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CHECK_PATH = ROOT / ".github" / "workflows" / "check.yml"
GATE_PATH = ROOT / ".github" / "workflows" / "eval-gate.yml"

PINNED_USES_RE = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
FORBIDDEN_TOKENS = ("eval_gate", "eval-gate", "docker", "make smoke")
EXPECTED_RUNS = ["uv sync --frozen", "npm ci --prefix web --ignore-scripts", "make check"]
_SHA = "0123456789abcdef0123456789abcdef01234567"

# Workflow válido de referencia: todas las reglas pasan sobre esta copia.
VALID_WORKFLOW: dict[str, Any] = {
    "name": "check",
    "on": {
        "pull_request": {"branches": ["main"]},
        "push": {"branches": ["main"]},
    },
    "permissions": {"contents": "read"},
    "jobs": {
        "check": {
            "runs-on": "ubuntu-latest",
            "timeout-minutes": 15,
            "steps": [
                {
                    "uses": f"actions/checkout@{_SHA}",
                    "with": {"persist-credentials": False},
                },
                {"uses": f"astral-sh/setup-uv@{_SHA}"},
                {"name": "Dependencias", "run": "uv sync --frozen"},
                {"name": "Dependencias web", "run": "npm ci --prefix web --ignore-scripts"},
                {"name": "Make check", "run": "make check"},
            ],
        }
    },
}

_MISSING = object()


# --- Utilidades ------------------------------------------------------------------------------


def _load_check_workflow() -> dict[str, Any]:
    assert CHECK_PATH.is_file(), f"Falta {CHECK_PATH}"
    data = yaml.safe_load(CHECK_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "check.yml debe ser un mapa YAML"
    return data


def _on_section(wf: dict[str, Any]) -> dict[str, Any]:
    # PyYAML interpreta la clave sin comillas `on:` como booleano True.
    on_sec = wf.get(True) if True in wf else wf.get("on")
    assert isinstance(on_sec, dict), "on debe ser un mapa de eventos"
    return on_sec


def _jobs(wf: dict[str, Any]) -> dict[str, Any]:
    jobs = wf.get("jobs")
    assert isinstance(jobs, dict), "Falta la sección jobs"
    return jobs


def _check_job(wf: dict[str, Any]) -> dict[str, Any]:
    jobs = _jobs(wf)
    assert "check" in jobs, "Falta el job 'check'"
    job = jobs["check"]
    assert isinstance(job, dict), "El job 'check' debe ser un mapa"
    return job


def _steps(wf: dict[str, Any]) -> list[dict[str, Any]]:
    steps = _check_job(wf).get("steps")
    assert isinstance(steps, list) and steps, "El job check debe tener pasos"
    return steps


def _put(wf: dict[str, Any], path: str, value: Any) -> None:
    """Asigna `value` en `path` (claves separadas por punto; índices numéricos para listas).

    Si `value` es un callable se aplica sobre el valor actual. Si `value` es `_MISSING` se borra.
    """
    parts = path.split(".")
    node: Any = wf
    for part in parts[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    last = parts[-1]
    key: Any = int(last) if isinstance(node, list) else last
    if value is _MISSING:
        del node[key]
        return
    if callable(value):
        value = value(node[key])
    node[key] = value


def _mutated(path: str, value: Any) -> dict[str, Any]:
    wf = copy.deepcopy(VALID_WORKFLOW)
    _put(wf, path, value)
    return wf


# --- Reglas ----------------------------------------------------------------------------------


def validate_identity_and_triggers(wf: dict[str, Any]) -> None:
    assert wf.get("name") == "check", f"name debe ser 'check': {wf.get('name')!r}"
    on_sec = _on_section(wf)
    assert "pull_request_target" not in on_sec, "Prohibido pull_request_target"
    assert set(on_sec) == {"pull_request", "push"}, (
        "Los eventos deben ser exactamente pull_request y push"
    )
    for event in ("pull_request", "push"):
        cfg = on_sec[event]
        assert isinstance(cfg, dict), f"Falta configuración de {event}"
        assert cfg.get("branches") == ["main"], f"{event} debe apuntar solo a la rama main"
        assert "paths" not in cfg, f"{event} no debe tener filtro paths"
        assert "paths-ignore" not in cfg, f"{event} no debe tener filtro paths-ignore"


def validate_permissions(wf: dict[str, Any]) -> None:
    perms = wf.get("permissions")
    assert perms == {"contents": "read"}, "permissions global debe ser exactamente {contents: read}"
    for job_name, job in _jobs(wf).items():
        job_perms = job.get("permissions") if isinstance(job, dict) else None
        if job_perms is None:
            continue
        assert isinstance(job_perms, dict), f"permissions del job {job_name} debe ser un mapa"
        for scope, level in job_perms.items():
            assert scope in perms and level == "read", (
                f"El job {job_name} amplía permisos: {scope}: {level}"
            )


def validate_no_secrets(wf: dict[str, Any]) -> None:
    _steps(wf)
    dump = yaml.safe_dump(wf)
    # La palabra completa cubre `secrets.X`, `secrets['X']`, `toJSON(secrets)` y `secrets: inherit`.
    assert not re.search(r"\bsecrets\b", dump, re.IGNORECASE), "Prohibida la referencia a secrets"
    assert not re.search(r"\bgithub\s*(\.|\[\W*)\s*token\b", dump, re.IGNORECASE), (
        "Prohibido github.token"
    )
    assert "openrouter" not in dump.lower(), "Prohibido OPENROUTER en check.yml"


def validate_pinned_actions(wf: dict[str, Any]) -> None:
    usages = [str(s["uses"]) for s in _steps(wf) if "uses" in s]
    assert usages, "El job check debe usar al menos una action"
    for uses in usages:
        assert PINNED_USES_RE.match(uses), f"Action sin SHA de 40 hex: {uses}"


def validate_job_shape(wf: dict[str, Any]) -> None:
    jobs = _jobs(wf)
    assert list(jobs) == ["check"], f"Debe haber un único job 'check': {list(jobs)}"
    job = _check_job(wf)
    assert job.get("runs-on") == "ubuntu-latest", "runs-on debe ser ubuntu-latest"
    timeout = job.get("timeout-minutes")
    assert isinstance(timeout, int) and not isinstance(timeout, bool) and 1 <= timeout <= 15, (
        f"timeout-minutes debe ser entero entre 1 y 15: {timeout!r}"
    )


def validate_no_continue_or_if(wf: dict[str, Any]) -> None:
    steps = _steps(wf)
    job = _check_job(wf)
    assert "continue-on-error" not in job, "continue-on-error prohibido en el job"
    assert "if" not in job, "if prohibido en el job"
    for step in steps:
        assert "continue-on-error" not in step, "continue-on-error prohibido en un paso"
        assert "if" not in step, "if prohibido en un paso"


def validate_checkout_persist(wf: dict[str, Any]) -> None:
    checkouts = [s for s in _steps(wf) if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkouts) == 1, "Falta actions/checkout en el job check"
    with_block = checkouts[0].get("with")
    assert isinstance(with_block, dict) and with_block.get("persist-credentials") is False, (
        "actions/checkout debe usar persist-credentials: false"
    )


def validate_run_commands(wf: dict[str, Any]) -> None:
    runs = [str(s["run"]) for s in _steps(wf) if "run" in s]
    assert runs == EXPECTED_RUNS, f"Comandos run distintos de los esperados: {runs}"


def validate_independence(wf: dict[str, Any], gate_text: str | None = None) -> None:
    _steps(wf)
    dump = yaml.safe_dump(wf).lower()
    for token in FORBIDDEN_TOKENS:
        assert token not in dump, f"Prohibida la mención de '{token}' en check.yml"
    if gate_text is None:
        gate_text = GATE_PATH.read_text(encoding="utf-8")
    assert ".github/workflows/check.yml" not in gate_text, (
        "check.yml no debe aparecer en GATE_TRIGGERS ni en on.push.paths de eval-gate.yml"
    )


ALL_RULES: list[Callable[[dict[str, Any]], None]] = [
    validate_identity_and_triggers,
    validate_permissions,
    validate_no_secrets,
    validate_pinned_actions,
    validate_job_shape,
    validate_no_continue_or_if,
    validate_checkout_persist,
    validate_run_commands,
    validate_independence,
]


def validate_all(wf: dict[str, Any]) -> None:
    for rule in ALL_RULES:
        rule(wf)


# --- Tests positivos sobre el fichero real ---------------------------------------------------


def test_check_identity_and_triggers() -> None:
    validate_identity_and_triggers(_load_check_workflow())


def test_check_permissions_read_only() -> None:
    validate_permissions(_load_check_workflow())


def test_check_no_secret_references() -> None:
    validate_no_secrets(_load_check_workflow())


def test_check_actions_pinned_to_sha() -> None:
    validate_pinned_actions(_load_check_workflow())


def test_check_single_job_runner_and_timeout() -> None:
    validate_job_shape(_load_check_workflow())


def test_check_no_continue_on_error_or_if() -> None:
    validate_no_continue_or_if(_load_check_workflow())


def test_check_checkout_without_persisted_credentials() -> None:
    validate_checkout_persist(_load_check_workflow())


def test_check_run_commands_exact() -> None:
    validate_run_commands(_load_check_workflow())


def test_check_independent_from_gate() -> None:
    validate_independence(_load_check_workflow())


# --- Caso válido de referencia ---------------------------------------------------------------


def test_valid_workflow_passes_all_rules() -> None:
    validate_all(copy.deepcopy(VALID_WORKFLOW))


def test_valid_workflow_job_level_read_permissions_pass() -> None:
    wf = _mutated("jobs.check.permissions", {"contents": "read"})
    validate_permissions(wf)


# --- Negativos: identidad y disparadores -----------------------------------------------------

TRIGGER_CASES = [
    pytest.param(
        "on.pull_request_target",
        {"branches": ["main"]},
        "Prohibido pull_request_target",
        id="pull-request-target",
    ),
    pytest.param(
        "on.pull_request.paths",
        ["prompts/**"],
        "pull_request no debe tener filtro paths",
        id="pr-paths",
    ),
    pytest.param(
        "on.pull_request.paths-ignore",
        ["docs/**"],
        "pull_request no debe tener filtro paths-ignore",
        id="pr-paths-ignore",
    ),
    pytest.param(
        "on.push.paths",
        ["prompts/**"],
        "push no debe tener filtro paths",
        id="push-paths",
    ),
    pytest.param(
        "on.push.paths-ignore",
        ["docs/**"],
        "push no debe tener filtro paths-ignore",
        id="push-paths-ignore",
    ),
    pytest.param(
        "on.pull_request.branches",
        ["develop"],
        "pull_request debe apuntar solo a la rama main",
        id="pr-branch",
    ),
    pytest.param(
        "on.push.branches",
        ["main", "dev"],
        "push debe apuntar solo a la rama main",
        id="push-branch",
    ),
    pytest.param(
        "on.push",
        _MISSING,
        "Los eventos deben ser exactamente pull_request y push",
        id="push-missing",
    ),
    pytest.param(
        "on.schedule",
        [{"cron": "0 3 * * *"}],
        "Los eventos deben ser exactamente pull_request y push",
        id="extra-schedule",
    ),
    pytest.param("name", "ci", "name debe ser 'check'", id="name"),
]


@pytest.mark.parametrize(("path", "value", "message"), TRIGGER_CASES)
def test_negative_identity_and_triggers(path: str, value: Any, message: str) -> None:
    bad = _mutated(path, value)
    with pytest.raises(AssertionError, match=re.escape(message)):
        validate_identity_and_triggers(bad)


# --- Negativos: permisos ---------------------------------------------------------------------

PERMISSION_CASES = [
    pytest.param(
        "permissions.contents", "write", "permissions global debe ser exactamente", id="top-write"
    ),
    pytest.param(
        "permissions.pull-requests",
        "read",
        "permissions global debe ser exactamente",
        id="top-extra-scope",
    ),
    pytest.param(
        "permissions", "read-all", "permissions global debe ser exactamente", id="top-string"
    ),
    pytest.param(
        "jobs.check.permissions",
        {"contents": "write"},
        "El job check amplía permisos: contents: write",
        id="job-write",
    ),
    pytest.param(
        "jobs.check.permissions",
        {"contents": "read", "pull-requests": "read"},
        "El job check amplía permisos: pull-requests: read",
        id="job-extra-scope",
    ),
    pytest.param(
        "jobs.check.permissions",
        "write-all",
        "permissions del job check debe ser un mapa",
        id="job-string",
    ),
]


@pytest.mark.parametrize(("path", "value", "message"), PERMISSION_CASES)
def test_negative_permissions(path: str, value: Any, message: str) -> None:
    bad = _mutated(path, value)
    with pytest.raises(AssertionError, match=re.escape(message)):
        validate_permissions(bad)


# --- Negativos: secretos ---------------------------------------------------------------------

SECRET_CASES = [
    pytest.param(
        "jobs.check.steps.2.env",
        {"TOKEN": "${{ secrets.TOKEN }}"},
        "Prohibida la referencia a secrets",
        id="secret-in-env",
    ),
    pytest.param(
        "jobs.check.steps.0.with",
        {"token": "${{ secrets.GH_PAT }}", "persist-credentials": False},
        "Prohibida la referencia a secrets",
        id="secret-in-with",
    ),
    pytest.param(
        "jobs.check.steps.3.run",
        "echo ${{ secrets.TOKEN }} && make check",
        "Prohibida la referencia a secrets",
        id="secret-in-run",
    ),
    pytest.param(
        "jobs.check.steps.3.run",
        "echo ${{ secrets['TOKEN'] }} && make check",
        "Prohibida la referencia a secrets",
        id="secret-bracket-in-run",
    ),
    pytest.param(
        "jobs.check.steps.0.with",
        {"token": "${{ github.token }}", "persist-credentials": False},
        "Prohibido github.token",
        id="github-token",
    ),
    pytest.param(
        "jobs.check.steps.3.run",
        "echo ${{ github['token'] }} && make check",
        "Prohibido github.token",
        id="github-token-bracket",
    ),
    pytest.param(
        "jobs.check.steps.3.run",
        "echo ${{ toJSON(secrets) }} && make check",
        "Prohibida la referencia a secrets",
        id="secrets-tojson",
    ),
    pytest.param(
        "jobs.check.secrets",
        "inherit",
        "Prohibida la referencia a secrets",
        id="secrets-inherit",
    ),
    pytest.param(
        "jobs.check.steps.2.env",
        {"OPENROUTER_BASE_URL": "https://example.invalid"},
        "Prohibido OPENROUTER",
        id="openrouter-name",
    ),
]


@pytest.mark.parametrize(("path", "value", "message"), SECRET_CASES)
def test_negative_no_secret_references(path: str, value: Any, message: str) -> None:
    bad = _mutated(path, value)
    with pytest.raises(AssertionError, match=re.escape(message)):
        validate_no_secrets(bad)


# --- Negativos: actions fijadas por SHA -----------------------------------------------------


@pytest.mark.parametrize(
    "uses",
    [
        pytest.param("actions/checkout@v4", id="tag-v4"),
        pytest.param("actions/checkout@" + "0" * 39, id="sha-39"),
        pytest.param("actions/checkout@" + "0" * 41, id="sha-41"),
    ],
)
def test_negative_pinned_actions_rejects_non_sha(uses: str) -> None:
    bad = _mutated("jobs.check.steps.0.uses", uses)
    with pytest.raises(AssertionError, match="Action sin SHA de 40 hex"):
        validate_pinned_actions(bad)


# --- Bordes: runner y timeout ----------------------------------------------------------------


@pytest.mark.parametrize("timeout", [1, 15])
def test_timeout_valid_borders_pass(timeout: int) -> None:
    validate_job_shape(_mutated("jobs.check.timeout-minutes", timeout))


@pytest.mark.parametrize(
    "timeout",
    [
        pytest.param(0, id="zero"),
        pytest.param(16, id="sixteen"),
        pytest.param(_MISSING, id="absent"),
        pytest.param(True, id="bool"),
    ],
)
def test_timeout_invalid_borders_fail(timeout: Any) -> None:
    bad = _mutated("jobs.check.timeout-minutes", timeout)
    with pytest.raises(AssertionError, match="timeout-minutes debe ser entero entre 1 y 15"):
        validate_job_shape(bad)


JOB_SHAPE_CASES = [
    pytest.param(
        "jobs.check.runs-on", "windows-latest", "runs-on debe ser ubuntu-latest", id="runner"
    ),
    pytest.param(
        "jobs.lint",
        {"runs-on": "ubuntu-latest", "timeout-minutes": 5, "steps": []},
        "Debe haber un único job 'check'",
        id="second-job",
    ),
]


@pytest.mark.parametrize(("path", "value", "message"), JOB_SHAPE_CASES)
def test_negative_job_shape(path: str, value: Any, message: str) -> None:
    bad = _mutated(path, value)
    with pytest.raises(AssertionError, match=re.escape(message)):
        validate_job_shape(bad)


# --- Negativos: continue-on-error e if -----------------------------------------------------

CONTINUE_IF_CASES = [
    pytest.param(
        "jobs.check.continue-on-error",
        True,
        "continue-on-error prohibido en el job",
        id="job-continue",
    ),
    pytest.param(
        "jobs.check.steps.3.continue-on-error",
        True,
        "continue-on-error prohibido en un paso",
        id="step-continue",
    ),
    pytest.param("jobs.check.if", "always()", "if prohibido en el job", id="job-if"),
    pytest.param("jobs.check.steps.3.if", "always()", "if prohibido en un paso", id="step-if"),
]


@pytest.mark.parametrize(("path", "value", "message"), CONTINUE_IF_CASES)
def test_negative_no_continue_on_error_or_if(path: str, value: Any, message: str) -> None:
    bad = _mutated(path, value)
    with pytest.raises(AssertionError, match=re.escape(message)):
        validate_no_continue_or_if(bad)


# --- Negativos: checkout sin credenciales persistidas ---------------------------------------


@pytest.mark.parametrize(
    ("path", "value"),
    [
        pytest.param("jobs.check.steps.0.with", _MISSING, id="no-with"),
        pytest.param("jobs.check.steps.0.with.persist-credentials", True, id="persist-true"),
        pytest.param("jobs.check.steps.0.with.persist-credentials", "false", id="persist-string"),
    ],
)
def test_negative_checkout_persist_credentials(path: str, value: Any) -> None:
    bad = _mutated(path, value)
    with pytest.raises(AssertionError, match="persist-credentials: false"):
        validate_checkout_persist(bad)


# --- Negativos: comandos run ----------------------------------------------------------------

RUN_CASES = [
    pytest.param("jobs.check.steps.3.run", "make check || true", id="or-true"),
    pytest.param("jobs.check.steps.3.run", "make check\nmake smoke", id="extra-line"),
    pytest.param(
        "jobs.check.steps",
        lambda steps: [*steps, {"name": "Smoke", "run": "make smoke"}],
        id="extra-smoke-step",
    ),
    pytest.param("jobs.check.steps", lambda steps: list(reversed(steps)), id="reversed-order"),
    pytest.param(
        "jobs.check.steps",
        lambda steps: [s for s in steps if s.get("run") != "uv sync --frozen"],
        id="missing-uv-sync",
    ),
]


@pytest.mark.parametrize(("path", "value"), RUN_CASES)
def test_negative_run_commands_exact(path: str, value: Any) -> None:
    bad = _mutated(path, value)
    with pytest.raises(AssertionError, match="Comandos run distintos de los esperados"):
        validate_run_commands(bad)


# --- Negativos: independencia del gate ------------------------------------------------------

INDEPENDENCE_CASES = [
    pytest.param("make smoke", id="make-smoke"),
    pytest.param("docker compose up -d", id="docker"),
    pytest.param("python scripts/eval_gate.py", id="eval-gate"),
]


@pytest.mark.parametrize("run", INDEPENDENCE_CASES)
def test_negative_independence_rejects_gate_tokens(run: str) -> None:
    bad = _mutated(
        "jobs.check.steps",
        lambda steps: [*steps, {"name": "Extra", "run": run}],
    )
    with pytest.raises(AssertionError, match="Prohibida la mención de"):
        validate_independence(bad, gate_text="")


def test_negative_independence_rejects_check_in_gate_triggers() -> None:
    gate_text = "on:\n  push:\n    paths:\n      - .github/workflows/check.yml\n"
    with pytest.raises(AssertionError, match=re.escape("check.yml no debe aparecer")):
        validate_independence(copy.deepcopy(VALID_WORKFLOW), gate_text=gate_text)
