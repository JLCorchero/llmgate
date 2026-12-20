"""Puertos de persistencia y emisión de claves del contexto FinOps (Fase 3 · T3a.1 / T4)."""

from datetime import datetime
from typing import Protocol

from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent
from llmgate.finops.domain.project_budget import ProjectBudget


class StoreUnavailable(Exception):
    """Fallo temporal del almacenamiento; el evento se conserva para reintentar."""


class StoreRejected(Exception):
    """El evento no es válido para el almacenamiento; se descarta sin eco."""


class KeyNotIssued(Exception):
    """El proxy rechazó la petición: es seguro que no se ha creado la clave."""


class KeyIssueUnknown(Exception):
    """Error ambiguo (red, timeout o respuesta ilegible): puede existir la clave."""


class EventStore(Protocol):
    """Puerto de escritura de eventos normalizados."""

    def save(self, event: LlmEvent | PiiEvent) -> None:
        """Persiste un evento o lanza `StoreUnavailable` / `StoreRejected`."""
        ...


class EventTracer(Protocol):
    """Puerto de emisión de trazas desde eventos LLM normalizados."""

    def emit(self, event: LlmEvent) -> None:
        """Emite una traza sin bloquear por red ni lanzar excepciones."""
        ...

    def close(self, timeout_s: float) -> None:
        """Cierra el emisor respetando el límite de tiempo sin lanzar excepciones."""
        ...


class BudgetRegistry(Protocol):
    """Puerto de registro de presupuestos de proyecto."""

    def register(self, budget: ProjectBudget, created_at: datetime) -> None:
        """Persiste o actualiza el presupuesto del alias indicado."""
        ...


class KeyIssuer(Protocol):
    """Puerto de gestión de claves virtuales en el proxy LiteLLM."""

    def alias_exists(self, alias: str) -> bool:
        """Indica si ya existe una clave activa con el alias exacto."""
        ...

    def issue(self, budget: ProjectBudget) -> str:
        """Emite una clave virtual para el presupuesto y devuelve su secreto."""
        ...

    def revoke(self, alias: str) -> None:
        """Revoca la clave asociada al alias exacto."""
        ...
