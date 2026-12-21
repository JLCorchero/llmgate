"""Fakes en memoria para los tests del experimento de ahorro."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal

from llmgate.experiment.ports import ExperimentEvent
from llmgate.gate.domain.outcome import LlmOutcome, LlmRequest


class FakeEventReader:
    """Devuelve secuencias sucesivas de eventos (útil para simular retraso en el volcado)."""

    def __init__(self, snapshots: list[list[ExperimentEvent]] | None = None) -> None:
        self._snapshots = list(snapshots) if snapshots is not None else [[]]
        self.calls = 0
        self.since_values: list[datetime] = []

    def fetch_events(self, since: datetime) -> list[ExperimentEvent]:
        self.since_values.append(since)
        idx = min(self.calls, len(self._snapshots) - 1)
        self.calls += 1
        return list(self._snapshots[idx])


class FakeKeySpendReader:
    """Devuelve secuencias sucesivas del gasto de la clave en LiteLLM."""

    def __init__(self, values: list[Decimal] | None = None) -> None:
        self._values = list(values) if values is not None else [Decimal("0")]
        self.calls = 0
        self.aliases: list[str] = []

    def fetch_spend_usd(self, key_alias: str) -> Decimal:
        self.aliases.append(key_alias)
        idx = min(self.calls, len(self._values) - 1)
        self.calls += 1
        return self._values[idx]


class FakeExperimentLlmClient:
    """Cliente LLM determinista con callback por petición."""

    def __init__(self, responder: Callable[[LlmRequest, int], LlmOutcome]) -> None:
        self._responder = responder
        self.requests: list[LlmRequest] = []

    def complete(self, request: LlmRequest) -> LlmOutcome:
        call_index = len(self.requests)
        self.requests.append(request)
        return self._responder(request, call_index)
