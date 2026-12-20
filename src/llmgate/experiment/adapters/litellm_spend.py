"""Lector HTTP del gasto de una clave virtual en LiteLLM Proxy."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from typing import Any

from llmgate.experiment.ports import KeySpendError


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Evita seguir redirecciones HTTP para no reenviar la clave maestra."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        del req, fp, code, msg, headers, newurl
        return None


_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _parse_spend_decimal(raw: object) -> Decimal:
    if isinstance(raw, bool) or raw is None:
        raise KeySpendError("invalid_spend")
    if isinstance(raw, Decimal):
        value = raw
    elif isinstance(raw, int):
        value = Decimal(raw)
    elif isinstance(raw, str):
        try:
            value = Decimal(raw)
        except InvalidOperation:
            raise KeySpendError("invalid_spend") from None
    else:
        raise KeySpendError("invalid_spend")
    if not value.is_finite() or value < 0:
        raise KeySpendError("invalid_spend")
    return value


class LiteLlmKeySpendReader:
    """Consulta `/key/list` para leer `spend` de un alias de clave virtual."""

    def __init__(self, base_url: str, master_key: str, *, timeout_s: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._master_key = master_key
        self._timeout_s = timeout_s

    def fetch_spend_usd(self, key_alias: str) -> Decimal:
        """Devuelve `spend` exacto en `Decimal` sin pasar por `float` ni seguir redirecciones."""
        query = urllib.parse.urlencode({"key_alias": key_alias, "return_full_object": "true"})
        url = f"{self._base_url}/key/list?{query}"
        if not url.startswith(("http://", "https://")):
            raise KeySpendError("proxy_invalid_url")
        req = urllib.request.Request(  # noqa: S310
            url,
            headers={"Authorization": f"Bearer {self._master_key}"},
            method="GET",
        )
        try:
            with _OPENER.open(req, timeout=self._timeout_s) as resp:
                raw = resp.read().decode("utf-8")
                status = int(resp.status)
        except urllib.error.HTTPError as exc:
            exc.read()
            raise KeySpendError("proxy_http_error") from None
        except Exception:
            raise KeySpendError("proxy_unreachable") from None

        if status != 200:
            raise KeySpendError("proxy_http_error")

        try:
            parsed = json.loads(raw, parse_float=Decimal, parse_int=Decimal)
        except (ValueError, json.JSONDecodeError):
            raise KeySpendError("proxy_invalid_response") from None

        if not isinstance(parsed, dict):
            raise KeySpendError("proxy_invalid_response")
        keys = parsed.get("keys")
        if not isinstance(keys, list):
            raise KeySpendError("proxy_invalid_response")

        for item in keys:
            if isinstance(item, dict) and item.get("key_alias") == key_alias:
                if "spend" not in item:
                    raise KeySpendError("missing_spend")
                return _parse_spend_decimal(item["spend"])
        raise KeySpendError("alias_not_found")
