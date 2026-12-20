"""Implementaciones en memoria para tests del contexto FinOps (Fase 3 · T3a.1)."""

from collections import deque

from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent


class InMemoryEventStore:
    """Almacén en memoria con cola de fallos programables."""

    def __init__(self, failures: list[Exception | None] | None = None) -> None:
        self.events: list[LlmEvent | PiiEvent] = []
        self._failures: deque[Exception | None] = deque(failures or ())

    def enqueue_failure(self, error: Exception | None) -> None:
        """Programa un fallo (o `None` para éxito) en la siguiente llamada a `save`."""
        self._failures.append(error)

    def save(self, event: LlmEvent | PiiEvent) -> None:
        """Guarda el evento o lanza el siguiente fallo programado."""
        if self._failures:
            error = self._failures.popleft()
            if error is not None:
                raise error
        self.events.append(event)
