"""Lector HTTP del gasto de una clave virtual en LiteLLM Proxy (stub Entrega 1)."""

from __future__ import annotations

from decimal import Decimal


class LiteLlmKeySpendReader:
    """Consulta `/key/list` para leer `spend` de un alias de clave virtual."""

    def __init__(self, base_url: str, master_key: str, *, timeout_s: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._master_key = master_key
        self._timeout_s = timeout_s

    def fetch_spend_usd(self, key_alias: str) -> Decimal:
        """Stub: devuelve 0."""
        del key_alias
        return Decimal("0")
