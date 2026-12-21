"""Registros que entran desde la base. Sin hashes ni alias: no se leen."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from llmgate.finops.domain.attribution import Origin
from llmgate.readmodels.domain.views import ExperimentResult


@dataclass(frozen=True)
class LlmRecord:
    """Fila de `llm_events` sin `request_id`. `LlmEvent` tiene estos mismos campos."""

    origin: Origin
    provenance: str | None
    occurred_at: datetime
    project: str
    model_requested: str
    model_served: str | None
    status: str
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: Decimal | None
    latency_ms: int | None
    fallback_used: bool
    error_category: str | None


@dataclass(frozen=True)
class BudgetRecord:
    """Fila de `budgets` sin `key_alias`."""

    origin: Origin
    provenance: str | None
    project: str
    created_at: datetime
    max_budget_usd: Decimal
    period: str


@dataclass(frozen=True)
class EvalRunRecord:
    """Fila de `eval_runs`. `experiment` solo existe si `kind` es `experiment`."""

    origin: Origin
    provenance: str | None
    occurred_at: datetime
    kind: str
    run_number: int
    verdict: str
    models: tuple[str, ...]
    commit_sha: str
    cases_passed: int
    cases_total: int
    cost_usd: Decimal | None
    experiment: ExperimentResult | None = None


@dataclass(frozen=True)
class PiiRecord:
    """Fila de `pii_events` sin `value_hashes` ni `request_id`."""

    origin: Origin
    provenance: str | None
    occurred_at: datetime
    project: str
    action: str
    entity_counts: dict[str, int]
