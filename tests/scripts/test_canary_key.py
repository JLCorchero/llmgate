"""Tests de `scripts/canary_key.py` contra servidor HTTP falso local."""

from __future__ import annotations

import json
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from scripts import canary_key


class _FakeProxyState:
    def __init__(self, *, status: int = 200, generated_key: str = "sk-virt-secret-123") -> None:
        self.status = status
        self.generated_key = generated_key
        self.requests: list[tuple[str, dict[str, Any], str | None]] = []


def _start_fake_proxy(state: _FakeProxyState) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            _ = (format, args)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            body = json.loads(raw.decode("utf-8"))
            auth = self.headers.get("Authorization")
            state.requests.append((self.path, body, auth))

            if state.status != 200:
                payload = json.dumps({"error": "upstream_error"}).encode("utf-8")
                self.send_response(state.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            if self.path == "/key/generate":
                resp = {"key": state.generated_key}
            elif self.path == "/key/delete":
                resp = {"deleted_keys": body.get("keys", [])}
            else:
                self.send_response(404)
                self.end_headers()
                return

            payload = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


def test_generate_allows_boundary_budget_and_writes_0600_without_leaking(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    master_key = "sk-master-top-secret"
    virtual_key = "sk-virt-top-secret"
    monkeypatch.setenv("LITELLM_MASTER_KEY", master_key)
    state = _FakeProxyState(generated_key=virtual_key)
    server, url = _start_fake_proxy(state)
    out_file = tmp_path / "canary.key"
    try:
        rc = canary_key.main(
            [
                "generate",
                "--proxy-url",
                url,
                "--models",
                "canary-chat",
                "--max-budget",
                "0.10",
                "--duration",
                "15m",
                "--out",
                str(out_file),
            ]
        )
    finally:
        server.shutdown()
        server.server_close()

    assert rc == 0
    assert out_file.is_file()
    assert out_file.read_text(encoding="utf-8") == virtual_key
    mode = stat.S_IMODE(out_file.stat().st_mode)
    assert mode == 0o600

    captured = capsys.readouterr()
    assert virtual_key not in captured.out
    assert virtual_key not in captured.err
    assert master_key not in captured.out
    assert master_key not in captured.err

    assert len(state.requests) == 1
    path, payload, auth = state.requests[0]
    assert path == "/key/generate"
    assert auth == f"Bearer {master_key}"
    assert payload["max_budget"] == 0.10
    assert payload["duration"] == "15m"
    assert payload["models"] == ["canary-chat"]


def test_generate_rejects_budget_above_0_10(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    master_key = "sk-master-top-secret"
    monkeypatch.setenv("LITELLM_MASTER_KEY", master_key)
    state = _FakeProxyState()
    server, url = _start_fake_proxy(state)
    out_file = tmp_path / "canary.key"
    try:
        rc = canary_key.main(
            [
                "generate",
                "--proxy-url",
                url,
                "--models",
                "canary-chat",
                "--max-budget",
                "0.1001",
                "--out",
                str(out_file),
            ]
        )
    finally:
        server.shutdown()
        server.server_close()

    assert rc != 0
    assert not out_file.exists()
    assert state.requests == []
    captured = capsys.readouterr()
    assert master_key not in captured.out
    assert master_key not in captured.err


def test_generate_http_error_returns_nonzero_and_hides_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    master_key = "sk-master-top-secret"
    monkeypatch.setenv("LITELLM_MASTER_KEY", master_key)
    state = _FakeProxyState(status=500)
    server, url = _start_fake_proxy(state)
    out_file = tmp_path / "canary.key"
    try:
        rc = canary_key.main(
            [
                "generate",
                "--proxy-url",
                url,
                "--models",
                "canary-chat",
                "--max-budget",
                "0.05",
                "--out",
                str(out_file),
            ]
        )
    finally:
        server.shutdown()
        server.server_close()

    assert rc != 0
    assert not out_file.exists()
    captured = capsys.readouterr()
    assert master_key not in captured.out
    assert master_key not in captured.err


def test_delete_calls_endpoint_removes_file_and_is_idempotent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    master_key = "sk-master-top-secret"
    virtual_key = "sk-virt-delete-me"
    monkeypatch.setenv("LITELLM_MASTER_KEY", master_key)
    state = _FakeProxyState()
    server, url = _start_fake_proxy(state)
    key_file = tmp_path / "canary.key"
    key_file.write_text(virtual_key, encoding="utf-8")
    try:
        rc1 = canary_key.main(["delete", "--proxy-url", url, "--key-file", str(key_file)])
        rc2 = canary_key.main(["delete", "--proxy-url", url, "--key-file", str(key_file)])
    finally:
        server.shutdown()
        server.server_close()

    assert rc1 == 0
    assert rc2 == 0
    assert not key_file.exists()
    assert len(state.requests) == 1
    path, payload, auth = state.requests[0]
    assert path == "/key/delete"
    assert auth == f"Bearer {master_key}"
    assert payload == {"keys": [virtual_key]}

    captured = capsys.readouterr()
    assert virtual_key not in captured.out
    assert virtual_key not in captured.err
    assert master_key not in captured.out
    assert master_key not in captured.err
