"""Tests de `LiteLlmKeySpendReader` con servidor HTTP local (Fase 3 · T8b)."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from llmgate.experiment.adapters.litellm_spend import LiteLlmKeySpendReader
from llmgate.experiment.ports import KeySpendError

MASTER_KEY = "sk-master-spend-secret"
TARGET_ALIAS = "llmgate--experiment"


class _SpendProxyState:
    def __init__(self) -> None:
        self.status = 200
        self.raw_body: bytes | None = None
        self.body: Any = {"keys": []}
        self.headers: dict[str, str] = {}
        self.requests: list[tuple[str, str, dict[str, list[str]], str | None]] = []
        self.redirect_target_hit = False


@pytest.fixture
def fake_proxy() -> Iterator[tuple[str, _SpendProxyState]]:
    state = _SpendProxyState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            _ = (format, args)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/redirect-target":
                state.redirect_target_hit = True
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"keys": [{"key_alias": "llmgate--experiment", "spend": 0}]}')
                return

            state.requests.append(
                (
                    self.command,
                    parsed.path,
                    parse_qs(parsed.query),
                    self.headers.get("Authorization"),
                )
            )
            data = (
                state.raw_body
                if state.raw_body is not None
                else json.dumps(state.body).encode("utf-8")
            )
            self.send_response(state.status)
            self.send_header("Content-Type", "application/json")
            for k, v in state.headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    try:
        yield f"http://{host}:{port}", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_spend_reader_parses_exact_decimal_without_float(
    fake_proxy: tuple[str, _SpendProxyState],
) -> None:
    base_url, state = fake_proxy
    state.raw_body = (
        b'{"keys": ['
        b'{"key_alias": "llmgate--experiment-other", "spend": 9.99},'
        b'{"key_alias": "llmgate--experiment", "spend": 0.123456789012}'
        b"]}"
    )

    reader = LiteLlmKeySpendReader(base_url, MASTER_KEY)
    spend = reader.fetch_spend_usd(TARGET_ALIAS)

    assert spend == Decimal("0.123456789012")
    assert len(state.requests) == 1
    method, path, query, auth = state.requests[0]
    assert method == "GET"
    assert path == "/key/list"
    assert query.get("key_alias") == [TARGET_ALIAS]
    assert auth == f"Bearer {MASTER_KEY}"


@pytest.mark.parametrize(
    "raw_body",
    [
        b'{"keys": []}',
        b'{"keys": [{"key_alias": "llmgate--experiment-2", "spend": 0.5}]}',
        b'{"keys": [{"key_alias": "llmgate--experiment"}]}',
        b'{"keys": [{"key_alias": "llmgate--experiment", "spend": null}]}',
        b'{"keys": [{"key_alias": "llmgate--experiment", "spend": -0.01}]}',
        b'{"keys": [{"key_alias": "llmgate--experiment", "spend": "NaN"}]}',
        b'{"keys": [{"key_alias": "llmgate--experiment", "spend": "Infinity"}]}',
    ],
)
def test_spend_reader_rejects_invalid_or_missing_spend(
    fake_proxy: tuple[str, _SpendProxyState], raw_body: bytes
) -> None:
    base_url, state = fake_proxy
    state.raw_body = raw_body
    reader = LiteLlmKeySpendReader(base_url, MASTER_KEY)

    with pytest.raises(KeySpendError) as exc_info:
        reader.fetch_spend_usd(TARGET_ALIAS)

    assert MASTER_KEY not in str(exc_info.value)


def test_spend_reader_rejects_non_200_and_hides_master_key(
    fake_proxy: tuple[str, _SpendProxyState],
) -> None:
    base_url, state = fake_proxy
    state.status = 500
    state.body = {"error": f"bad auth {MASTER_KEY}"}
    reader = LiteLlmKeySpendReader(base_url, MASTER_KEY)

    with pytest.raises(KeySpendError) as exc_info:
        reader.fetch_spend_usd(TARGET_ALIAS)

    assert MASTER_KEY not in str(exc_info.value)


def test_spend_reader_does_not_follow_redirects(
    fake_proxy: tuple[str, _SpendProxyState],
) -> None:
    base_url, state = fake_proxy
    state.status = 302
    state.headers = {"Location": f"{base_url}/redirect-target"}
    state.body = {}
    reader = LiteLlmKeySpendReader(base_url, MASTER_KEY)

    with pytest.raises(KeySpendError) as exc_info:
        reader.fetch_spend_usd(TARGET_ALIAS)

    assert state.redirect_target_hit is False
    assert MASTER_KEY not in str(exc_info.value)
