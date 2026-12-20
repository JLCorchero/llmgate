"""Añade la columna `experiment JSONB` en `eval_runs` (Fase 3 · T9)."""

from alembic import op

revision = "0003_eval_runs_experiment"
down_revision = "0002_call_type_other"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Añade la columna `experiment JSONB` nula y su restricción CHECK."""
    op.execute("ALTER TABLE eval_runs ADD COLUMN experiment JSONB")
    op.execute(
        "ALTER TABLE eval_runs ADD CONSTRAINT ck_eval_runs_experiment CHECK "
        "(experiment IS NULL OR (kind = 'experiment' AND jsonb_typeof(experiment) = 'object'))"
    )


def downgrade() -> None:
    """Elimina el CHECK y la columna `experiment` sin borrar la tabla."""
    op.execute("ALTER TABLE eval_runs DROP CONSTRAINT ck_eval_runs_experiment")
    op.execute("ALTER TABLE eval_runs DROP COLUMN experiment")
