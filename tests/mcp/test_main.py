"""Arranque del servidor MCP: configuración cerrada y logs silenciados (Fase 4 · T1). En rojo."""

import logging

import pytest

from llmgate.mcp.__main__ import configure_logging, main
from llmgate.readmodels.application.export import build_export
from tests.mcp.fixtures import NOW, make_store

SENTINEL = "centinela-arg-41d2"


@pytest.mark.parametrize(
    "argv",
    [
        [f"--{SENTINEL}"],
        ["--export"],
        ["--export", "/nada", SENTINEL],
    ],
)
def test_bad_arguments_exit_2_without_echo(argv, capsys) -> None:
    assert main(argv) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.strip() != ""
    assert SENTINEL not in err


@pytest.mark.parametrize(
    "content",
    [None, "{roto", '{"schema_version": "1.0"}'],
)
def test_unusable_export_exits_2_without_path(tmp_path, content, capsys) -> None:
    path = tmp_path / SENTINEL / "export.json"
    if content is not None:
        path.parent.mkdir()
        path.write_text(content, encoding="utf-8")
    assert main(["--export", str(path)]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.strip() != ""
    assert SENTINEL not in err


def test_database_mode_without_password_exits_2(monkeypatch, capsys) -> None:
    monkeypatch.delenv("LLMGATE_READER_PASSWORD", raising=False)
    monkeypatch.setenv("LLMGATE_DB_HOST", SENTINEL)
    assert main([]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert "LLMGATE_READER_PASSWORD" in err
    assert SENTINEL not in err


def test_valid_export_is_served(tmp_path, monkeypatch) -> None:
    path = tmp_path / "export.json"
    path.write_text(build_export(make_store(), now=NOW).model_dump_json(), encoding="utf-8")
    served = []
    monkeypatch.setattr("llmgate.mcp.__main__.serve_stdio", served.append)
    assert main(["--export", str(path)]) == 0
    assert len(served) == 1


def test_sdk_loggers_are_silenced() -> None:
    configure_logging()
    for name in ("mcp", "mcp.server", "mcp.server.lowlevel.server", "mcp.shared"):
        logger = logging.getLogger(name)
        assert not logger.isEnabledFor(logging.CRITICAL)
