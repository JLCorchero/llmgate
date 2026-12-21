"""Arranque del servidor MCP: configuración cerrada y logs silenciados (Fase 4 · T1). En rojo."""

import json
import logging
import re
import subprocess
import sys
import threading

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


LOG_LINE = re.compile(
    r"^tool=(spend_and_budgets|recent_eval_runs|failed_eval_runs|pii_summary|unknown) "
    r"result=(ok|invalid_parameter|unavailable|internal) ms=\d+$"
)


def test_stdio_subprocess_writes_only_json_rpc_to_stdout(tmp_path) -> None:
    """Proceso real por `stdio`: `stdout` solo JSON-RPC, `stderr` solo líneas propias (P2.1)."""
    path = tmp_path / "export.json"
    path.write_text(build_export(make_store(), now=NOW).model_dump_json(), encoding="utf-8")
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "failed_eval_runs", "arguments": {"limit": 2}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "recent_eval_runs", "arguments": {"limit": 99, SENTINEL: 1}}},
    ]  # fmt: skip
    # Como un cliente real: no cierra la entrada hasta tener las 4 respuestas.
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "llmgate.mcp", "--export", str(path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    watchdog = threading.Timer(30, proc.kill)
    watchdog.start()
    try:
        proc.stdin.write("".join(json.dumps(m) + "\n" for m in messages))
        proc.stdin.flush()
        stdout_lines: list[str] = []
        while sum('"id"' in line for line in stdout_lines) < 4:
            line = proc.stdout.readline()
            if not line:
                break
            stdout_lines.append(line)
        proc.stdin.close()
        rest = proc.stdout.read()
        stderr = proc.stderr.read()
        proc.wait(timeout=30)
    finally:
        watchdog.cancel()
    stdout = "".join(stdout_lines) + rest
    assert proc.returncode == 0
    replies = [json.loads(line) for line in stdout.splitlines() if line.strip()]
    assert all(reply.get("jsonrpc") == "2.0" for reply in replies)
    by_id = {reply["id"]: reply for reply in replies if "id" in reply}
    assert sorted(by_id) == [1, 2, 3, 4]
    assert len(by_id[2]["result"]["tools"]) == 4
    assert by_id[3]["result"]["isError"] is False
    assert [i["run_number"] for i in by_id[3]["result"]["structuredContent"]["items"]] == [5, 4]
    assert by_id[4]["result"]["content"][0]["text"] == "invalid_parameter"
    lines = [line for line in stderr.splitlines() if line.strip()]
    assert len(lines) == 2
    assert all(LOG_LINE.match(line) for line in lines)
    assert SENTINEL not in stdout + stderr
