"""Tests del CLI `scripts/experiment.py` y del wrapper `scripts/experiment.sh` (Fase 3 · T8b)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "experiment.py"
WRAPPER_PATH = REPO_ROOT / "scripts" / "experiment.sh"
COMMIT_SHA = "b" * 40
VIRTUAL_KEY = "sk-virt-fake-999"


def _load_cli():
    spec = importlib.util.spec_from_file_location("experiment_cli", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_proxy_config_default_is_container_path() -> None:
    cli = _load_cli()
    args = cli._parse_args([])

    assert args.proxy_config == Path("/app/config.yaml")
    assert "litellm/config.yaml" not in str(args.proxy_config)


def test_cli_accepts_container_flags() -> None:
    cli = _load_cli()
    args = cli._parse_args(
        [
            "--commit",
            COMMIT_SHA,
            "--proxy-url",
            "http://litellm:4000",
            "--proxy-config",
            "/app/config.yaml",
            "--db-host",
            "postgres",
        ]
    )

    assert args.commit == COMMIT_SHA
    assert args.proxy_url == "http://litellm:4000"
    assert args.proxy_config == Path("/app/config.yaml")
    assert args.db_host == "postgres"


def test_abbreviated_confirmation_is_rejected() -> None:
    cli = _load_cli()

    with pytest.raises(SystemExit) as exc_info:
        cli._parse_args(["--confirm-real"])

    assert exc_info.value.code == 2


def test_estimate_runs_without_network(capsys: pytest.CaptureFixture[str]) -> None:
    cli = _load_cli()
    rc = cli.main(["--estimate"])
    captured = capsys.readouterr()

    assert rc == 0
    assert "ministral-14b-2512" in captured.out
    assert "claude-opus-4.6" in captured.out


def _run_wrapper(
    tmp_path: Path,
    args: list[str],
    *,
    git_dirty: bool = False,
    docker_exit_code: int = 0,
    docker_stdout: str = '{"result": {"verdict": "PASS"}}\n',
    compose_file: str | None = None,
    wrapper: Path = WRAPPER_PATH,
) -> tuple[int, str, list[str], str]:
    """Ejecuta `wrapper` con `docker` y `git` falsos."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker_log = tmp_path / "docker.log"
    docker_log.unlink(missing_ok=True)
    compose_env_log = tmp_path / "compose_env.log"
    compose_env_log.unlink(missing_ok=True)

    fake_docker = bin_dir / "docker"
    fake_docker.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$@" >> "{docker_log}"\n'
        f'printf "%s" "${{COMPOSE_FILE:-}}" > "{compose_env_log}"\n'
        f"printf \"%s\" '{docker_stdout}'\n"
        f"exit {docker_exit_code}\n",
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)

    porcelain = " M src/foo.py\n" if git_dirty else ""
    fake_git = bin_dir / "git"
    fake_git.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "status" ]; then\n'
        f'  printf "%s" "{porcelain}"\n'
        "  exit 0\n"
        "fi\n"
        'if [ "$1" = "rev-parse" ]; then\n'
        f'  printf "%s\\n" "{COMMIT_SHA}"\n'
        "  exit 0\n"
        "fi\n"
        "exit 1\n",
        encoding="utf-8",
    )
    fake_git.chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
    }
    if compose_file is not None:
        env["COMPOSE_FILE"] = compose_file
    else:
        env.pop("COMPOSE_FILE", None)

    proc = subprocess.run(  # noqa: S603
        [str(wrapper), *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    docker_args = (
        docker_log.read_text(encoding="utf-8").splitlines() if docker_log.is_file() else []
    )
    seen_compose = compose_env_log.read_text(encoding="utf-8") if compose_env_log.is_file() else ""
    return proc.returncode, proc.stdout + proc.stderr, docker_args, seen_compose


def test_wrapper_runs_in_container_with_ro_mounts_and_compose_file(tmp_path: Path) -> None:
    out_file = tmp_path / "report.json"
    payload = '{"result": {"verdict": "PASS"}}\n'
    custom_compose = "docker-compose.yml:docker-compose.override.yml"

    rc, output, docker_args, seen_compose = _run_wrapper(
        tmp_path,
        ["--out", str(out_file), "--confirm-real-spend"],
        docker_exit_code=0,
        docker_stdout=payload,
        compose_file=custom_compose,
    )

    assert rc == 0, output
    assert VIRTUAL_KEY not in output
    assert "compose" in docker_args
    assert "run" in docker_args
    assert "--rm" in docker_args
    assert "--no-deps" in docker_args
    assert "-T" in docker_args
    assert seen_compose == custom_compose

    # Montajes de solo lectura requeridos
    joined = "\n".join(docker_args)
    assert "scripts/experiment.py:/app/scripts/experiment.py:ro" in joined
    assert "policies:/app/policies:ro" in joined
    assert "evals:/app/evals:ro" in joined
    assert "prompts:/app/prompts:ro" in joined

    assert docker_args[docker_args.index("--commit") + 1] == COMMIT_SHA
    assert docker_args[docker_args.index("--proxy-config") + 1] == "/app/config.yaml"
    assert out_file.read_text(encoding="utf-8") == payload


@pytest.mark.parametrize("exit_code", [1, 2])
def test_wrapper_saves_report_even_when_exit_code_is_1_or_2(tmp_path: Path, exit_code: int) -> None:
    out_file = tmp_path / "report.json"
    payload = f'{{"result": {{"verdict": "{"FAIL" if exit_code == 1 else "INCONCLUSIVE"}"}}}}\n'

    rc, _, docker_args, _ = _run_wrapper(
        tmp_path,
        ["--out", str(out_file)],
        docker_exit_code=exit_code,
        docker_stdout=payload,
    )

    assert docker_args, "experiment.sh debe invocar docker"
    assert rc == exit_code
    assert out_file.is_file()
    assert out_file.read_text(encoding="utf-8") == payload


def test_wrapper_dirty_repo_makes_zero_docker_calls(tmp_path: Path) -> None:
    out_file = tmp_path / "report.json"

    rc, _, docker_args, _ = _run_wrapper(
        tmp_path,
        ["--out", str(out_file), "--confirm-real-spend"],
        git_dirty=True,
    )

    assert rc != 0
    assert docker_args == []
    assert not out_file.exists()


def test_wrapper_dirty_repo_is_allowed_without_real_spend(tmp_path: Path) -> None:
    """Sin confirmación solo caben modelos simulados: el smoke corre antes del commit."""
    out_file = tmp_path / "report.json"

    rc, output, docker_args, _ = _run_wrapper(tmp_path, ["--out", str(out_file)], git_dirty=True)

    assert rc == 0, output
    assert docker_args != []
    assert "--confirm-real-spend" not in docker_args


def test_wrapper_without_report_keeps_the_previous_one(tmp_path: Path) -> None:
    out_file = tmp_path / "report.json"
    out_file.write_text("anterior", encoding="utf-8")

    rc, _, docker_args, _ = _run_wrapper(
        tmp_path, ["--out", str(out_file)], docker_exit_code=2, docker_stdout=""
    )

    assert docker_args != []
    assert rc == 2
    assert out_file.read_text(encoding="utf-8") == "anterior"


def test_wrapper_estimate_runs_on_host_without_docker(tmp_path: Path) -> None:
    rc, output, docker_args, _ = _run_wrapper(tmp_path, ["--estimate"])

    assert rc == 0, output
    assert docker_args == []
    assert "ministral-14b-2512" in output
    assert "claude-opus-4.6" in output
