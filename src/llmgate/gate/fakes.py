"""Implementaciones en memoria de los puertos, para tests (sin E/S ni red)."""

from collections.abc import Mapping, Sequence

from llmgate.gate.domain.outcome import LlmOutcome, LlmRequest
from llmgate.gate.domain.prompts import PromptSpec
from llmgate.gate.domain.report import Baseline
from llmgate.gate.ports import AdversarialResult, PiiEvalResult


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


class FakeLlmClient:
    """Cliente LLM en memoria: devuelve resultados programados en orden y registra peticiones."""

    def __init__(self, script: Sequence[LlmOutcome]) -> None:
        self._script = list(script)
        self._index = 0
        self.requests: list[LlmRequest] = []

    def complete(self, request: LlmRequest) -> LlmOutcome:
        self.requests.append(request)
        if self._index >= len(self._script):
            raise AssertionError("FakeLlmClient sin más respuestas programadas")
        outcome = self._script[self._index]
        self._index += 1
        return outcome


class FakePiiEvaluator:
    """Evaluador PII en memoria para tests."""

    def __init__(
        self,
        split_results: Mapping[str, PiiEvalResult] | None = None,
        adversarial_result: AdversarialResult | None = None,
    ) -> None:
        self._split_results = dict(split_results) if split_results is not None else {}
        self._adversarial_result = adversarial_result or AdversarialResult(
            false_friend_fp=0, variant_recall={}
        )

    def evaluate_split(self, split: str) -> PiiEvalResult:
        if split in self._split_results:
            return self._split_results[split]
        return PiiEvalResult(passed=True, failures=[], metrics={})

    def evaluate_adversarial(self) -> AdversarialResult:
        return self._adversarial_result
