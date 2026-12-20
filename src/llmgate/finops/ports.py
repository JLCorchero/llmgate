"""Puertos de persistencia del contexto FinOps (Fase 3 · T3a.1)."""

from typing import Protocol

from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent


class StoreUnavailable(Exception):
    """Fallo temporal del almacenamiento; el evento se conserva para reintentar."""


class StoreRejected(Exception):
    """El evento no es válido para el almacenamiento; se descarta sin eco."""


class EventStore(Protocol):
    """Puerto de escritura de eventos normalizados."""

    def save(self, event: LlmEvent | PiiEvent) -> None:
        """Persiste un evento o lanza `StoreUnavailable` / `StoreRejected`."""
        ...
