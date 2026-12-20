"""Puertos del experimento de ahorro (`typing.Protocol`, ADR-003)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from llmgate.readmodels.domain.views import ErrorCategory

EXPERIMENT_PROJECT = "llmgate"
EXPERIMENT_PROVENANCE = "experiment"
EXPERIMENT_KEY_ALIAS = f"{EXPERIMENT_PROJECT}--{EXPERIMENT_PROVENANCE}"


class EventReadError(Exception):
    """Error controlado al leer eventos de `llm_events`."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class KeySpendError(Exception):
    """Error controlado al leer el gasto de una clave virtual en LiteLLM."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ExperimentEvent:
    """Proyección mínima de una fila de `llm_events` para conciliar el experimento."""

    model_requested: str
    model_served: str | None
    cost_usd: Decimal | None
    error_category: ErrorCategory | None


class ExperimentEventReader(Protocol):
    """Lee los eventos de `llm_events` de esta ejecución (proyecto llmgate, experiment)."""

    def fetch_events(self, since: datetime) -> list[ExperimentEvent]: ...


class KeySpendReader(Protocol):
    """Lee el gasto total registrado por LiteLLM para un alias de clave virtual."""

    def fetch_spend_usd(self, key_alias: str) -> Decimal: ...
