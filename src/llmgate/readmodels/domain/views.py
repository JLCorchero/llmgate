"""Contrato público de lectura (Fase 3 · T7). Ruta protegida.

Es la única lista blanca: lo que no está aquí no sale por la API, el export ni el MCP. No hay
hashes de PII, alias de clave, identificadores de petición, IP, mensajes ni textos de error.

Importes: texto decimal exacto en USD. Un valor desconocido es `null`, nunca 0. Ninguna fila
mezcla datos reales y simulados.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

SCHEMA_VERSION = "1.0"

Origin = Literal["real", "simulated"]
Provenance = Literal["eval_gate", "experiment", "test_session", "smoke"]
Project = Literal["finrag", "campaignpilot", "llmgate", "unassigned"]
Verdict = Literal["PASS", "FAIL", "INCONCLUSIVE"]
PiiEntity = Literal["ES_DNI", "ES_NIE", "ES_IBAN", "ES_CIF", "ES_PHONE", "EMAIL_ADDRESS"]
ErrorCategory = Literal["unavailable", "timeout", "connection", "rate_limited", "other"]


def _plain(value: Decimal) -> str:
    """Decimal sin exponente ni ceros sobrantes, para que el JSON sea determinista."""
    text = format(value, "f")
    return (text.rstrip("0").rstrip(".") or "0") if "." in text else text


Usd = Annotated[
    Decimal,
    Field(ge=0, allow_inf_nan=False),
    PlainSerializer(_plain, return_type=str),
]
Count = Annotated[int, Field(ge=0)]
Ratio = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class View(BaseModel):
    """Base estricta: un campo no declarado es un error, no un dato publicado."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Attributed(View):
    """Toda fila dice de dónde sale y qué periodo cubre."""

    origin: Origin
    provenance: Provenance | None
    project: Project
    first_at: datetime
    last_at: datetime


class CostRow(Attributed):
    """Gasto por proyecto y modelo. `upper_bound` marca una cota contabilizada, no una factura."""

    source: Literal["llm_events", "eval_runs"]
    models: list[str]
    records: Count
    known_cost_usd: Usd | None
    unknown_cost_count: Count
    upper_bound: bool
    input_tokens: Count | None
    output_tokens: Count | None
    median_latency_ms: Count | None


class CostTotal(View):
    """Total de un solo origen: los datos reales y los simulados nunca se suman."""

    origin: Origin
    known_cost_usd: Usd | None
    unknown_cost_count: Count


class UnknownCostReason(View):
    """Intentos sin coste conocido, por motivo."""

    reason: ErrorCategory
    attempts: Count


class ExperimentModel(View):
    """Resultado de un modelo del experimento, con su intervalo de confianza del 95 %."""

    model: str
    cases_passed: Count
    cases_total: Count
    case_rate_low: Ratio
    case_rate_high: Ratio
    responses_correct: Count
    responses_total: Count
    attempts: Count
    relaunched: Count
    known_cost_usd: Usd | None
    unknown_costs: list[UnknownCostReason]
    cost_per_case_usd: Usd | None
    cost_per_solved_case_usd: Usd | None


class ExperimentResult(View):
    """Modelo pequeño frente al de referencia. `savings_ratio` negativo: salió más caro."""

    origin: Origin
    occurred_at: datetime
    commit_sha: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    verdict: Verdict
    small: ExperimentModel
    reference: ExperimentModel
    savings_ratio: Annotated[float, Field(le=1, allow_inf_nan=False)] | None


class BudgetRow(View):
    """Presupuesto de un proyecto y gasto conocido en su periodo.

    `status` es informativo, y nulo si faltan costes y lo conocido no llega al límite. Quien corta
    es LiteLLM, que reserva el peor caso de cada petición: puede rechazar antes del límite.
    """

    origin: Origin
    provenance: Provenance | None
    project: Project
    period: Literal["total", "1d", "7d", "30d"]
    created_at: datetime
    window_start: datetime
    max_budget_usd: Usd
    known_spent_usd: Usd | None
    unknown_cost_count: Count
    status: Literal["ok", "warning", "exceeded"] | None
    rejected_requests: Count


class CauseCount(View):
    """Fallos del proveedor por categoría cerrada."""

    cause: ErrorCategory
    requests: Count


class FallbackRow(Attributed):
    """Modelos con algún fallo del proveedor: qué sirvió el secundario y qué quedó sin servir."""

    model_requested: str
    requests: Count
    served_by_fallback: Count
    failed_requests: Count
    causes: list[CauseCount]


