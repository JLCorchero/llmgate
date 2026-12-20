"""Cola acotada y drenado no bloqueante de eventos FinOps (Fase 3 · T3a.1).

Stub mínimo para Entrega 1 (ROJO): descarta sin encolar ni guardar.
"""

from collections.abc import Callable

from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent
from llmgate.finops.ports import EventStore

DEFAULT_CAPACITY = 1_000


class EventRecorder:
    """Stub de grabador de eventos con cola acotada en memoria."""

    def __init__(self, store: EventStore, capacity: int = DEFAULT_CAPACITY) -> None:
        self._store = store
        self._capacity = capacity
        self.lost_count = 0

    def submit(self, event: LlmEvent | PiiEvent) -> bool:
        """Encola un evento sin bloquear ni lanzar excepciones."""
        del event
        return False

    def drain(self, max_events: int = 100) -> int:
        """Vacía hasta `max_events` eventos en orden."""
        del max_events
        return 0

    def close(self, deadline_s: float, clock: Callable[[], float]) -> int:
        """Vacía la cola hasta agotar `deadline_s` según el reloj monótono inyectado."""
        del deadline_s, clock
        return 0
