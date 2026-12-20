"""Añade `other` a `call_type` en `llm_events` y `pii_events` (Fase 3 · T3a.1)."""

from alembic import op

revision = "0002_call_type_other"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

_CONSTRAINTS = (
    ("llm_events", "ck_llm_events_call_type"),
    ("pii_events", "ck_pii_events_call_type"),
)


def upgrade() -> None:
    """Amplía los CHECK de `call_type` para admitir `other`."""
    for table, constraint in _CONSTRAINTS:
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(
            constraint,
            table,
            "call_type IN ('chat', 'embedding', 'other')",
        )


def downgrade() -> None:
    """Restaura los CHECK anteriores de `call_type` sin borrar datos."""
    for table, constraint in _CONSTRAINTS:
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(
            constraint,
            table,
            "call_type IN ('chat', 'embedding')",
        )
