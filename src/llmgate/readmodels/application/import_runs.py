"""Validación e importación pura de ejecuciones en `eval_runs` (Fase 3 · T9)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from llmgate.readmodels.domain.views import ExperimentResult, Origin


class ImportRunsError(Exception):
    """Error de importación con código fijo, sin rutas, valores ni excepción original."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ImportRunRow:
    """Fila validada lista para insertarse en `eval_runs`."""

    origin: Origin
    provenance: str
    occurred_at: datetime
    kind: str
    run_number: int
    verdict: str
    models: tuple[str, ...]
    commit_sha: str
    cases_passed: int
    cases_total: int
    cost_usd: Decimal | None
    report_sha256: str
    experiment: ExperimentResult | None = None


@dataclass(frozen=True)
class ImportSummary:
    """Resultado de una importación transaccional."""

    inserted: int
    already_imported: int


class EvalRunWriter(Protocol):
    """Puerto mínimo de escritura en una sola transacción."""

    def save_batch(self, rows: Sequence[ImportRunRow]) -> ImportSummary: ...


def build_eval_gate_row(
    entry: Mapping[str, object],
    report: Mapping[str, object],
    *,
    computed_sha256: str,
) -> ImportRunRow:
    """Stub de Entrega 1 (ROJO): valida y construye una fila del Eval Gate."""
    del entry, report, computed_sha256
    raise ImportRunsError("not_implemented")


def build_experiment_row(
    report: Mapping[str, object],
    *,
    computed_sha256: str,
) -> ImportRunRow:
    """Stub de Entrega 1 (ROJO): valida y construye una fila del experimento."""
    del report, computed_sha256
    raise ImportRunsError("not_implemented")


def import_eval_runs(rows: Sequence[ImportRunRow], writer: EvalRunWriter) -> ImportSummary:
    """Stub de Entrega 1 (ROJO): delega la escritura transaccional en el puerto."""
    del rows, writer
    return ImportSummary(inserted=0, already_imported=0)
