"""Atribución de eventos FinOps: proyecto, procedencia y origen (dominio puro, Fase 3 · T2).

El alias de la clave virtual se interpreta por coincidencia exacta. Cualquier otro valor queda
como `unassigned` sin devolver nunca el texto recibido.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

PROJECTS: frozenset[str] = frozenset({"finrag", "campaignpilot", "llmgate"})
PROVENANCES: frozenset[str] = frozenset({"eval_gate", "experiment", "test_session", "smoke"})
UNASSIGNED = "unassigned"
MOCK_LLM_HOST = "mock-llm"
ALIAS_SEPARATOR = "--"

Origin = Literal["real", "simulated"]


@dataclass(frozen=True)
class Attribution:
    """Proyecto y procedencia de un evento; nunca contiene el alias recibido."""

    project: str
    provenance: str | None


_UNASSIGNED = Attribution(project=UNASSIGNED, provenance=None)


def attribute(key_alias: object) -> Attribution:
    """Deduce proyecto y procedencia del alias de la clave virtual.

    Alias válidos: `<proyecto>` o `<proyecto>--<procedencia>`. Cualquier otra cosa (no textual,
    vacía, con espacios, mayúsculas, procedencia desconocida o separador repetido) da
    `unassigned` sin procedencia.
    """
    if not isinstance(key_alias, str):
        return _UNASSIGNED
    project, separator, provenance = key_alias.partition(ALIAS_SEPARATOR)
    if project not in PROJECTS:
        return _UNASSIGNED
    if not separator:
        return Attribution(project=project, provenance=None)
    if provenance not in PROVENANCES:
        return _UNASSIGNED
    return Attribution(project=project, provenance=provenance)


def origin_for_host(host: str | None) -> Origin:
    """`simulated` solo para el host `mock-llm` exacto; otro valor, también nulo, es `real`."""
    return "simulated" if host == MOCK_LLM_HOST else "real"


class ModelCatalog:
    """Catálogo de modelos configurado en el servidor; nunca se construye desde la petición."""

    def __init__(self, origins: Mapping[str, Origin]) -> None:
        self._origins = dict(origins)

    def contains(self, model: object) -> bool:
        """Indica si el modelo está configurado exactamente en el catálogo."""
        return isinstance(model, str) and model in self._origins

    def origin_of(self, model: object) -> Origin:
        """Origen del modelo configurado.

        Si no está configurado, es `simulated` solo cuando el catálogo no está vacío y todo él
        es simulado; en cualquier otro caso es `real`.
        """
        if isinstance(model, str) and model in self._origins:
            return self._origins[model]
        if self._origins and all(origin == "simulated" for origin in self._origins.values()):
            return "simulated"
        return "real"

    def safe_name(self, model: object) -> str:
        """Nombre si el modelo está configurado; si no, `unknown` (el nombre enviado es libre)."""
        if isinstance(model, str) and model in self._origins:
            return model
        return "unknown"
