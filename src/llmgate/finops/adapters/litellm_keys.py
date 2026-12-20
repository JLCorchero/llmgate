"""Adaptador HTTP (stdlib) para claves virtuales en LiteLLM Proxy (Fase 3 · T4).

Stub mínimo para la Entrega 1 (rojo).
"""

from llmgate.finops.domain.project_budget import ProjectBudget


class LiteLlmKeyIssuer:
    """Stub mínimo: devuelve valores fijos para fallar por aserción en rojo."""

    def __init__(self, base_url: str, master_key: str, *, timeout_s: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._master_key = master_key
        self._timeout_s = timeout_s

    def alias_exists(self, alias: str) -> bool:
        """Stub mínimo."""
        del alias
        return False

    def issue(self, budget: ProjectBudget) -> str:
        """Stub mínimo."""
        del budget
        return ""

    def revoke(self, alias: str) -> None:
        """Stub mínimo."""
        del alias
