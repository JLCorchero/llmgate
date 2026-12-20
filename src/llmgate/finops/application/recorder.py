"""Cola acotada y drenado no bloqueante de eventos FinOps (Fase 3 · T3a.1)."""

import threading
from collections import deque
from collections.abc import Callable

from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent
from llmgate.finops.ports import EventStore, StoreUnavailable

DEFAULT_CAPACITY = 1_000


class EventRecorder:
    """Grabador de eventos con cola acotada en memoria y escritura fuera del lock."""

    def __init__(self, store: EventStore, capacity: int = DEFAULT_CAPACITY) -> None:
        self._store = store
        self._capacity = capacity
        self._queue: deque[LlmEvent | PiiEvent] = deque()
        self._lock = threading.Lock()
        self._drain_lock = threading.Lock()
        self._closed = False
        self.lost_count = 0

    def submit(self, event: LlmEvent | PiiEvent) -> bool:
        """Encola un evento sin esperar a la base ni lanzar excepciones."""
        with self._lock:
            if self._closed or len(self._queue) >= self._capacity:
                self.lost_count += 1
                return False
            self._queue.append(event)
            return True

    def drain(self, max_events: int = 100) -> int:
        """Vacía hasta `max_events` eventos en orden.

        Si ya hay otro drenado en marcha, devuelve 0 sin esperar.
        """
        if not self._drain_lock.acquire(blocking=False):
            return 0
        try:
            with self._lock:
                # Limita al lote presente al iniciar para evitar inanición con productores activos.
                limit = min(len(self._queue), max_events)
            saved = 0
            processed = 0
            while processed < limit:
                with self._lock:
                    if not self._queue:
                        break
                    event = self._queue.popleft()
                processed += 1
                outcome = self._save_one(event)
                if outcome == "unavailable":
                    with self._lock:
                        self._queue.appendleft(event)
                    break
                if outcome == "saved":
                    saved += 1
            return saved
        finally:
            self._drain_lock.release()

    def close(self, deadline_s: float, clock: Callable[[], float]) -> int:
        """Cierra la admisión y vacía la cola hasta `deadline_s` o `StoreUnavailable`."""
        with self._lock:
            self._closed = True
        with self._drain_lock:
            start = clock()
            saved = 0
            while clock() - start < deadline_s:
                with self._lock:
                    if not self._queue:
                        break
                    event = self._queue.popleft()
                outcome = self._save_one(event)
                if outcome == "unavailable":
                    with self._lock:
                        self._queue.appendleft(event)
                    break
                if outcome == "saved":
                    saved += 1
            with self._lock:
                self.lost_count += len(self._queue)
                self._queue.clear()
            return saved

    def _save_one(self, event: LlmEvent | PiiEvent) -> str:
        try:
            self._store.save(event)
        except StoreUnavailable:
            return "unavailable"
        except Exception:
            # Los eventos rechazados o fallos inesperados se descartan para no bloquear la cola.
            with self._lock:
                self.lost_count += 1
            return "dropped"
        return "saved"
