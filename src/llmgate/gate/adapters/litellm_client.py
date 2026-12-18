"""Adaptador HTTP (stdlib `urllib`) para el proxy OpenAI-compatible de LiteLLM."""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from typing import Any

from llmgate.gate.domain.outcome import LlmOutcome, LlmRequest, classify


class ProxyLlmClient:
    """Cliente síncrono sobre `/v1/chat/completions` que clasifica cada respuesta con `classify`."""

    def __init__(self, base_url: str, api_key: str, timeout_s: float = 30.0) -> None:
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("base_url debe usar http:// o https://")
        if timeout_s <= 0:
            raise ValueError("timeout_s debe ser positivo")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout_s = timeout_s

    def __repr__(self) -> str:
        return f"ProxyLlmClient(base_url={self._base_url!r}, timeout_s={self._timeout_s!r})"

    def complete(self, request: LlmRequest) -> LlmOutcome:
        """Envía la petición al proxy sin reintentos y devuelve su `LlmOutcome`."""
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        if request.output_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": request.schema_name,
                    "strict": True,
                    "schema": request.output_schema,
                },
            }

        req = urllib.request.Request(  # noqa: S310 - esquema validado en __init__
            f"{self._base_url}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout_s) as resp:  # noqa: S310
                body = resp.read()
                return classify(resp.status, body, dict(resp.headers.items()))
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read()
                headers = dict(exc.headers.items()) if exc.headers is not None else {}
                return classify(exc.code, body, headers)
            finally:
                exc.close()
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
            return classify(None, b"", {}, timed_out=True)
