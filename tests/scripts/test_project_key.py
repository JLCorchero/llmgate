"""Tests de `scripts/project_key.py`, `make project-key` y `.gitignore` (Fase 3 · T4 · ROJO)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlparse

import pytest

from llmgate.finops.application.create_project_key import ProjectKeyError
from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.finops.ports import StoreUnavailable
from scripts import project_key

ROOT = Path(__file__).resolve().parents[2]
MASTER_KEY = "sk-master-cli-secret"
WRITER_PW = "pw-writer-cli-secret"
ISSUED_KEY = "sk-virt-cli-secret"
SEEDED_DNI = "12345678Z"


def _write_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "model_list:\n"
        "  - model_name: mock-primary\n"
        "    litellm_params:\n"
        "      model: openai/mock-primary\n"
        "      api_base: http://mock-llm:8080/v1\n"
        "      api_key: mock-not-a-secret\n"
        "    model_info:\n"
        "      input_cost_per_token: 0.000001\n"
        "      output_cost_per_token: 0.000002\n",
        encoding="utf-8",
    )
    return cfg


def _base_argv(config_path: Path, proxy_url: str, *, provenance: str | None = "smoke") -> list[str]:
    argv = [
        "--project",
        "finrag",
        "--max-budget",
        "0.50",
        "--period",
        "7d",
        "--models",
        "mock-primary",
        "--proxy-url",
        proxy_url,
        "--proxy-config",
        str(config_path),
        "--db-host",
        "127.0.0.1",
    ]
    if provenance is not None:
        argv.extend(["--provenance", provenance])
    return argv


def _start_proxy_server(
    *,
    existing_aliases: list[str] | None = None,
    generate_status: int = 200,
    delete_status: int = 200,
    paths: list[str] | None = None,
) -> tuple[ThreadingHTTPServer, str]:
    existing = set(existing_aliases or ())
    seen = paths if paths is not None else []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            _ = (format, args)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            seen.append(parsed.path)
            if parsed.path != "/key/list":
                self.send_response(404)
                self.end_headers()
                return
            alias = parse_qs(parsed.query).get("key_alias", [""])[0]
            items = [{"key_alias": alias}] if alias in existing else []
            data = json.dumps({"keys": items}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            seen.append(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length) if length > 0 else b""
            if self.path == "/key/generate":
                status = generate_status
                body = (
                    {"key": ISSUED_KEY}
                    if status == 200
                    else {"error": f"{SEEDED_DNI} {MASTER_KEY} {WRITER_PW}"}
                )
            elif self.path == "/key/delete":
                status = delete_status
                body = {"deleted_keys": []} if status == 200 else {"error": "delete failed"}
            else:
                self.send_response(404)
                self.end_headers()
                return
            data = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


class _Registry:
    """Sustituye a `PostgresBudgetRegistry`: `make check` no usa ninguna base."""

    error: Exception | None = None
    registered: ClassVar[list[str]] = []

    def __init__(self, engine: object) -> None:
        del engine

    def register(self, budget: ProjectBudget, created_at: datetime) -> None:
        assert created_at.tzinfo is not None
        if _Registry.error is not None:
            raise _Registry.error
        _Registry.registered.append(budget.key_alias)


@pytest.fixture(autouse=True)
def fake_registry(monkeypatch: pytest.MonkeyPatch) -> type[_Registry]:
    monkeypatch.setattr(_Registry, "error", None)
    monkeypatch.setattr(_Registry, "registered", [])
    monkeypatch.setattr(project_key, "PostgresBudgetRegistry", _Registry, raising=False)
    return _Registry


def test_cli_prints_only_created_key_to_stdout_and_exit_0(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("LITELLM_MASTER_KEY", MASTER_KEY)
    monkeypatch.setenv("LLMGATE_WRITER_PASSWORD", WRITER_PW)
    server, url = _start_proxy_server()
    try:
        rc = project_key.main(_base_argv(_write_config(tmp_path), url))
    finally:
        server.shutdown()
        server.server_close()

    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out == f"{ISSUED_KEY}\n"
    assert _Registry.registered == ["finrag--smoke"]
    assert MASTER_KEY not in captured.out + captured.err
    assert WRITER_PW not in captured.out + captured.err
    assert ISSUED_KEY not in captured.err


def test_cli_does_not_accept_secrets_as_arguments(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = [
        *_base_argv(_write_config(tmp_path), "http://127.0.0.1:1"),
        "--master-key",
        MASTER_KEY,
    ]
    with pytest.raises(SystemExit) as info:
        project_key.main(argv)

    assert info.value.code != 0
    captured = capsys.readouterr()
    assert MASTER_KEY not in captured.out + captured.err


@pytest.mark.parametrize("missing_var", ["LITELLM_MASTER_KEY", "LLMGATE_WRITER_PASSWORD"])
def test_cli_fails_with_exit_1_when_env_secret_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing_var: str,
) -> None:
    monkeypatch.setenv("LITELLM_MASTER_KEY", MASTER_KEY)
    monkeypatch.setenv("LLMGATE_WRITER_PASSWORD", WRITER_PW)
    monkeypatch.delenv(missing_var, raising=False)

    rc = project_key.main(_base_argv(_write_config(tmp_path), "http://127.0.0.1:1"))

    captured = capsys.readouterr()
    assert rc == 1
    assert captured.out == ""
    assert missing_var in captured.err
    assert MASTER_KEY not in captured.out + captured.err
    assert WRITER_PW not in captured.out + captured.err


def test_cli_returns_exit_1_when_key_not_created_without_leaking(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("LITELLM_MASTER_KEY", MASTER_KEY)
    monkeypatch.setenv("LLMGATE_WRITER_PASSWORD", WRITER_PW)
    paths: list[str] = []
    server, url = _start_proxy_server(generate_status=400, paths=paths)
    try:
        rc = project_key.main(_base_argv(_write_config(tmp_path), url))
    finally:
        server.shutdown()
        server.server_close()

    captured = capsys.readouterr()
    assert rc == 1
    assert captured.out == ""
    assert paths == ["/key/list", "/key/generate"]
    assert "key_not_issued" in captured.err
    assert SEEDED_DNI not in captured.err
    assert MASTER_KEY not in captured.err
    assert WRITER_PW not in captured.err


@pytest.mark.parametrize(
    ("existing", "store_error", "code"),
    [
        (["finrag--smoke"], None, "alias_already_active"),
        ([], StoreUnavailable(f"{SEEDED_DNI} {WRITER_PW}"), "budget_not_registered"),
    ],
    ids=["active_alias", "database_down"],
)
def test_cli_never_generates_a_key_without_registered_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    existing: list[str],
    store_error: Exception | None,
    code: str,
) -> None:
    monkeypatch.setenv("LITELLM_MASTER_KEY", MASTER_KEY)
    monkeypatch.setenv("LLMGATE_WRITER_PASSWORD", WRITER_PW)
    monkeypatch.setattr(_Registry, "error", store_error)
    paths: list[str] = []
    server, url = _start_proxy_server(existing_aliases=existing, paths=paths)
    try:
        rc = project_key.main(_base_argv(_write_config(tmp_path), url))
    finally:
        server.shutdown()
        server.server_close()

    captured = capsys.readouterr()
    assert rc == 1
    assert captured.out == ""
    assert code in captured.err
    assert paths == ["/key/list"]
    assert SEEDED_DNI not in captured.err
    assert WRITER_PW not in captured.err


@pytest.mark.parametrize(
    ("flag", "value", "code"),
    [
        ("--max-budget", SEEDED_DNI, "invalid_budget"),
        ("--max-budget", "40.01", "invalid_budget"),
        ("--period", SEEDED_DNI, "invalid_period"),
        ("--project", SEEDED_DNI, "invalid_alias"),
        ("--models", SEEDED_DNI, "invalid_models"),
    ],
)
def test_cli_rejects_invalid_budget_before_any_call_without_echo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flag: str,
    value: str,
    code: str,
) -> None:
    monkeypatch.setenv("LITELLM_MASTER_KEY", MASTER_KEY)
    monkeypatch.setenv("LLMGATE_WRITER_PASSWORD", WRITER_PW)
    paths: list[str] = []
    server, url = _start_proxy_server(paths=paths)
    argv = _base_argv(_write_config(tmp_path), url)
    argv[argv.index(flag) + 1] = value
    try:
        rc = project_key.main(argv)
    finally:
        server.shutdown()
        server.server_close()

    captured = capsys.readouterr()
    assert rc == 1
    assert code in captured.err
    assert SEEDED_DNI not in captured.out + captured.err
    assert paths == []
    assert _Registry.registered == []


def test_cli_returns_exit_2_when_state_unknown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("LITELLM_MASTER_KEY", MASTER_KEY)
    monkeypatch.setenv("LLMGATE_WRITER_PASSWORD", WRITER_PW)

    def fake_create(*args: object, **kwargs: object) -> str:
        del args, kwargs
        raise ProjectKeyError("key_state_unknown")

    monkeypatch.setattr(project_key, "create_project_key", fake_create, raising=False)
    rc = project_key.main(_base_argv(_write_config(tmp_path), "http://127.0.0.1:1"))

    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out == ""
    assert "key_state_unknown" in captured.err


def test_gitignore_ignores_keys_directory() -> None:
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".keys/" in lines


def _run_make(
    tmp_path: Path, *, exit_code: int = 0, stdout: str = ISSUED_KEY, **overrides: str
) -> tuple[int, str, list[str]]:
    """Ejecuta `make project-key` con un `docker` falso y las claves en `tmp_path`.

    Devuelve el código, la salida completa y los argumentos que recibió `docker`.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log_file = tmp_path / "docker.log"
    log_file.unlink(missing_ok=True)
    fake_docker = bin_dir / "docker"
    fake_docker.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{log_file}"\ncat > "{tmp_path}/stdin.py"\n'
        f'printf "%s" "{stdout}"\nexit {exit_code}\n',
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)
    variables = {
        "PROJECT": "finrag",
        "PROVENANCE": "smoke",
        "BUDGET": "1.00",
        "PERIOD": "7d",
        "MODELS": "mock-primary mock-secondary",
        "KEYS_DIR": str(tmp_path / "keys"),
        **overrides,
    }
    proc = subprocess.run(  # noqa: S603
        ["make", "project-key", *(f"{k}={v}" for k, v in variables.items() if v)],  # noqa: S607
        cwd=ROOT,
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}"},
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    args = log_file.read_text(encoding="utf-8").splitlines() if log_file.is_file() else []
    return proc.returncode, proc.stdout + proc.stderr, args


