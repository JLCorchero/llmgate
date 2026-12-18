"""Puertos del Eval Gate (`typing.Protocol`, una responsabilidad cada uno; ADR-003).

Solo importa del dominio.
"""

from dataclasses import dataclass
from typing import Protocol

from llmgate.gate.domain.outcome import LlmOutcome, LlmRequest
from llmgate.gate.domain.prompts import PromptSpec
from llmgate.gate.domain.report import Baseline


@dataclass(frozen=True)
class PiiEvalResult:
    """Resultado de evaluar un split PII."""

    passed: bool
    failures: list[str]
    metrics: dict[str, float]


@dataclass(frozen=True)
class AdversarialResult:
    """Resultado de evaluar el conjunto adversarial PII."""

    false_friend_fp: int
    variant_recall: dict[str, float]


class PiiEvaluator(Protocol):
    """Evalúa el motor PII sobre un split del dataset y sobre el conjunto adversarial."""

    def evaluate_split(self, split: str) -> PiiEvalResult: ...

    def evaluate_adversarial(self) -> AdversarialResult: ...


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


class LlmClient(Protocol):
    """Envía una petición de chat al proxy LLM y devuelve un resultado clasificado."""

    def complete(self, request: LlmRequest) -> LlmOutcome: ...
