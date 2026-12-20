"""Presupuesto de proyecto validado (dominio puro, Fase 3 · T4)."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from llmgate.finops.domain.attribution import UNASSIGNED, ModelCatalog, Origin, attribute

MAX_PROJECT_BUDGET_USD = Decimal("40")
MAX_BUDGET_SCALE = 12
BUDGET_PERIODS: frozenset[str] = frozenset({"total", "1d", "7d", "30d"})


class BudgetRejected(Exception):
    """Presupuesto rechazado. Solo lleva un código fijo, nunca el valor recibido."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ProjectBudget:
    """Presupuesto validado para emitir una clave virtual de proyecto."""

    origin: Origin
    provenance: str | None
    project: str
    key_alias: str
    max_budget_usd: Decimal
    period: str
    models: tuple[str, ...]


def build_project_key_alias(project: str, provenance: str | None) -> str:
    """Construye el alias esperado `<proyecto>` o `<proyecto>--<procedencia>`."""
    return project if provenance is None else f"{project}--{provenance}"


def _has_too_many_decimals(value: Decimal) -> bool:
    _, _, exponent = value.normalize().as_tuple()
    return isinstance(exponent, int) and -exponent > MAX_BUDGET_SCALE


def _validate_alias(project: object, provenance: object) -> tuple[str, str | None, str]:
    if not isinstance(project, str) or not project or project == UNASSIGNED:
        raise BudgetRejected("invalid_alias")
    if provenance is not None and not isinstance(provenance, str):
        raise BudgetRejected("invalid_alias")
    key_alias = build_project_key_alias(project, provenance)
    resolved = attribute(key_alias)
    if resolved.project != project or resolved.provenance != provenance:
        raise BudgetRejected("invalid_alias")
    return resolved.project, resolved.provenance, key_alias


def _validate_amount(max_budget_usd: object) -> Decimal:
    if isinstance(max_budget_usd, bool) or not isinstance(max_budget_usd, Decimal):
        raise BudgetRejected("invalid_budget")
    if not max_budget_usd.is_finite():
        raise BudgetRejected("invalid_budget")
    if max_budget_usd <= 0 or max_budget_usd > MAX_PROJECT_BUDGET_USD:
        raise BudgetRejected("invalid_budget")
    if _has_too_many_decimals(max_budget_usd):
        raise BudgetRejected("invalid_budget")
    return max_budget_usd


def _validate_period(period: object) -> str:
    if not isinstance(period, str) or period not in BUDGET_PERIODS:
        raise BudgetRejected("invalid_period")
    return period


def _validate_models(
    models: Sequence[object], catalog: ModelCatalog
) -> tuple[tuple[str, ...], Origin]:
    if not models:
        raise BudgetRejected("invalid_models")
    seen: set[str] = set()
    validated: list[str] = []
    origins: set[Origin] = set()
    for model in models:
        if not isinstance(model, str) or model in seen or not catalog.contains(model):
            raise BudgetRejected("invalid_models")
        seen.add(model)
        validated.append(model)
        origins.add(catalog.origin_of(model))
    if len(origins) != 1:
        raise BudgetRejected("mixed_origin")
    origin = next(iter(origins))
    return tuple(validated), origin


def build_project_budget(
    *,
    project: object,
    provenance: object,
    max_budget_usd: object,
    period: object,
    models: Sequence[object],
    catalog: ModelCatalog,
) -> ProjectBudget:
    """Valida los parámetros y construye un `ProjectBudget` inmutable."""
    valid_project, valid_provenance, key_alias = _validate_alias(project, provenance)
    valid_amount = _validate_amount(max_budget_usd)
    valid_period = _validate_period(period)
    valid_models, origin = _validate_models(models, catalog)
    return ProjectBudget(
        origin=origin,
        provenance=valid_provenance,
        project=valid_project,
        key_alias=key_alias,
        max_budget_usd=valid_amount,
        period=valid_period,
        models=valid_models,
    )
