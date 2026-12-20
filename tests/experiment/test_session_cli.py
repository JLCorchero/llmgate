"""Tests de `scripts/session.py` (Fase 3 · T8d)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

from llmgate.finops.domain.attribution import ModelCatalog
from tests.experiment.test_cli import COMMIT_SHA as GIT_HEAD
from tests.experiment.test_cli import _run_wrapper

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "session.py"
WRAPPER_PATH = REPO_ROOT / "scripts" / "session.sh"
COMMIT_SHA = "e" * 40


def _load_cli() -> Any:
    spec = importlib.util.spec_from_file_location("llmgate_session_cli", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_rejects_short_commit_sha(capsys: pytest.CaptureFixture[str]) -> None:
    cli = _load_cli()
    code = cli.main(["--commit", "abc123"], catalog=ModelCatalog({"ministral-14b-2512": "real"}))
    assert code == 2
    assert "invalid_commit" in capsys.readouterr().err


def test_cli_rejects_abbreviated_confirm_flag(capsys: pytest.CaptureFixture[str]) -> None:
    cli = _load_cli()
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--commit", COMMIT_SHA, "--confirm-real"])
    assert exc_info.value.code == 2
    assert "invalid_arguments" in capsys.readouterr().err


def test_cli_requires_env_vars_without_leaking_values(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("LITELLM_MASTER_KEY", raising=False)
    monkeypatch.delenv("LLMGATE_WRITER_PASSWORD", raising=False)
    cli = _load_cli()
    code = cli.main(["--commit", COMMIT_SHA], catalog=ModelCatalog({"ministral-14b-2512": "real"}))
    assert code == 2
    err = capsys.readouterr().err
    assert "missing_env_litellm_master_key" in err


def test_wrapper_runs_in_container_and_saves_the_report(tmp_path: Path) -> None:
    out_file = tmp_path / "session.json"
    rc, output, docker_args, _ = _run_wrapper(
        tmp_path,
        ["--out", str(out_file), "--confirm-real-spend"],
        docker_exit_code=1,
        docker_stdout="{}\n",
        wrapper=WRAPPER_PATH,
    )

    assert docker_args != [], output
    assert rc == 1
    joined = "\n".join(docker_args)
    assert "scripts/session.py:/app/scripts/session.py:ro" in joined
    assert "policies:/app/policies:ro" in joined
    assert docker_args[docker_args.index("--commit") + 1] == GIT_HEAD
    assert "--confirm-real-spend" in docker_args
    assert out_file.read_text(encoding="utf-8") == "{}\n"


def test_wrapper_dirty_repo_blocks_only_real_spend(tmp_path: Path) -> None:
    out = ["--out", str(tmp_path / "session.json")]

    rc, _, docker_args, _ = _run_wrapper(
        tmp_path, [*out, "--confirm-real-spend"], git_dirty=True, wrapper=WRAPPER_PATH
    )
    assert rc != 0
    assert docker_args == []

    rc, output, docker_args, _ = _run_wrapper(tmp_path, out, git_dirty=True, wrapper=WRAPPER_PATH)
    assert rc == 0, output
    assert docker_args != []


def test_wrapper_without_report_keeps_the_previous_one(tmp_path: Path) -> None:
    out_file = tmp_path / "session.json"
    out_file.write_text("anterior", encoding="utf-8")
    rc, _, docker_args, _ = _run_wrapper(
        tmp_path,
        ["--out", str(out_file)],
        docker_exit_code=2,
        docker_stdout="",
        wrapper=WRAPPER_PATH,
    )
    assert docker_args != []
    assert rc == 2
    assert out_file.read_text(encoding="utf-8") == "anterior"
    assert list(tmp_path.glob(".tmp.*")) == []
