"""Implementaciones en memoria de los puertos, para tests (sin E/S ni red)."""

from collections.abc import Mapping

from llmgate.gate.domain.prompts import PromptSpec
from llmgate.gate.domain.report import Baseline


class FakePromptSource:
    """Snapshots en memoria: `bases` se indexa por referencia."""

    def __init__(
        self,
        head: Mapping[str, PromptSpec],
        bases: Mapping[str, Mapping[str, PromptSpec]],
    ) -> None:
        self._head = dict(head)
        self._bases = {ref: dict(snapshot) for ref, snapshot in bases.items()}

    def load_head(self) -> dict[str, PromptSpec]:
        return dict(self._head)

    def load_base(self, ref: str) -> dict[str, PromptSpec]:
        if ref not in self._bases:
            raise ValueError(f"ref no existe: {ref}")
        return dict(self._bases[ref])


class FakeBaselineStore:
    """Devuelve siempre el valor programado (`None` simula línea base ausente)."""

    def __init__(self, value: Baseline | None) -> None:
        self._value = value

    def load(self) -> Baseline | None:
        return self._value


class FakePiiScanner:
    """Tipos de entidad programados por texto; cualquier otro texto no tiene PII."""

    def __init__(self, entities_by_text: Mapping[str, list[str]] | None = None) -> None:
        self._entities = {text: list(types) for text, types in (entities_by_text or {}).items()}

    def find_pii(self, text: str) -> list[str]:
        return list(self._entities.get(text, []))
