"""Política estricta del experimento de ahorro cargada desde `policies/experiment.yaml`."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from llmgate.gate.domain.cost import CostConfig
from llmgate.gate.domain.policy import InputTokenEstimate

ModelRole = Literal["small", "reference"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExperimentModelSpec(_Strict):
    """Definición y precios de un modelo del experimento."""

    name: str = Field(min_length=1)
    provider_model: str = Field(min_length=1)
    input_usd_per_token: Decimal = Field(gt=0)
    output_usd_per_token: Decimal = Field(gt=0)


class ExperimentModels(_Strict):
    """Par de modelos comparados en el experimento."""

    small: ExperimentModelSpec
    reference: ExperimentModelSpec

    def get(self, role: ModelRole) -> ExperimentModelSpec:
        return self.small if role == "small" else self.reference


class ExperimentCriteria(_Strict):
    """Criterios pre-registrados de calidad, ahorro y nivel de confianza."""

    reference_min_cases: int = Field(ge=0)
    small_min_cases: int = Field(ge=0)
    small_max_case_gap: int = Field(ge=0)
    small_min_responses: int = Field(ge=0)
    min_savings_ratio: Decimal = Field(ge=0, le=1)
    confidence_level: float = Field(gt=0, lt=1)


class ExperimentRelaunch(_Strict):
    """Política de relanzamiento por repetición."""

    max_per_repetition: int = Field(ge=0)


class ExperimentBudget(_Strict):
    """Tope operativo y parámetros de estimación del peor caso."""

    max_cost_usd: Decimal = Field(gt=0)
    input_token_estimate: InputTokenEstimate
    cost_safety_factor: Decimal = Field(ge=1)
    price_drift_abort: Decimal = Field(gt=1)


class ExperimentTimeouts(_Strict):
    """Plazos de espera en segundos para el proxy y el cliente."""

    proxy: float = Field(gt=0)
    client: float = Field(gt=0)

    @model_validator(mode="after")
    def _proxy_less_than_client(self) -> ExperimentTimeouts:
        if self.proxy >= self.client:
            raise ValueError("timeouts_s.proxy debe ser menor que timeouts_s.client")
        return self


class ExperimentPolicy(_Strict):
    """Modelo completo y estricto de `policies/experiment.yaml`."""

    version: int = Field(ge=1)
    cases_file: str = Field(min_length=1)
    cases_total: int = Field(gt=0)
    repetitions: int = Field(gt=0)
    min_correct_per_case: int = Field(gt=0)
    temperature: float = Field(ge=0)
    max_tokens: int = Field(gt=0)
    models: ExperimentModels
    criteria: ExperimentCriteria
    relaunch: ExperimentRelaunch
    budget: ExperimentBudget
    timeouts_s: ExperimentTimeouts

    def cost_config_for(self, role: ModelRole) -> CostConfig:
        """Construye `CostConfig` compatible con `estimate_call` del gate."""
        spec = self.models.get(role)
        est = self.budget.input_token_estimate
        return CostConfig(
            max_cost_usd=float(self.budget.max_cost_usd),
            input_usd_per_token=float(spec.input_usd_per_token),
            output_usd_per_token=float(spec.output_usd_per_token),
            bytes_per_token=est.bytes_per_token,
            overhead_tokens_per_message=est.overhead_tokens_per_message,
            overhead_tokens_per_schema=est.overhead_tokens_per_schema,
            safety_factor=float(self.budget.cost_safety_factor),
            drift_abort=float(self.budget.price_drift_abort),
        )