class EvalRunRow(View):
    """Una ejecución del Eval Gate o del experimento."""

    origin: Origin
    provenance: Provenance | None
    kind: Literal["eval_gate", "experiment"]
    run_number: Annotated[int, Field(gt=0)]
    occurred_at: datetime
    verdict: Verdict
    models: list[str]
    commit_sha: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    cases_passed: Count
    cases_total: Count
    cost_usd: Usd | None


class EntityCount(View):
    """Detecciones de un tipo de dato personal. Nunca su valor ni su hash."""

    entity: PiiEntity
    count: Count


class PiiRow(Attributed):
    """Peticiones con datos personales, por proyecto y acción tomada."""

    action: Literal["mask", "block", "reject"]
    events: Count
    entities: list[EntityCount]


class Section(View):
    """`total` cuenta todas las filas, también las que no caben en la página."""

    total: Count
    data_until: datetime | None


class CostsSection(Section):
    """Gasto, totales por origen y resultado del último experimento."""

    items: list[CostRow]
    totals: Annotated[list[CostTotal], Field(max_length=2)]
    experiment: ExperimentResult | None


class BudgetsSection(Section):
    """Presupuestos registrados, también los que aún no tienen actividad."""

    items: list[BudgetRow]


class FallbacksSection(Section):
    """Uso del modelo secundario."""

    items: list[FallbackRow]


class EvalRunsSection(Section):
    """Ejecuciones de evaluación, de la más reciente a la más antigua."""

    items: list[EvalRunRow]


class PiiSection(Section):
    """Protección de datos personales."""

    items: list[PiiRow]


class PanelExport(View):
    """Export estático del panel: las mismas cinco secciones que la API, completas."""

    schema_version: Literal["1.0"]
    generated_at: datetime
    costs: CostsSection
    budgets: BudgetsSection
    fallbacks: FallbacksSection
    eval_runs: EvalRunsSection
    pii: PiiSection


# --- Servidor MCP de solo lectura (Fase 4 · T1, ADR-005) ------------------------------------
# Resúmenes calculados sobre las secciones anteriores; no cambian el contrato del panel.

ModelName = Annotated[str, Field(pattern=r"^[A-Za-z0-9._:/-]{1,128}$")]
"""Nombre de modelo: solo caracteres de identificador, para no llevar texto libre al asistente."""


class BudgetState(View):
    """Presupuesto sin fechas de ventana: estado informativo, el corte lo hace LiteLLM."""

    origin: Origin
    provenance: Provenance | None
    project: Project
    period: Literal["total", "1d", "7d", "30d"]
    max_budget_usd: Usd
    known_spent_usd: Usd | None
    unknown_cost_count: Count
    status: Literal["ok", "warning", "exceeded"] | None
    rejected_requests: Count


class SpendAndBudgets(View):
    """Gasto por origen y presupuestos. Sin filtro, los totales incluyen `unassigned`."""

    project: Project | None
    includes_unassigned: bool
    totals: Annotated[list[CostTotal], Field(max_length=2)]
    budgets: list[BudgetState]
    data_until: datetime | None


class EvalRunItem(View):
    """Una ejecución de evaluación, con los nombres de modelo validados."""

    origin: Origin
    provenance: Provenance | None
    kind: Literal["eval_gate", "experiment"]
    run_number: Annotated[int, Field(gt=0)]
    occurred_at: datetime
    verdict: Verdict
    models: list[ModelName]
    commit_sha: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    cases_passed: Count
    cases_total: Count
    cost_usd: Usd | None


class EvalRunList(View):
    """Ejecuciones de la más reciente a la más antigua. `verdict` solo filtra `FAIL` (regresión)."""

    kind: Literal["eval_gate", "experiment"] | None
    verdict: Literal["FAIL"] | None
    total_matching: Count
    items: Annotated[list[EvalRunItem], Field(max_length=20)]


class PiiActionCount(View):
    """Eventos y entidades de una acción, dentro de un solo origen."""

    origin: Origin
    action: Literal["mask", "block", "reject"]
    events: Count
    entities: list[EntityCount]


class PiiSummary(View):
    """Datos personales por origen y acción. Nunca valores, hashes ni texto."""

    project: Project | None
    includes_unassigned: bool
    items: list[PiiActionCount]
    data_until: datetime | None
