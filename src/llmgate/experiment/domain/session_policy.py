"""Política estricta de la sesión real de prueba (`policies/session.yaml`, Fase 3 · T8d)."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from llmgate.gate.domain.canary import CanarySuite


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _require_non_blank(value: str, field_name: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} no puede estar vacío")
    return stripped


class SessionTrafficProject(_Strict):
    """Proyecto y casos que se envían una sola vez durante la sesión."""

    project: str
    max_budget_usd: Decimal = Field(gt=0)
    case_ids: list[str] = Field(min_length=1)

    @field_validator("project")
    @classmethod
    def _validate_project(cls, value: str) -> str:
        return _require_non_blank(value, "project")

    @field_validator("case_ids")
    @classmethod
    def _validate_case_ids(cls, values: list[str]) -> list[str]:
        cleaned = [_require_non_blank(cid, "case_id") for cid in values]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("case_ids contiene identificadores repetidos")
        return cleaned


class SessionBudgetCut(_Strict):
    """Configuración de la clave dedicada al corte real de presupuesto."""

    project: str
    max_budget_usd: Decimal = Field(gt=0)
    case_id: str
    max_calls: int = Field(ge=1)

    @field_validator("project")
    @classmethod
    def _validate_project(cls, value: str) -> str:
        return _require_non_blank(value, "project")

    @field_validator("case_id")
    @classmethod
    def _validate_case_id(cls, value: str) -> str:
        return _require_non_blank(value, "case_id")


class SessionPolicy(_Strict):
    """Modelo estricto de `policies/session.yaml`."""

    version: int = Field(ge=1)
    model: str
    temperature: float
    client_timeout_s: float = Field(gt=0)
    max_total_usd: Decimal = Field(gt=0)
    traffic: list[SessionTrafficProject] = Field(min_length=1)
    budget_cut: SessionBudgetCut

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        return _require_non_blank(value, "model")

    @model_validator(mode="after")
    def _validate_constraints(self) -> SessionPolicy:
        seen_projects: set[str] = set()
        for entry in self.traffic:
            if entry.project in seen_projects:
                raise ValueError("traffic contiene proyectos repetidos")
            seen_projects.add(entry.project)
        if self.budget_cut.project in seen_projects:
            raise ValueError("budget_cut.project no puede repetirse en traffic")

        total_caps = (
            sum((entry.max_budget_usd for entry in self.traffic), Decimal("0"))
            + self.budget_cut.max_budget_usd
        )
        if total_caps > self.max_total_usd:
            raise ValueError("la suma de topes supera max_total_usd")
        return self

    def validate_cases(self, suite: CanarySuite) -> None:
        """Comprueba que todos los casos referenciados existan en la suite."""
        known = {case.id for case in suite.cases}
        referenced = [cid for entry in self.traffic for cid in entry.case_ids]
        referenced.append(self.budget_cut.case_id)
        if any(cid not in known for cid in referenced):
            raise ValueError("unknown_case")
