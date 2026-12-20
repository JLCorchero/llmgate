"""Caso de uso de la sesión real de prueba (Fase 3 · T8d)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from llmgate.experiment.domain.session_policy import SessionPolicy
from llmgate.experiment.domain.session_report import SessionReport
from llmgate.experiment.ports import KeySpendReader, SessionEventReader, SessionPiiReader
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.ports import BudgetRegistry, KeyIssuer
from llmgate.gate.domain.canary import CanarySuite
from llmgate.gate.domain.prompts import PromptSpec
from llmgate.gate.ports import LlmClient, PiiScanner

DEFAULT_WAIT_TIMEOUT_S = 45.0


@dataclass(frozen=True)
class SessionDeps:
    """Dependencias inyectadas para ejecutar la sesión de prueba."""

    policy: SessionPolicy
    suite: CanarySuite
    prompts: dict[str, PromptSpec]
    catalog: ModelCatalog
    key_issuer: KeyIssuer
    budget_registry: BudgetRegistry
    client_factory: Callable[[str], LlmClient]
    event_reader: SessionEventReader
    pii_reader: SessionPiiReader
    spend_reader: KeySpendReader
    scanner: PiiScanner
    commit_sha: str
    started_at: datetime
    confirm_real_spend: bool = False
    wait_timeout_s: float = DEFAULT_WAIT_TIMEOUT_S
    poll_interval_s: float = 0.25
    monotonic: Callable[[], float] | None = None
    sleep: Callable[[float], None] | None = None


@dataclass(frozen=True)
class SessionResult:
    """Resultado de ejecutar la sesión: código de salida, informe y errores fijos."""

    exit_code: int
    report: SessionReport | None
    error_code: str | None = None
    key_delete_error: str | None = None


def run_session(deps: SessionDeps) -> SessionResult:
    """Stub de Entrega 1 (rojo)."""
    del deps
    return SessionResult(exit_code=2, report=None, error_code="not_implemented")
