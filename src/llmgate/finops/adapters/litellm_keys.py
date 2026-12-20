"""Adaptador HTTP (stdlib) para claves virtuales en LiteLLM Proxy (Fase 3 · T4)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.finops.ports import KeyIssueUnknown, KeyNotIssued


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


class LiteLlmKeyIssuer:
    """Gestiona claves virtuales contra LiteLLM Proxy sin seguir redirecciones."""

    def __init__(self, base_url: str, master_key: str, *, timeout_s: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._master_key = master_key
        self._timeout_s = timeout_s

    def _request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        url = f"{self._base_url}{path}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(query)}"
        if not url.startswith(("http://", "https://")):
            raise KeyIssueUnknown("proxy_invalid_url")
        headers = {"Authorization": f"Bearer {self._master_key}"}
        data: bytes | None = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)  # noqa: S310
        try:
            with _OPENER.open(req, timeout=self._timeout_s) as resp:
                raw = resp.read().decode("utf-8")
                status = int(resp.status)
        except urllib.error.HTTPError as exc:
            exc.read()
            return int(exc.code), None
        except Exception:
            raise KeyIssueUnknown("proxy_unreachable") from None
        try:
            parsed = json.loads(raw) if raw else {}
        except (ValueError, json.JSONDecodeError):
            raise KeyIssueUnknown("proxy_invalid_response") from None
        return status, parsed

    def alias_exists(self, alias: str) -> bool:
        """Comprueba si existe exactamente `alias`; lanza `KeyIssueUnknown` si falla."""
        status, parsed = self._request(
            "GET",
            "/key/list",
            query={"key_alias": alias, "return_full_object": "true"},
        )
        if status != 200 or not isinstance(parsed, dict):
            raise KeyIssueUnknown("alias_check_failed")
        keys = parsed.get("keys")
        if not isinstance(keys, list):
            raise KeyIssueUnknown("alias_check_failed")
        return any(isinstance(item, dict) and item.get("key_alias") == alias for item in keys)

    def issue(self, budget: ProjectBudget) -> str:
        """Emite una clave virtual en `/key/generate`."""
        payload: dict[str, Any] = {
            "key_alias": budget.key_alias,
            "models": list(budget.models),
            "max_budget": float(budget.max_budget_usd),
        }
        if budget.period != "total":
            payload["budget_duration"] = budget.period
        status, parsed = self._request("POST", "/key/generate", payload=payload)
        if 400 <= status < 500:
            raise KeyNotIssued("key_not_issued")
        if status != 200 or not isinstance(parsed, dict):
            raise KeyIssueUnknown("key_issue_unknown")
        key = parsed.get("key")
        if not isinstance(key, str) or not key:
            raise KeyIssueUnknown("key_issue_unknown")
        return key

    def revoke(self, alias: str) -> None:
        """Revoca una clave por alias; acepta 404 solo si `alias_exists` confirma ausencia."""
        status, _ = self._request("POST", "/key/delete", payload={"key_aliases": [alias]})
        if status == 200:
            return
        if status == 404 and not self.alias_exists(alias):
            return
        raise KeyIssueUnknown("key_revoke_failed")
