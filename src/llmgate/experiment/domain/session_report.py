"""Informe determinista de la sesión real de prueba (Fase 3 · T8d)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from llmgate.readmodels.domain.views import Origin, Usd

SessionCheck = Literal[
    "traffic_failed",
    "pii_not_masked",
    "events_mismatch",
    "cost_mismatch",
    "budget_not_cut",
    "budget_exceeded",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SessionProjectSummary(_Strict):
    """Resumen por proyecto sin textos, datos personales, claves, alias ni hashes."""

    project: str
    calls: int
    responses: int
    budget_rejections: int
    cost_usd: Usd | None
    masked_entities: dict[str, int]

    @field_validator("masked_entities")
    @classmethod
    def _sort_masked_entities(cls, value: dict[str, int]) -> dict[str, int]:
        return {key: value[key] for key in sorted(value)}


class SessionReport(_Strict):
    """Informe JSON determinista de la sesión de prueba."""

    occurred_at: datetime
    commit_sha: str
    origin: Origin
    provenance: Literal["test_session"]
    model: str
    projects: list[SessionProjectSummary]
    failed_checks: list[SessionCheck]


def to_deterministic_session_json(report: SessionReport) -> str:
    """Serializa el informe de forma determinista sin exponer textos libres."""
    return report.model_dump_json(indent=2) + "\n"
