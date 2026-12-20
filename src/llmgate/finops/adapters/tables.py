"""Metadata SQLAlchemy y guarda de base de datos de FinOps (Fase 3 · T1)."""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Identity,
    Integer,
    MetaData,
    Numeric,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.engine import make_url

REQUIRED_DATABASE_NAME = "llmgate"

metadata = MetaData()

budgets = Table(
    "budgets",
    metadata,
    Column("id", BigInteger, Identity(), primary_key=True, nullable=False),
    Column("origin", Text, nullable=False),
    Column("provenance", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("project", Text, nullable=False),
    Column("key_alias", Text, nullable=False),
    Column("max_budget_usd", Numeric(20, 12), nullable=False),
    Column("period", Text, nullable=False),
    UniqueConstraint("key_alias", name="uq_budgets_key_alias"),
    CheckConstraint("origin IN ('real', 'simulated')", name="ck_budgets_origin"),
    CheckConstraint(
        "provenance IN ('eval_gate', 'experiment', 'test_session', 'smoke')",
        name="ck_budgets_provenance",
    ),
    CheckConstraint("max_budget_usd > 0", name="ck_budgets_max_budget_usd"),
    CheckConstraint("period IN ('total', '1d', '7d', '30d')", name="ck_budgets_period"),
)

eval_runs = Table(
    "eval_runs",
    metadata,
    Column("id", BigInteger, Identity(), primary_key=True, nullable=False),
    Column("origin", Text, nullable=False),
    Column("provenance", Text, nullable=True),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("kind", Text, nullable=False),
    Column("run_number", BigInteger, nullable=False),
    Column("verdict", Text, nullable=False),
    Column("models", ARRAY(Text), nullable=False),
    Column("commit_sha", Text, nullable=False),
    Column("cases_passed", Integer, nullable=False),
    Column("cases_total", Integer, nullable=False),
    Column("cost_usd", Numeric(20, 12), nullable=True),
    Column("report_sha256", Text, nullable=True),
    Column("experiment", JSONB(none_as_null=True), nullable=True),
    UniqueConstraint("kind", "run_number", name="uq_eval_runs_kind_run_number"),
    CheckConstraint("origin IN ('real', 'simulated')", name="ck_eval_runs_origin"),
    CheckConstraint(
        "provenance IN ('eval_gate', 'experiment', 'test_session', 'smoke')",
        name="ck_eval_runs_provenance",
    ),
    CheckConstraint("kind IN ('eval_gate', 'experiment')", name="ck_eval_runs_kind"),
    CheckConstraint("run_number > 0", name="ck_eval_runs_run_number"),
    CheckConstraint(
        "verdict IN ('PASS', 'FAIL', 'INCONCLUSIVE')",
        name="ck_eval_runs_verdict",
    ),
    CheckConstraint("commit_sha ~ '^[0-9a-f]{40}$'", name="ck_eval_runs_commit_sha"),
    CheckConstraint(
        "cases_passed >= 0 AND cases_passed <= cases_total",
        name="ck_eval_runs_cases",
    ),
    CheckConstraint("cost_usd >= 0", name="ck_eval_runs_cost_usd"),
    CheckConstraint("report_sha256 ~ '^[0-9a-f]{64}$'", name="ck_eval_runs_report_sha256"),
    CheckConstraint(
        "experiment IS NULL OR (kind = 'experiment' AND jsonb_typeof(experiment) = 'object')",
        name="ck_eval_runs_experiment",
    ),
)

llm_events = Table(
    "llm_events",
    metadata,
    Column("id", BigInteger, Identity(), primary_key=True, nullable=False),
    Column("origin", Text, nullable=False),
    Column("provenance", Text, nullable=True),
    Column("request_id", UUID(as_uuid=True), nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("project", Text, nullable=False),
    Column("call_type", Text, nullable=False),
    Column("model_requested", Text, nullable=False),
    Column("model_served", Text, nullable=True),
    Column("status", Text, nullable=False),
    Column("input_tokens", Integer, nullable=True),
    Column("output_tokens", Integer, nullable=True),
    Column("cost_usd", Numeric(20, 12), nullable=True),
    Column("latency_ms", Integer, nullable=True),
    Column("fallback_used", Boolean, nullable=False),
    Column("error_category", Text, nullable=True),
    UniqueConstraint("request_id", name="uq_llm_events_request_id"),
    CheckConstraint("origin IN ('real', 'simulated')", name="ck_llm_events_origin"),
    CheckConstraint(
        "provenance IN ('eval_gate', 'experiment', 'test_session', 'smoke')",
        name="ck_llm_events_provenance",
    ),
    CheckConstraint(
        "call_type IN ('chat', 'embedding', 'other')",
        name="ck_llm_events_call_type",
    ),
    CheckConstraint(
        "status IN ('success', 'provider_error', 'budget_exceeded', 'pii_blocked', "
        "'invalid_request', 'client_closed', 'provider_interrupted')",
        name="ck_llm_events_status",
    ),
    CheckConstraint("input_tokens >= 0", name="ck_llm_events_input_tokens"),
    CheckConstraint("output_tokens >= 0", name="ck_llm_events_output_tokens"),
    CheckConstraint("cost_usd >= 0", name="ck_llm_events_cost_usd"),
    CheckConstraint("latency_ms >= 0", name="ck_llm_events_latency_ms"),
    CheckConstraint(
        "error_category IN ('unavailable', 'timeout', 'connection', 'rate_limited', 'other')",
        name="ck_llm_events_error_category",
    ),
    CheckConstraint(
        "NOT fallback_used OR error_category IS NOT NULL",
        name="ck_llm_events_fallback_error_category",
    ),
)

pii_events = Table(
    "pii_events",
    metadata,
    Column("id", BigInteger, Identity(), primary_key=True, nullable=False),
    Column("origin", Text, nullable=False),
    Column("provenance", Text, nullable=True),
    Column("request_id", UUID(as_uuid=True), nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("project", Text, nullable=False),
    Column("call_type", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("entity_counts", JSONB, nullable=False),
    Column("value_hashes", ARRAY(Text), nullable=False),
    UniqueConstraint("request_id", name="uq_pii_events_request_id"),
    CheckConstraint("origin IN ('real', 'simulated')", name="ck_pii_events_origin"),
    CheckConstraint(
        "provenance IN ('eval_gate', 'experiment', 'test_session', 'smoke')",
        name="ck_pii_events_provenance",
    ),
    CheckConstraint(
        "call_type IN ('chat', 'embedding', 'other')",
        name="ck_pii_events_call_type",
    ),
    CheckConstraint("action IN ('mask', 'block', 'reject')", name="ck_pii_events_action"),
    CheckConstraint(
        "jsonb_typeof(entity_counts) = 'object'",
        name="ck_pii_events_entity_counts",
    ),
)


def validate_database_url(url: str | None) -> str:
    """Normaliza `LLMGATE_DATABASE_URL` y exige la base exacta `llmgate`.

    Rechaza URLs ausentes, mal formadas, de otro motor, con parámetros en la
    query o apuntando a una base distinta, sin exponer nunca la URL ni la
    contraseña y sin encadenar la excepción original.
    """
    if url is None or not url.strip():
        raise ValueError("LLMGATE_DATABASE_URL es obligatoria y no puede estar vacía") from None

    try:
        parsed = make_url(url.strip())
    except Exception:
        raise ValueError("LLMGATE_DATABASE_URL no es una URL válida") from None

    if parsed.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise ValueError("LLMGATE_DATABASE_URL debe ser una URL de PostgreSQL") from None

    if parsed.query:
        raise ValueError("LLMGATE_DATABASE_URL no admite parámetros en la query") from None

    if parsed.database != REQUIRED_DATABASE_NAME:
        raise ValueError(
            f"LLMGATE_DATABASE_URL debe apuntar exactamente a la base '{REQUIRED_DATABASE_NAME}'"
        ) from None

    normalized = parsed.set(drivername="postgresql+psycopg")
    return normalized.render_as_string(hide_password=False)
