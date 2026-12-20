"""Atribución de eventos FinOps: proyecto, procedencia y origen (dominio puro, Fase 3 · T2).

STUB de la Entrega 1: los tipos y constantes son definitivos; las funciones devuelven
valores del tipo correcto pero equivocados a propósito, para que los tests fallen por aserción.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

PROJECTS: frozenset[str] = frozenset({"finrag", "campaignpilot", "llmgate"})
PROVENANCES: frozenset[str] = frozenset({"eval_gate", "experiment", "test_session", "smoke"})
UNASSIGNED = "unassigned"
MOCK_LLM_HOST = "mock-llm"

Origin = Literal["real", "simulated"]


@dataclass(frozen=True)
class Attribution:
    """Proyecto y procedencia de un evento; nunca contiene el alias recibido."""

    project: str
    provenance: str | None


def attribute(key_alias: object) -> Attribution:
    """Deduce proyecto y procedencia del alias de la clave virtual (STUB)."""
    return Attribution(project="llmgate", provenance="smoke")


def origin_for_host(host: str | None) -> Origin:
    """`simulated` solo para `mock-llm` exacto; otro host o nulo es `real` (STUB)."""
    return "simulated"


class ModelCatalog:
    """Catálogo de modelos configurado (no viene de la petición) (STUB)."""

    def __init__(self, origins: Mapping[str, Origin]) -> None:
        self._origins = dict(origins)

    def origin_of(self, model: object) -> Origin:
        """Origen del modelo configurado; si no lo está (STUB)."""
        return "simulated"

    def safe_name(self, model: object) -> str:
        """Nombre del modelo si está configurado; si no, `unknown` (STUB)."""
        return str(model or "")
