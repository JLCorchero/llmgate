"""Implementaciones en memoria para tests del contexto FinOps (Fase 3 · T3a.1 / T4)."""

from collections import deque
from datetime import datetime

from llmgate.finops.domain.event import LlmEvent
from llmgate.finops.domain.pii_event import PiiEvent
from llmgate.finops.domain.project_budget import ProjectBudget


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


class FakeEventTracer:
    """Trazador en memoria con fallo programable y traza de llamadas."""

    def __init__(
        self,
        *,
        emit_error: Exception | None = None,
        close_error: Exception | None = None,
        calls: list[str] | None = None,
    ) -> None:
        self.events: list[LlmEvent] = []
        self.closed_timeouts: list[float] = []
        self._emit_error = emit_error
        self._close_error = close_error
        self.calls: list[str] = calls if calls is not None else []

    def emit(self, event: LlmEvent) -> None:
        """Registra el evento o lanza el error programado."""
        self.calls.append("emit")
        if self._emit_error is not None:
            raise self._emit_error
        self.events.append(event)

    def close(self, timeout_s: float) -> None:
        """Anota el cierre con su tiempo límite o lanza el error programado."""
        self.calls.append("close")
        self.closed_timeouts.append(timeout_s)
        if self._close_error is not None:
            raise self._close_error


class InMemoryBudgetRegistry:
    """Registro de presupuestos en memoria con traza de llamadas y fallo programable."""

    def __init__(
        self,
        *,
        error: Exception | None = None,
        calls: list[str] | None = None,
    ) -> None:
        self.entries: dict[str, tuple[ProjectBudget, datetime]] = {}
        self._error = error
        self.calls: list[str] = calls if calls is not None else []

    def register(self, budget: ProjectBudget, created_at: datetime) -> None:
        """Registra o actualiza el presupuesto del alias o lanza el fallo programado."""
        self.calls.append("register")
        if self._error is not None:
            raise self._error
        self.entries[budget.key_alias] = (budget, created_at)


class FakeKeyIssuer:
    """Emisor de claves en memoria con fallos programables y traza de llamadas."""

    def __init__(
        self,
        *,
        existing_aliases: set[str] | None = None,
        issued_key: str = "sk-fake-project-key",
        issue_error: Exception | None = None,
        revoke_error: Exception | None = None,
        alias_exists_error: Exception | None = None,
        calls: list[str] | None = None,
    ) -> None:
        self.existing_aliases: set[str] = set(existing_aliases or ())
        self.issued_key = issued_key
        self._issue_error = issue_error
        self._revoke_error = revoke_error
        self._alias_exists_error = alias_exists_error
        self.revoked_aliases: list[str] = []
        self.issued_budgets: list[ProjectBudget] = []
        self.calls: list[str] = calls if calls is not None else []

    def alias_exists(self, alias: str) -> bool:
        """Indica si el alias está marcado como existente."""
        self.calls.append("alias_exists")
        if self._alias_exists_error is not None:
            raise self._alias_exists_error
        return alias in self.existing_aliases

    def issue(self, budget: ProjectBudget) -> str:
        """Devuelve la clave configurada o lanza el error programado."""
        self.calls.append("issue")
        if self._issue_error is not None:
            raise self._issue_error
        self.issued_budgets.append(budget)
        self.existing_aliases.add(budget.key_alias)
        return self.issued_key

    def revoke(self, alias: str) -> None:
        """Anota la revocación o lanza el error programado."""
        self.calls.append("revoke")
        if self._revoke_error is not None:
            raise self._revoke_error
        self.revoked_aliases.append(alias)
        self.existing_aliases.discard(alias)
