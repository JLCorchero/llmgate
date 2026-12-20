"""Puerto de lectura. Devuelve registros; las reglas viven en los casos de uso."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from typing import Protocol, Self

from llmgate.readmodels.domain.records import BudgetRecord, EvalRunRecord, LlmRecord, PiiRecord


class ReadStoreUnavailable(Exception):
    """La base no responde. No lleva el error original."""


class ReadStore(Protocol):
    """Lectura completa de cada tabla: el volumen es el de un entorno local."""

    def snapshot(self) -> AbstractContextManager[Self]: ...

    def llm_events(self) -> Sequence[LlmRecord]: ...

    def budgets(self) -> Sequence[BudgetRecord]: ...

    def eval_runs(self) -> Sequence[EvalRunRecord]: ...

    def pii_events(self) -> Sequence[PiiRecord]: ...
