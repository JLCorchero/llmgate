"""Puertos del Eval Gate (`typing.Protocol`, una responsabilidad cada uno; ADR-003).

Solo importa del dominio. T4 añadirá `LlmClient`.
"""

from typing import Protocol

from llmgate.gate.domain.prompts import PromptSpec
from llmgate.gate.domain.report import Baseline


class PromptSource(Protocol):
    """Lee los prompts de la rama en revisión y de una referencia ya traída (`base_sha`)."""

    def load_head(self) -> dict[str, PromptSpec]: ...

    def load_base(self, ref: str) -> dict[str, PromptSpec]: ...


class BaselineStore(Protocol):
    """Línea base de `main`; `None` si no existe (artefacto ausente o caducado)."""

    def load(self) -> Baseline | None: ...


class PiiScanner(Protocol):
    """Devuelve los tipos de entidad PII detectados en un texto."""

    def find_pii(self, text: str) -> list[str]: ...
