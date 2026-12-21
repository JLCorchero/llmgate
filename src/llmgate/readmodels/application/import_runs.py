"""Validación e importación pura de ejecuciones en `eval_runs` (Fase 3 · T9)."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from llmgate.readmodels.domain.views import ExperimentResult, Origin

_COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_Verdict = Literal["PASS", "FAIL", "INCONCLUSIVE"]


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


def _parse_cost(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, float, str)):
        raise ValueError("invalid_cost")
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        raise ValueError("invalid_cost") from None
    if not parsed.is_finite() or parsed < 0:
        raise ValueError("invalid_cost")
    return parsed


def _parse_utc(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("invalid_timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("invalid_timestamp")
    return parsed.astimezone(UTC)


class _ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    run_id: int = Field(gt=0)
    report_created_at: datetime
    commit_actual: str
    model: list[str] = Field(min_length=1)
    origin: Origin
    verdict: _Verdict
    passed: int = Field(ge=0)
    charged_usd: Decimal | None = None

    @field_validator("report_created_at", mode="before")
    @classmethod
    def _validate_created_at(cls, value: object) -> datetime:
        return _parse_utc(value)

    @field_validator("commit_actual")
    @classmethod
    def _validate_commit(cls, value: str) -> str:
        if not _COMMIT_SHA_RE.match(value):
            raise ValueError("invalid_commit")
        return value

    @field_validator("model")
    @classmethod
    def _validate_models(cls, value: list[str]) -> list[str]:
        if not all(value):
            raise ValueError("invalid_model")
        return value

    @field_validator("charged_usd", mode="before")
    @classmethod
    def _validate_cost(cls, value: object) -> Decimal | None:
        return _parse_cost(value)


class _CanaryResult(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    passed: bool


class _CanaryPayload(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    results: list[_CanaryResult]
    charged_usd: Decimal | None = None

    @field_validator("charged_usd", mode="before")
    @classmethod
    def _validate_cost(cls, value: object) -> Decimal | None:
        return _parse_cost(value)


class _EvalGateReport(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    verdict: _Verdict
    canary: _CanaryPayload


def build_eval_gate_row(
    entry: Mapping[str, object],
    report: Mapping[str, object],
    *,
    computed_sha256: str,
) -> ImportRunRow:
    """Valida y construye una fila del Eval Gate: huella, formato y cruce con manifiesto."""
    expected_sha = entry.get("sha256")
    if not isinstance(expected_sha, str) or expected_sha != computed_sha256:
        raise ImportRunsError("sha_mismatch")

    try:
        manifest = _ManifestEntry.model_validate(entry)
        parsed_report = _EvalGateReport.model_validate(report)
    except ValidationError:
        raise ImportRunsError("invalid_report") from None

    cases_total = len(parsed_report.canary.results)
    cases_passed = sum(1 for item in parsed_report.canary.results if item.passed)
    if (
        parsed_report.verdict != manifest.verdict
        or cases_passed != manifest.passed
        or parsed_report.canary.charged_usd != manifest.charged_usd
    ):
        raise ImportRunsError("manifest_mismatch")

    return ImportRunRow(
        origin=manifest.origin,
        provenance="eval_gate",
        occurred_at=manifest.report_created_at,
        kind="eval_gate",
        run_number=manifest.run_id,
        verdict=manifest.verdict,
        models=tuple(manifest.model),
        commit_sha=manifest.commit_actual,
        cases_passed=cases_passed,
        cases_total=cases_total,
        cost_usd=parsed_report.canary.charged_usd,
        report_sha256=computed_sha256,
        experiment=None,
    )


def build_experiment_row(
    report: Mapping[str, object],
    *,
    computed_sha256: str,
) -> ImportRunRow:
    """Valida y construye una fila del experimento a partir de `report['result']`."""
    raw_result = report.get("result")
    if not isinstance(raw_result, Mapping):
        raise ImportRunsError("invalid_experiment")
    try:
        result = ExperimentResult.model_validate(raw_result)
    except ValidationError:
        raise ImportRunsError("invalid_experiment") from None

    run_number = int(result.occurred_at.timestamp())
    if run_number <= 0:
        raise ImportRunsError("invalid_experiment")

    small_cost = result.small.known_cost_usd
    ref_cost = result.reference.known_cost_usd
    total_cost = None if (small_cost is None or ref_cost is None) else small_cost + ref_cost

    return ImportRunRow(
        origin=result.origin,
        provenance="experiment",
        occurred_at=result.occurred_at,
        kind="experiment",
        run_number=run_number,
        verdict=result.verdict,
        models=(result.small.model, result.reference.model),
        commit_sha=result.commit_sha,
        cases_passed=result.small.cases_passed,
        cases_total=result.small.cases_total,
        cost_usd=total_cost,
        report_sha256=computed_sha256,
        experiment=result,
    )


def import_eval_runs(rows: Sequence[ImportRunRow], writer: EvalRunWriter) -> ImportSummary:
    """Rechaza duplicados dentro del mismo lote y delega la escritura transaccional."""
    seen: set[tuple[str, int]] = set()
    for row in rows:
        key = (row.kind, row.run_number)
        if key in seen:
            raise ImportRunsError("duplicate_run")
        seen.add(key)
    return writer.save_batch(rows)