def test_make_project_key_writes_private_file_and_never_overwrites(tmp_path: Path) -> None:
    key_file = tmp_path / "keys" / "finrag--smoke.key"

    rc, output, args = _run_make(tmp_path)

    assert rc == 0, output
    assert ISSUED_KEY not in output
    # El servicio `litellm` ya recibe los secretos y la configuración: no viajan como argumento.
    # Se ejecuta en el proxy que está en marcha: uno nuevo usaría siempre el catálogo simulado.
    assert args[:4] == ["compose", "exec", "-T", "litellm"]
    # El script no está en la imagen: viaja por la entrada estándar.
    assert args[args.index("litellm") + 2] == "-"
    script = (ROOT / "scripts" / "project_key.py").read_text(encoding="utf-8")
    assert (tmp_path / "stdin.py").read_text(encoding="utf-8") == script
    assert not [arg for arg in args if "MASTER_KEY" in arg or "PASSWORD" in arg]
    models_at = args.index("--models")
    assert args[models_at + 1 : models_at + 3] == ["mock-primary", "mock-secondary"]
    assert args[args.index("--provenance") + 1] == "smoke"
    assert key_file.read_text(encoding="utf-8").strip() == ISSUED_KEY
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600

    # Con el fichero ya presente no se llama a docker: la clave nueva no podría guardarse.
    rc, _, args = _run_make(tmp_path, stdout="sk-otra-clave")
    assert rc != 0
    assert args == []
    assert key_file.read_text(encoding="utf-8").strip() == ISSUED_KEY


def test_make_project_key_without_provenance_uses_project_alias(tmp_path: Path) -> None:
    rc, output, args = _run_make(tmp_path, PROVENANCE="")

    assert rc == 0, output
    assert "--provenance" not in args
    assert (tmp_path / "keys" / "finrag.key").is_file()


@pytest.mark.parametrize(("exit_code", "stdout"), [(1, "parcial"), (2, ""), (0, "")])
def test_make_project_key_failure_leaves_no_file(
    tmp_path: Path, exit_code: int, stdout: str
) -> None:
    rc, _, args = _run_make(tmp_path, exit_code=exit_code, stdout=stdout)

    assert args, "make project-key debe invocar docker"
    assert rc != 0
    keys_dir = tmp_path / "keys"
    assert not keys_dir.exists() or list(keys_dir.iterdir()) == []


@pytest.mark.parametrize("missing", ["PROJECT", "BUDGET", "PERIOD", "MODELS"])
def test_make_project_key_names_the_missing_variable(tmp_path: Path, missing: str) -> None:
    rc, output, args = _run_make(tmp_path, **{missing: ""})

    assert rc != 0
    assert missing in output
    assert args == []
