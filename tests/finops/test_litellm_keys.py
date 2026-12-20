"""Tests del adaptador HTTP `LiteLlmKeyIssuer` (Fase 3 · T4 · Entrega 1 ROJO)."""

import json
import threading
import time
from collections.abc import Iterator
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from llmgate.finops.adapters.litellm_keys import LiteLlmKeyIssuer
from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.finops.ports import KeyIssueUnknown, KeyNotIssued

MASTER_KEY = "sk-master-fake-000"
ISSUED_KEY = "sk-virt-fake-111"
SEEDED_DNI = "12345678Z"


def _budget(*, period: str = "7d") -> ProjectBudget:
    return ProjectBudget(
        origin="simulated",
        provenance="test_session",
        project="finrag",
        key_alias="finrag--test_session",
        max_budget_usd=Decimal("0.25"),
        period=period,
        models=("mock-primary", "mock-secondary"),
    )


class _ProxyState:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict[str, list[str]], Any, str | None]] = []
        self.status = 200
        self.body: Any = None
        self.raw_body: bytes | None = None
        self.headers: dict[str, str] = {}
        self.drop_connection = False
        self.delay_s = 0.0
        # Respuestas (estado, cuerpo) por ruta; si falta la ruta se usa `status`/`body`.
        self.by_path: dict[str, tuple[int, Any]] = {}
        self.redirect_target_hit = False


@pytest.fixture
def fake_proxy() -> Iterator[tuple[str, _ProxyState]]:
    state = _ProxyState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            _ = (format, args)

        def _handle(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/redirect-target":
                state.redirect_target_hit = True
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"key": "should-not-follow"}')
                return

            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            payload = json.loads(raw.decode("utf-8")) if raw else None
            state.requests.append(
                (
                    self.command,
                    parsed.path,
                    parse_qs(parsed.query),
                    payload,
                    self.headers.get("Authorization"),
                )
            )
            if state.delay_s > 0:
                time.sleep(state.delay_s)
            if state.drop_connection:
                self.connection.close()
                return

            status = state.status
            if parsed.path in state.by_path:
                status, path_body = state.by_path[parsed.path]
                data = json.dumps(path_body).encode("utf-8")
            elif state.raw_body is not None:
                data = state.raw_body
            elif state.body is not None:
                data = json.dumps(state.body).encode("utf-8")
            else:
                data = b"{}"

            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            for k, v in state.headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._handle()

        def do_POST(self) -> None:
            self._handle()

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


def _assert_no_secrets(exc: BaseException) -> None:
    text = str(exc)
    assert MASTER_KEY not in text
    assert ISSUED_KEY not in text
    assert SEEDED_DNI not in text
    assert exc.__cause__ is None
    assert exc.__context__ is None or exc.__suppress_context__


def test_alias_exists_matches_exact_alias_and_sends_auth(
    fake_proxy: tuple[str, _ProxyState],
) -> None:
    url, state = fake_proxy
    state.body = {"keys": [{"key_alias": "finrag--test_session", "token": "tok"}]}
    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=2.0)

    assert issuer.alias_exists("finrag--test_session") is True

    method, path, query, _, auth = state.requests[0]
    assert method == "GET"
    assert path == "/key/list"
    assert query.get("key_alias") == ["finrag--test_session"]
    assert query.get("return_full_object") == ["true"]
    assert auth == f"Bearer {MASTER_KEY}"


def test_alias_exists_rejects_partial_substring_match(
    fake_proxy: tuple[str, _ProxyState],
) -> None:
    url, state = fake_proxy
    state.body = {"keys": [{"key_alias": "finrag--test_session"}]}
    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=2.0)

    assert issuer.alias_exists("finrag") is False


@pytest.mark.parametrize(
    ("period", "expect_duration"),
    [("total", False), ("1d", True), ("7d", True), ("30d", True)],
)
def test_issue_payload_omits_budget_duration_for_total(
    fake_proxy: tuple[str, _ProxyState],
    period: str,
    expect_duration: bool,
) -> None:
    url, state = fake_proxy
    state.body = {"key": ISSUED_KEY}
    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=2.0)

    result = issuer.issue(_budget(period=period))

    assert result == ISSUED_KEY
    method, path, _, payload, auth = state.requests[0]
    assert method == "POST"
    assert path == "/key/generate"
    assert auth == f"Bearer {MASTER_KEY}"
    assert payload["key_alias"] == "finrag--test_session"
    assert payload["models"] == ["mock-primary", "mock-secondary"]
    assert payload["max_budget"] == 0.25
    if expect_duration:
        assert payload["budget_duration"] == period
    else:
        assert "budget_duration" not in payload


