"""Política del Eval Gate cargada desde `policies/gate.yaml` (dominio puro, T5)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from llmgate.gate.domain.cost import CostConfig
from llmgate.gate.domain.report import Tolerance


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class InputTokenEstimate(_Strict):
    """Parámetros de estimación conservadora de tokens de entrada."""

    bytes_per_token: int = Field(gt=0)
    overhead_tokens_per_message: int = Field(ge=0)
    overhead_tokens_per_schema: int = Field(ge=0)


class ModelPricing(_Strict):
    """Tarifa por token de entrada y salida de un modelo lógico."""

    input_usd_per_token: float = Field(gt=0)
    output_usd_per_token: float = Field(gt=0)


class CanaryPolicy(BaseModel):
    """Sección `canary` de `gate.yaml` (solo campos usados por el gate)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    max_cases_total: int = Field(gt=0)
    max_cost_usd_per_run: float = Field(gt=0)
    min_cases_pass: int = Field(ge=0)
    max_tokens_per_case: int = Field(gt=0)
    input_token_estimate: InputTokenEstimate
    cost_safety_factor: float = Field(ge=1)
    price_drift_abort: float = Field(gt=1)
    model_pricing: dict[str, ModelPricing]
    temperature: float = Field(ge=0)


class AdversarialPolicy(BaseModel):
    """Sección `adversarial` de `gate.yaml` (solo campos usados por el gate)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    max_false_positives_false_friends: int = Field(ge=0)


class GatePolicy(BaseModel):
    """Subconjunto de `gate.yaml` usado por el gate."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    exit_codes: dict[str, int]
    canary: CanaryPolicy
    regression_tolerance: Tolerance
    adversarial: AdversarialPolicy

    @field_validator("exit_codes")
    @classmethod
    def _has_all_verdicts(cls, codes: dict[str, int]) -> dict[str, int]:
        required = {"PASS", "FAIL", "INCONCLUSIVE"}
        missing = required - set(codes)
        if missing:
            raise ValueError(f"faltan códigos de salida para: {sorted(missing)}")
        return codes

    def cost_config_for(self, model: str) -> CostConfig:
        """Construye `CostConfig` para un modelo lógico registrado en `model_pricing`."""
        if model not in self.canary.model_pricing:
            raise ValueError(f"modelo sin tarifa: {model}")
        pricing = self.canary.model_pricing[model]
        est = self.canary.input_token_estimate
        return CostConfig(
            max_cost_usd=self.canary.max_cost_usd_per_run,
            input_usd_per_token=pricing.input_usd_per_token,
            output_usd_per_token=pricing.output_usd_per_token,
            bytes_per_token=est.bytes_per_token,
            overhead_tokens_per_message=est.overhead_tokens_per_message,
            overhead_tokens_per_schema=est.overhead_tokens_per_schema,
            safety_factor=self.canary.cost_safety_factor,
            drift_abort=self.canary.price_drift_abort,
        )

    def tolerance(self) -> Tolerance:
        """Devuelve la tolerancia de regresión frente a la línea base."""
        return self.regression_tolerance
