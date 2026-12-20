"""Almacén de lectura en memoria para tests."""

from collections.abc import Sequence
from dataclasses import dataclass, field

from llmgate.readmodels.domain.records import BudgetRecord, EvalRunRecord, LlmRecord, PiiRecord


@dataclass
class InMemoryReadStore:
    """Devuelve las filas dadas, o lanza `failure` si se define."""

    llm: Sequence[LlmRecord] = ()
    budget: Sequence[BudgetRecord] = ()
    runs: Sequence[EvalRunRecord] = ()
    pii: Sequence[PiiRecord] = ()
    failure: Exception | None = field(default=None)

    def _rows[T](self, rows: Sequence[T]) -> Sequence[T]:
        if self.failure is not None:
            raise self.failure
        return list(rows)

    def llm_events(self) -> Sequence[LlmRecord]:
        return self._rows(self.llm)

    def budgets(self) -> Sequence[BudgetRecord]:
        return self._rows(self.budget)

    def eval_runs(self) -> Sequence[EvalRunRecord]:
        return self._rows(self.runs)

    def pii_events(self) -> Sequence[PiiRecord]:
        return self._rows(self.pii)