def test_revoke_posts_key_aliases(fake_proxy: tuple[str, _ProxyState]) -> None:
    url, state = fake_proxy
    state.body = {"deleted_keys": ["finrag--test_session"]}
    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=2.0)

    issuer.revoke("finrag--test_session")

    assert len(state.requests) == 1
    method, path, _, payload, auth = state.requests[0]
    assert method == "POST"
    assert path == "/key/delete"
    assert auth == f"Bearer {MASTER_KEY}"
    assert payload == {"key_aliases": ["finrag--test_session"]}


def test_4xx_raises_key_not_issued_without_echo(
    fake_proxy: tuple[str, _ProxyState],
) -> None:
    url, state = fake_proxy
    state.status = 400
    state.body = {"error": f"bad {SEEDED_DNI} {MASTER_KEY} {ISSUED_KEY}"}
    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=2.0)

    with pytest.raises(KeyNotIssued) as info:
        issuer.issue(_budget())

    _assert_no_secrets(info.value)


@pytest.mark.parametrize(
    "mode",
    ["500", "invalid_json", "missing_key", "drop_after_receive", "redirect"],
)
def test_ambiguous_failures_raise_key_issue_unknown_without_echo(
    fake_proxy: tuple[str, _ProxyState],
    mode: str,
) -> None:
    url, state = fake_proxy
    if mode == "500":
        state.status = 500
        state.body = {"error": f"boom {SEEDED_DNI} {MASTER_KEY}"}
    elif mode == "invalid_json":
        state.raw_body = f"not-json {SEEDED_DNI} {ISSUED_KEY}".encode()
    elif mode == "missing_key":
        state.body = {"unexpected": f"{SEEDED_DNI}"}
    elif mode == "drop_after_receive":
        state.drop_connection = True
    elif mode == "redirect":
        state.status = 302
        state.headers = {"Location": f"{url}/redirect-target"}
        state.body = {}

    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=2.0)

    with pytest.raises(KeyIssueUnknown) as info:
        issuer.issue(_budget())

    _assert_no_secrets(info.value)
    assert len(state.requests) == 1
    assert state.redirect_target_hit is False


def test_timeout_raises_key_issue_unknown(fake_proxy: tuple[str, _ProxyState]) -> None:
    url, state = fake_proxy
    state.delay_s = 0.5
    state.body = {"key": ISSUED_KEY}
    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=0.1)

    with pytest.raises(KeyIssueUnknown) as info:
        issuer.issue(_budget())

    _assert_no_secrets(info.value)


@pytest.mark.parametrize("mode", ["401", "500", "invalid_json", "missing_keys", "drop"])
def test_alias_exists_never_answers_false_when_the_check_fails(
    fake_proxy: tuple[str, _ProxyState], mode: str
) -> None:
    url, state = fake_proxy
    if mode in ("401", "500"):
        state.status = int(mode)
        state.body = {"error": f"{SEEDED_DNI} {MASTER_KEY}"}
    elif mode == "invalid_json":
        state.raw_body = f"not-json {SEEDED_DNI}".encode()
    elif mode == "missing_keys":
        state.body = {"unexpected": SEEDED_DNI}
    else:
        state.drop_connection = True
    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=2.0)

    with pytest.raises(KeyIssueUnknown) as info:
        issuer.alias_exists("finrag--test_session")

    _assert_no_secrets(info.value)


def test_revoke_accepts_404_only_after_confirming_the_alias_is_absent(
    fake_proxy: tuple[str, _ProxyState],
) -> None:
    """LiteLLM responde 404 si el alias no existe: no hay clave que borrar."""
    url, state = fake_proxy
    state.by_path = {
        "/key/delete": (404, {"error": "No keys found"}),
        "/key/list": (200, {"keys": []}),
    }
    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=2.0)

    issuer.revoke("finrag--test_session")

    assert [request[1] for request in state.requests] == ["/key/delete", "/key/list"]


@pytest.mark.parametrize(
    "by_path",
    [
        {"/key/delete": (500, {"error": SEEDED_DNI})},
        {"/key/delete": (403, {"error": SEEDED_DNI})},
        {
            "/key/delete": (404, {"error": SEEDED_DNI}),
            "/key/list": (200, {"keys": [{"key_alias": "finrag--test_session"}]}),
        },
        {
            "/key/delete": (404, {"error": SEEDED_DNI}),
            "/key/list": (404, {"error": SEEDED_DNI}),
        },
    ],
    ids=["500", "403", "404_but_alive", "404_everywhere"],
)
def test_revoke_failures_are_reported_without_echo(
    fake_proxy: tuple[str, _ProxyState], by_path: dict[str, tuple[int, Any]]
) -> None:
    url, state = fake_proxy
    state.by_path = by_path
    issuer = LiteLlmKeyIssuer(url, MASTER_KEY, timeout_s=2.0)

    with pytest.raises(KeyIssueUnknown) as info:
        issuer.revoke("finrag--test_session")

    _assert_no_secrets(info.value)
