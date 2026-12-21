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
SESSION_PROVENANCE = "test_session"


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


@dataclass(frozen=True)
class SessionEvent:
    """Proyección mínima de `llm_events` para comprobar la sesión de prueba."""

    project: str
    provenance: str | None
    origin: str
    model_requested: str
    model_served: str | None
    status: str
    cost_usd: Decimal | None
    error_category: ErrorCategory | None


@dataclass(frozen=True)
class SessionPiiEvent:
    """Proyección mínima de `pii_events`: nunca incluye `value_hashes`."""

    action: str
    entity_counts: dict[str, int]


class SessionEventReader(Protocol):
    """Lee los eventos de `llm_events` de un proyecto y procedencia desde `since`."""

    def fetch_events(
        self, project: str, provenance: str, since: datetime
    ) -> list[SessionEvent]: ...


class SessionPiiReader(Protocol):
    """Lee los eventos de `pii_events` de un proyecto y procedencia desde `since`."""

    def fetch_pii_events(
        self, project: str, provenance: str, since: datetime
    ) -> list[SessionPiiEvent]: ...
