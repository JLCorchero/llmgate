"""Tests de los CLI `import_runs.py`, `export_panel.py` y el envoltorio `tools.sh` (T9)."""

from __future__ import annotations

import importlib.util
import os
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
IMPORT_CLI = REPO_ROOT / "scripts" / "import_runs.py"
EXPORT_CLI = REPO_ROOT / "scripts" / "export_panel.py"
WRAPPER = REPO_ROOT / "scripts" / "tools.sh"


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_wrapper(
    tmp_path: Path,
    args: list[str],
    *,
    docker_exit_code: int = 0,
    docker_stdout: str = "",
) -> tuple[int, str, str, list[str]]:
    bin_dir = tmp_path / "fake bin"
    bin_dir.mkdir(exist_ok=True)
    log_file = tmp_path / "docker.args"
    out_payload = tmp_path / "docker.out"
    out_payload.write_text(docker_stdout, encoding="utf-8")

    fake_docker = bin_dir / "docker"
    fake_docker.write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$@" > "{log_file}"\n'
        f'cat "{out_payload}"\n'
        f"exit {docker_exit_code}\n",
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)

    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    proc = subprocess.run(  # noqa: S603
        [str(WRAPPER), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    recorded = log_file.read_text(encoding="utf-8").splitlines() if log_file.exists() else []
    return proc.returncode, proc.stdout, proc.stderr, recorded


@pytest.mark.parametrize(
    ("name", "path", "abbrev_flag"),
    [
        ("llmgate_import_runs_cli", IMPORT_CLI, "--manif"),
        ("llmgate_export_panel_cli", EXPORT_CLI, "--db-h"),
    ],
)
def test_cli_rejects_abbreviated_flags(
    name: str,
    path: Path,
    abbrev_flag: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cli = _load_module(name, path)
    with pytest.raises(SystemExit) as exc_info:
        cli.main([abbrev_flag, "valor-secreto"])
    assert exc_info.value.code == 2
    err = capsys.readouterr().err
    assert "invalid_arguments" in err
    assert "valor-secreto" not in err


@pytest.mark.parametrize(
    ("name", "path", "env_var", "expected_code"),
    [
        (
            "llmgate_import_runs_cli",
            IMPORT_CLI,
            "LLMGATE_WRITER_PASSWORD",
            "missing_env_llmgate_writer_password",
        ),
        (
            "llmgate_export_panel_cli",
            EXPORT_CLI,
            "LLMGATE_READER_PASSWORD",
            "missing_env_llmgate_reader_password",
        ),
    ],
)
def test_cli_requires_password_env_without_leaking_values(
    name: str,
    path: Path,
    env_var: str,
    expected_code: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv(env_var, raising=False)
    cli = _load_module(name, path)
    code = cli.main(["--db-host", "host-prueba"])
    assert code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.strip() == expected_code
    assert "host-prueba" not in captured.err


def test_wrapper_import_runs_invokes_tools_profile(tmp_path: Path) -> None:
    rc, stdout, _, docker_args = _run_wrapper(
        tmp_path,
        ["import-runs"],
        docker_exit_code=0,
        docker_stdout="inserted=9 already_imported=0\n",
    )
    assert rc == 0
    assert stdout == "inserted=9 already_imported=0\n"
    assert docker_args[:9] == [
        "compose",
        "--profile",
        "tools",
        "run",
        "--build",
        "--quiet-build",
        "--rm",
        "--no-deps",
        "-T",
    ]
    assert "tools" in docker_args
    assert "/app/scripts/import_runs.py" in docker_args


def test_wrapper_export_success_writes_644_and_handles_spaces(tmp_path: Path) -> None:
    target_dir = tmp_path / "dir con espacios"
    out_file = target_dir / "panel export.json"
    rc, _, _, docker_args = _run_wrapper(
        tmp_path,
        ["export-panel", "--out", str(out_file)],
        docker_exit_code=0,
        docker_stdout='{\n  "ok": true\n}\n',
    )
    assert rc == 0
    assert "--build" in docker_args
    assert "--quiet-build" in docker_args
    assert "/app/scripts/export_panel.py" in docker_args
    assert out_file.read_text(encoding="utf-8") == '{\n  "ok": true\n}\n'
    assert stat.S_IMODE(out_file.stat().st_mode) == 0o644
    assert list(target_dir.glob(".tmp.*")) == []


def test_export_cli_hides_validation_error_values(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from pydantic import ValidationError

    cli = _load_module("llmgate_export_panel_cli_invalid", EXPORT_CLI)
    monkeypatch.setenv("LLMGATE_READER_PASSWORD", "dummy-reader-value")

    class _FakeSnapshot:
        def __enter__(self) -> object:
            return object()

        def __exit__(self, *_: object) -> None:
            return None

    class _FakeStore:
        def __init__(self, engine: object) -> None:
            del engine

        def snapshot(self) -> _FakeSnapshot:
            return _FakeSnapshot()

    monkeypatch.setattr(cli, "PostgresReadStore", _FakeStore)

    def _fail_validation(*_: object, **__: object) -> object:
        raise ValidationError.from_exception_data(
            "PanelExport",
            [
                {
                    "type": "literal_error",
                    "loc": ("project",),
                    "input": "SECRETO-SEMBRADO",
                    "ctx": {"expected": "'finrag'"},
                }
            ],
        )

    monkeypatch.setattr(cli, "build_export", _fail_validation)
    code = cli.main(["--db-host", "localhost"])
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.strip() == "invalid_data"
    assert "SECRETO-SEMBRADO" not in captured.err


@pytest.mark.parametrize(
    ("exit_code", "stdout"),
    [
        (1, '{"parcial": true}\n'),
        (0, ""),
    ],
)
def test_wrapper_export_failure_or_empty_keeps_previous_file(
    tmp_path: Path,
    exit_code: int,
    stdout: str,
) -> None:
    out_file = tmp_path / "panel-export.json"
    out_file.write_text("anterior", encoding="utf-8")
    rc, _, _, _ = _run_wrapper(
        tmp_path,
        ["export-panel", "--out", str(out_file)],
        docker_exit_code=exit_code,
        docker_stdout=stdout,
    )
    assert rc != 0
    assert out_file.read_text(encoding="utf-8") == "anterior"
    assert list(tmp_path.glob(".tmp.*")) == []
