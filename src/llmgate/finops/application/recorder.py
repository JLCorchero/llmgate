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
        self._settled = False
        self._in_flight = False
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
            for _ in range(limit):
                outcome = self._save_next(closing=False)
                if outcome == "saved":
                    saved += 1
                elif outcome != "dropped":
                    break
            return saved
        finally:
            self._drain_lock.release()

    def close(self, deadline_s: float, clock: Callable[[], float]) -> int:
        """Cierra la admisión y vacía la cola sin esperar nunca más de `deadline_s`.

        Guarda en un hilo aparte: ni un drenado en marcha ni una base lenta alargan el cierre.
        Lo que no esté confirmado al vencer el plazo cuenta como perdido, aunque llegue después.
        """
        start = clock()
        with self._lock:
            self._closed = True
        saved = 0

        def _flush() -> None:
            nonlocal saved
            if not self._drain_lock.acquire(timeout=max(0.0, deadline_s)):
                return
            try:
                while clock() - start < deadline_s:
                    outcome = self._save_next(closing=True)
                    if outcome == "saved":
                        saved += 1
                    elif outcome != "dropped":
                        break
            finally:
                self._drain_lock.release()

        worker = threading.Thread(target=_flush, daemon=True)
        worker.start()
        worker.join(timeout=max(0.0, deadline_s))
        with self._lock:
            self._settled = True
            self.lost_count += len(self._queue) + int(self._in_flight)
            self._in_flight = False
            self._queue.clear()
            return saved

    def _save_next(self, *, closing: bool) -> str:
        """Guarda el primer evento; tras el cierre solo sigue quien está cerrando."""
        with self._lock:
            if not self._queue or (self._closed and not closing):
                return "stopped"
            event = self._queue.popleft()
            self._in_flight = True
        outcome = "saved"
        try:
            self._store.save(event)
        except StoreUnavailable:
            outcome = "unavailable"
        except Exception:
            # Los eventos rechazados o fallos inesperados se descartan para no bloquear la cola.
            outcome = "dropped"
        with self._lock:
            if self._settled:
                # El cierre venció y ya lo contó como perdido.
                return "stopped"
            self._in_flight = False
            if outcome == "unavailable":
                self._queue.appendleft(event)
            elif outcome == "dropped":
                self.lost_count += 1
        return outcome
